"""P2-02: Off-chain EIP-712 order book + price-time matching engine (TDD unit suite).

All tests run without a live blockchain RPC. Chain contracts and tx submission are
replaced with deterministic in-memory fakes/mocks while real EIP-712 signing/recovery,
SQLite persistence, matching, and hash-chained audit logs run end-to-end.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.core.config import get_settings
from app.models.db import (
    AssetDossier,
    Base,
    ChainSyncCursor,
    InvestorProfile,
    LinkedWallet,
    Notification,
    Offering,
    RealEstate,
    StateTransition,
    User,
    get_db,
)
from app.services import eip712, workflow as wf
from app.services.chain import ChainError, revert_detail

E18 = 10**18
PRICE_50 = 50_000_000  # 50 mUSDC (6 decimals)

ADMIN_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
ISSUER_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
COMPLIANCE_PK = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"
BUYER_PK = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
SELLER_PK = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
SELLER2_PK = "0x8b3a350cf5c34c9194ca85829a2df0ec3153be0318b5e2d3348e872092edffba"
BUYER_LINKED_PK = "0x92db14e403b83dfe3df233f83dfa3a0d7096f21ca9b0d6d6b8d88b2b4ec1564e"
STRANGER_PK = "0x4bbbf85ce3377467afe5d46f804f221813b2bb87f24d81f60f1fcdbf7cbf4356"

TOKEN_ADDR = Web3.to_checksum_address("0x" + "aa" * 20)
SETTLEMENT_ADDR = Web3.to_checksum_address("0x3Aa5ebB10DC797CAC828524e59A333d0A371443c")
IDENTITY_BUYER = Web3.to_checksum_address("0x" + "1b" * 20)
IDENTITY_SELLER = Web3.to_checksum_address("0x" + "2c" * 20)
IDENTITY_SELLER2 = Web3.to_checksum_address("0x" + "3d" * 20)
ZERO_ADDR = "0x" + "00" * 20
CHAIN_ID = 31337


def _malleable_twin(sig_hex: str) -> str:
    raw = bytearray(bytes.fromhex(sig_hex.removeprefix("0x")))
    s = int.from_bytes(raw[32:64], "big")
    v = raw[64]
    twin_s = eip712.SECP256K1_N - s
    twin_v = 28 if v in (27, 0) else 27
    raw[32:64] = twin_s.to_bytes(32, "big")
    raw[64] = twin_v
    return "0x" + bytes(raw).hex()


class _FakeChain:
    """In-memory OrderSettlement + AssetToken + IdentityRegistry + ValuationOracle double."""

    def __init__(self):
        self.chain_id = CHAIN_ID
        self.settlement_address = SETTLEMENT_ADDR
        self.block_number = 100
        self.now = int(time.time())
        self.paused_global = False
        self.trading_paused: dict[str, bool] = {}
        self.nonces: dict[str, int] = {}
        self.cancelled: dict[str, bool] = {}
        self.filled: dict[str, int] = {}
        self.price_band_bps: dict[str, int] = {}
        self.fee_bps = 50
        self.tax_bps = 10

        self.valuation_per_token: dict[str, int] = {TOKEN_ADDR.lower(): PRICE_50}
        self.total_supply: dict[str, int] = {TOKEN_ADDR.lower(): 1000 * E18}
        self.foreign_only: dict[str, bool] = {TOKEN_ADDR.lower(): False}
        self.token_paused: dict[str, bool] = {TOKEN_ADDR.lower(): False}
        self.frozen: dict[tuple[str, str], bool] = {}

        self.verified: dict[str, bool] = {}
        self.identities: dict[str, str] = {}
        self.foreign: dict[str, bool] = {}
        self.oracle_valuations: dict[str, tuple] = {}

        self.events: dict[str, list[dict]] = {
            "OrderSettled": [],
            "OrderCancelled": [],
            "NonceIncremented": [],
            "TradingPausedUpdated": [],
        }
        self.settle_calls: list[tuple] = []
        self.settle_behavior = None  # optional callable(buy, buy_sig, sell, sell_sig, fill_amount)
        self.pause_calls: list[tuple[str, bool]] = []

    def _call(self, val):
        return SimpleNamespace(call=lambda: val)

    def _fn(self, name: str, *args):
        return SimpleNamespace(fn_name=name, args=args)

    def settlement_contract(self):
        parent = self

        class _Funcs:
            def nonces(self, addr):
                return parent._call(parent.nonces.get(addr.lower(), 0))

            def cancelled(self, order_hash):
                hx = "0x" + bytes(order_hash).hex() if isinstance(order_hash, (bytes, bytearray)) else str(order_hash)
                return parent._call(parent.cancelled.get(hx.lower(), False))

            def filled(self, order_hash):
                hx = "0x" + bytes(order_hash).hex() if isinstance(order_hash, (bytes, bytearray)) else str(order_hash)
                return parent._call(parent.filled.get(hx.lower(), 0))

            def tradingPaused(self, asset):
                return parent._call(parent.trading_paused.get(asset.lower(), False))

            def paused(self):
                return parent._call(parent.paused_global)

            def priceBandBps(self, asset):
                return parent._call(parent.price_band_bps.get(asset.lower(), 2000))

            def feeBps(self):
                return parent._call(parent.fee_bps)

            def taxBps(self):
                return parent._call(parent.tax_bps)

            def valuationOracle(self):
                return parent._call("0x" + "99" * 20 if parent.oracle_valuations else ZERO_ADDR)

            def quoteSettlement(self, fill_amount, price):
                cost = (int(fill_amount) * int(price)) // E18
                fee = (cost * parent.fee_bps) // 10_000
                tax = (cost * parent.tax_bps) // 10_000
                return parent._call((cost, fee, tax, cost - fee - tax))

            def settle(self, buy, buy_sig, sell, sell_sig, fill_amount):
                return parent._fn("settle", buy, buy_sig, sell, sell_sig, fill_amount)

            def setTradingPaused(self, asset, paused):
                return parent._fn("setTradingPaused", asset, paused)

        class _Events:
            def __getattr__(self, name):
                def _ev():
                    return SimpleNamespace(
                        get_logs=lambda from_block=0, to_block=0, **_kw: [
                            e for e in parent.events.get(name, [])
                            if int(from_block) <= int(e["blockNumber"]) <= int(to_block)
                        ],
                        process_receipt=lambda receipt, **_kw: [
                            e for e in parent.events.get(name, [])
                            if e["transactionHash"] == receipt.get("transactionHash")
                        ],
                    )

                return _ev

        return SimpleNamespace(address=parent.settlement_address, functions=_Funcs(), events=_Events())

    def token_contract(self, addr: str):
        parent = self
        key = addr.lower()

        class _Funcs:
            def valuationPerToken(self):
                return parent._call(parent.valuation_per_token.get(key, 0))

            def totalSupply(self):
                return parent._call(parent.total_supply.get(key, 0))

            def foreignOnly(self):
                return parent._call(parent.foreign_only.get(key, False))

            def paused(self):
                return parent._call(parent.token_paused.get(key, False))

            def isFrozen(self, account):
                return parent._call(parent.frozen.get((key, account.lower()), False))

            def identityRegistry(self):
                return parent._call(Web3.to_checksum_address("0x" + "77" * 20))

        return SimpleNamespace(address=Web3.to_checksum_address(addr), functions=_Funcs())

    def registry_contract(self):
        parent = self

        class _Funcs:
            def isVerified(self, account):
                return parent._call(parent.verified.get(account.lower(), False))

            def identity(self, account):
                return parent._call(parent.identities.get(account.lower(), ZERO_ADDR))

            def isForeign(self, account):
                return parent._call(parent.foreign.get(account.lower(), False))

        return SimpleNamespace(address=Web3.to_checksum_address("0x" + "77" * 20), functions=_Funcs())

    def oracle_contract(self):
        parent = self

        class _Funcs:
            def latestValuation(self, asset):
                val = parent.oracle_valuations.get(asset.lower())
                if val is None:
                    return parent._call((0, 0, 0, 0, 0, 0, False, b"\x00" * 32, b"\x00" * 32))
                return parent._call(val)

        return SimpleNamespace(address=Web3.to_checksum_address("0x" + "99" * 20), functions=_Funcs())

    def send_signed_tx(self, *, private_key, role_label, user_id, action, contract_name, fn, db, note=None):
        if fn.fn_name == "setTradingPaused":
            asset, paused = fn.args
            self.trading_paused[asset.lower()] = bool(paused)
            self.pause_calls.append((Web3.to_checksum_address(asset), bool(paused)))
            self.block_number += 1
            txh = f"0x{self.block_number:064x}"
            self.events["TradingPausedUpdated"].append(
                {
                    "blockNumber": self.block_number,
                    "transactionIndex": 0,
                    "logIndex": 0,
                    "transactionHash": txh,
                    "args": {
                        "assetToken": Web3.to_checksum_address(asset),
                        "paused": bool(paused),
                        "compliance": Account.from_key(private_key).address,
                    },
                }
            )
            return txh
        if fn.fn_name == "settle":
            buy, buy_sig, sell, sell_sig, fill_amount = fn.args
            self.settle_calls.append((private_key, buy, buy_sig, sell, sell_sig, fill_amount))
            if self.settle_behavior is not None:
                self.settle_behavior(buy, buy_sig, sell, sell_sig, fill_amount)
            price = int(sell[4])
            cost = (int(fill_amount) * price) // E18
            fee = (cost * self.fee_bps) // 10_000
            tax = (cost * self.tax_bps) // 10_000
            domain = eip712.make_order_settlement_domain(self.chain_id, self.settlement_address)
            buy_hash = eip712.digest_of(
                eip712.order_typed_data(
                    domain,
                    maker=buy[0], asset_token=buy[1], side=buy[2], amount=buy[3],
                    price_per_token=buy[4], expiry=buy[5], nonce=buy[6], salt=buy[7],
                )
            )
            sell_hash = eip712.digest_of(
                eip712.order_typed_data(
                    domain,
                    maker=sell[0], asset_token=sell[1], side=sell[2], amount=sell[3],
                    price_per_token=sell[4], expiry=sell[5], nonce=sell[6], salt=sell[7],
                )
            )
            self.filled[buy_hash.lower()] = self.filled.get(buy_hash.lower(), 0) + int(fill_amount)
            self.filled[sell_hash.lower()] = self.filled.get(sell_hash.lower(), 0) + int(fill_amount)
            self.block_number += 1
            txh = f"0x{self.block_number:064x}"
            self.events["OrderSettled"].append(
                {
                    "blockNumber": self.block_number,
                    "transactionIndex": 0,
                    "logIndex": 0,
                    "transactionHash": txh,
                    "args": {
                        "buyHash": bytes.fromhex(buy_hash[2:]),
                        "sellHash": bytes.fromhex(sell_hash[2:]),
                        "assetToken": Web3.to_checksum_address(buy[1]),
                        "buyer": Web3.to_checksum_address(buy[0]),
                        "seller": Web3.to_checksum_address(sell[0]),
                        "fillAmount": int(fill_amount),
                        "price": price,
                        "cost": cost,
                        "fee": fee,
                        "tax": tax,
                    },
                }
            )
            return txh
        raise AssertionError(f"Unexpected tx: {fn.fn_name}")


class OrderbookTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db = self.Session()

        self.chain = _FakeChain()

        self.users: dict[str, User] = {}
        specs = [
            (1, "admin", "admin", ADMIN_PK),
            (2, "issuer", "issuer", ISSUER_PK),
            (3, "compliance", "compliance", COMPLIANCE_PK),
            (4, "buyer", "investor", BUYER_PK),
            (5, "seller", "investor", SELLER_PK),
            (6, "seller2", "investor", SELLER2_PK),
            (7, "stranger", "investor", STRANGER_PK),
            (8, "auditor", "auditor", "0x" + "88" * 32),
        ]
        for uid, uname, role, pk in specs:
            addr = Account.from_key(pk).address
            u = User(id=uid, username=uname, display_name=uname, role_label=role, address=addr)
            self.db.add(u)
            self.users[uname] = u
        self.db.commit()

        now = datetime.utcnow()
        for uname, ident, foreign in (
            ("buyer", IDENTITY_BUYER, False),
            ("seller", IDENTITY_SELLER, False),
            ("seller2", IDENTITY_SELLER2, True),
        ):
            u = self.users[uname]
            self.db.add(
                InvestorProfile(
                    user_id=u.id,
                    kyc_status="approved",
                    tier=2,
                    residency_country=840 if foreign else 704,
                    kyc_expires_at=now + timedelta(days=365),
                    onchain_identity=ident,
                )
            )
            self.chain.verified[u.address.lower()] = True
            self.chain.identities[u.address.lower()] = ident
            self.chain.foreign[u.address.lower()] = foreign

        # Linked secondary wallet for buyer sharing IDENTITY_BUYER
        buyer_linked_addr = Account.from_key(BUYER_LINKED_PK).address
        self.db.add(
            LinkedWallet(
                user_id=self.users["buyer"].id,
                address=buyer_linked_addr,
                address_lower=buyer_linked_addr.lower(),
                identity=IDENTITY_BUYER,
                status="approved",
                message="link",
                signature="0x" + "11" * 65,
            )
        )
        self.chain.verified[buyer_linked_addr.lower()] = True
        self.chain.identities[buyer_linked_addr.lower()] = IDENTITY_BUYER
        self.chain.foreign[buyer_linked_addr.lower()] = False

        self.asset = RealEstate(
            id=1,
            title="Saigon Riverside",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="SGR",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address=TOKEN_ADDR,
            valuation=str(1000 * PRICE_50),
        )
        self.db.add(self.asset)
        self.db.flush()

        self.dossier = AssetDossier(
            id=1,
            issuer_id=self.users["issuer"].id,
            state="operating",
            title="Saigon Riverside",
            subtype="apartment",
            address="Q1, TP.HCM",
            area_m2=100.0,
            max_supply_tokens=1000,
            legal_checklist={},
            owner_legal={},
            appraisals_json=[],
            terms_draft={},
            real_estate_id=self.asset.id,
            token_address=TOKEN_ADDR,
        )
        self.db.add(self.dossier)
        self.db.flush()
        self.offering = Offering(
            id=1,
            dossier_id=self.dossier.id,
            state="settled",
            price_raw=str(PRICE_50),
            soft_cap_tokens=100,
            hard_cap_tokens=1000,
            opens_at=now - timedelta(days=10),
            closes_at=now - timedelta(days=1),
        )
        self.db.add(self.offering)
        self.db.commit()

        from app.main import app
        from app.services.auth import get_current_user

        self.app = app
        self.current_user = self.users["buyer"]

        def _db_override():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db_override
        app.dependency_overrides[get_current_user] = self._auth_override
        self.client = TestClient(app)

        self._patches = [
            mock.patch("app.services.orderbook.get_web3", side_effect=lambda: SimpleNamespace(
                eth=SimpleNamespace(
                    chain_id=self.chain.chain_id,
                    block_number=self.chain.block_number,
                    get_block=lambda _b: {"timestamp": self.chain.now},
                    get_transaction_receipt=lambda h: {"transactionHash": h, "status": 1, "logs": []},
                )
            )),
            mock.patch("app.services.orderbook.expected_chain_id", side_effect=lambda _w3=None: self.chain.chain_id),
            mock.patch("app.services.orderbook.settlement_contract", side_effect=self.chain.settlement_contract),
            mock.patch("app.services.orderbook.asset_token", side_effect=self.chain.token_contract),
            mock.patch("app.services.orderbook._identity_registry_for", return_value=self.chain.registry_contract()),
            mock.patch("app.services.orderbook._valuation_oracle", side_effect=lambda _addr=None: self.chain.oracle_contract()),
            mock.patch("app.services.orderbook.send_signed_tx", side_effect=self.chain.send_signed_tx),
            mock.patch("app.services.orderbook.send_role_tx", side_effect=lambda role, uid, action, cname, fn, db, note=None: self.chain.send_signed_tx(
                private_key=COMPLIANCE_PK if role == "compliance" else ISSUER_PK,
                role_label=role, user_id=uid, action=action, contract_name=cname, fn=fn, db=db, note=note,
            )),
        ]
        for p in self._patches:
            p.start()

    def _auth_override(self, request=None):
        from fastapi import Request
        from app.services.auth import _enforce_read_only

        if request is not None:
            _enforce_read_only(self.current_user, request)
        return self.current_user

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def _as(self, uname: str):
        self.current_user = self.users[uname]

    def _sign_order(
        self,
        pk: str,
        *,
        side: int,
        amount: int = 10 * E18,
        price: int = PRICE_50,
        expiry: int | None = None,
        nonce: int | None = None,
        salt: int = 1,
        asset_token_addr: str = TOKEN_ADDR,
        verifying_contract: str | None = None,
    ) -> tuple[dict, str]:
        maker = Account.from_key(pk).address
        domain = eip712.make_order_settlement_domain(
            self.chain.chain_id, verifying_contract or self.chain.settlement_address
        )
        typed = eip712.order_typed_data(
            domain,
            maker=maker,
            asset_token=asset_token_addr,
            side=side,
            amount=amount,
            price_per_token=price,
            expiry=expiry if expiry is not None else self.chain.now + 3600,
            nonce=nonce if nonce is not None else self.chain.nonces.get(maker.lower(), 0),
            salt=salt,
        )
        sig = eip712.sign(typed, pk)
        msg = {k: (str(v) if isinstance(v, int) else v) for k, v in typed["message"].items()}
        return msg, sig

    def _submit_order(
        self,
        uname: str,
        pk: str,
        *,
        side: int,
        amount: int = 10 * E18,
        price: int = PRICE_50,
        expiry: int | None = None,
        nonce: int | None = None,
        salt: int = 1,
    ):
        self._as(uname)
        order, sig = self._sign_order(
            pk, side=side, amount=amount, price=price, expiry=expiry, nonce=nonce, salt=salt
        )
        return self.client.post("/orderbook/orders", json={"order": order, "signature": sig})


class TestOrderbookMigration(unittest.TestCase):
    def test_0018_upgrade_and_downgrade_on_scratch_db(self):
        import sqlalchemy as sa

        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            url = f"sqlite:///{d}/m.db"
            env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(backend)}
            run = lambda *a: subprocess.run(  # noqa: E731
                [sys.executable, "-m", "alembic", *a],
                cwd=backend, env=env, check=True, capture_output=True,
            )
            run("upgrade", "head")
            insp = sa_inspect(sa.create_engine(url))
            tables_up = set(insp.get_table_names())
            for tbl in ("orders", "order_fills", "asset_trading_halts"):
                self.assertIn(tbl, tables_up)
            order_col_map = {c["name"]: c for c in insp.get_columns("orders")}
            for col in ("id", "asset_id", "maker", "side", "amount_raw", "filled_raw", "price_raw",
                        "expiry", "nonce", "salt", "order_hash", "signature", "status", "error_code",
                        "created_at", "updated_at"):
                self.assertIn(col, order_col_map)
            for big_col in ("expiry", "nonce"):
                col_type = order_col_map[big_col]["type"]
                self.assertTrue(
                    isinstance(col_type, sa.BigInteger) or "BIGINT" in str(col_type).upper(),
                    f"Expected BigInteger for orders.{big_col}, got {col_type!r}",
                )
            fill_cols = {c["name"] for c in insp.get_columns("order_fills")}
            for col in ("id", "buy_order_id", "sell_order_id", "fill_amount_raw", "price_raw",
                        "status", "tx_hash", "fee_raw", "tax_raw", "created_at"):
                self.assertIn(col, fill_cols)
            halt_cols = {c["name"] for c in insp.get_columns("asset_trading_halts")}
            for col in ("asset_id", "halted", "reason", "actor", "created_at"):
                self.assertIn(col, halt_cols)

            run("downgrade", "0017")
            tables_down = set(sa_inspect(sa.create_engine(url)).get_table_names())
            self.assertNotIn("orders", tables_down)
            self.assertNotIn("order_fills", tables_down)
            self.assertNotIn("asset_trading_halts", tables_down)


class TestOrderbookEip712AndValidation(OrderbookTestBase):
    def test_order_struct_and_domain_match_order_settlement_sol(self):
        self.assertEqual(
            eip712.type_string("Order", eip712.ORDER_TYPE),
            "Order(address maker,address assetToken,uint8 side,uint256 amount,uint256 pricePerToken,"
            "uint64 expiry,uint256 nonce,uint256 salt)",
        )
        self.assertEqual(
            eip712.type_string("CancelOrder", eip712.CANCEL_ORDER_TYPE),
            "CancelOrder(bytes32 orderHash)",
        )
        domain = eip712.make_order_settlement_domain(31337, SETTLEMENT_ADDR)
        self.assertEqual(domain["name"], "TTCS-RWA-OrderSettlement")
        self.assertEqual(domain["version"], "1")

    def test_typed_data_endpoint_fills_onchain_nonce_without_signing(self):
        self.chain.nonces[self.users["buyer"].address.lower()] = 7
        self._as("buyer")
        r = self.client.post(
            f"/orderbook/assets/{self.asset.id}/typed-data",
            json={"side": "buy", "amount": str(10 * E18), "price": str(PRICE_50), "expiry": self.chain.now + 3600, "salt": "42"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        td = data["typed_data"]
        self.assertEqual(td["primaryType"], "Order")
        self.assertEqual(td["domain"]["name"], "TTCS-RWA-OrderSettlement")
        self.assertEqual(td["domain"]["verifyingContract"], SETTLEMENT_ADDR)
        self.assertEqual(td["message"]["nonce"], "7")
        self.assertEqual(td["message"]["maker"], self.users["buyer"].address)
        self.assertEqual(td["message"]["assetToken"], TOKEN_ADDR)
        self.assertEqual(td["message"]["side"], "0")
        self.assertNotIn("signature", data)

        # GET variant also works
        r_get = self.client.get(
            f"/orderbook/assets/{self.asset.id}/typed-data",
            params={"side": "sell", "amount": str(5 * E18), "price": str(PRICE_50), "expiry": self.chain.now + 3600, "salt": "43"},
        )
        self.assertEqual(r_get.status_code, 200, r_get.text)
        self.assertEqual(r_get.json()["typed_data"]["message"]["side"], "1")

    def test_accepts_valid_order_and_writes_hash_chained_audit(self):
        res = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=PRICE_50, salt=101)
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["order"]["status"], "open")
        self.assertEqual(body["order"]["side"], "buy")
        ok, bad_id = wf.verify_chain(self.db)
        self.assertTrue(ok, f"audit chain broken at {bad_id}")
        rows = self.db.query(StateTransition).filter(StateTransition.entity_type == "order").all()
        self.assertGreaterEqual(len(rows), 1)
        self.assertEqual(rows[-1].to_state, "open")

    def test_rejects_bad_or_malleable_or_wrong_domain_signature(self):
        order, sig = self._sign_order(BUYER_PK, side=0, salt=102)
        self._as("buyer")
        # Tamper price
        tampered = {**order, "pricePerToken": str(PRICE_50 + 1)}
        self.assertEqual(self.client.post("/orderbook/orders", json={"order": tampered, "signature": sig}).status_code, 400)
        # Wrong signer
        _, stranger_sig = self._sign_order(STRANGER_PK, side=0, salt=102)
        self.assertEqual(self.client.post("/orderbook/orders", json={"order": order, "signature": stranger_sig}).status_code, 400)
        # Malleable high-s signature
        self.assertEqual(self.client.post("/orderbook/orders", json={"order": order, "signature": _malleable_twin(sig)}).status_code, 400)
        # Wrong verifyingContract
        _, wrong_dom_sig = self._sign_order(BUYER_PK, side=0, salt=102, verifying_contract="0x" + "de" * 20)
        self.assertEqual(self.client.post("/orderbook/orders", json={"order": order, "signature": wrong_dom_sig}).status_code, 400)
        # Malformed non-hex / short signatures
        self.assertEqual(self.client.post("/orderbook/orders", json={"order": order, "signature": "not-hex"}).status_code, 400)
        self.assertEqual(self.client.post("/orderbook/orders", json={"order": order, "signature": "0x1234"}).status_code, 400)
        # Submitting another user's maker address fails 403
        stranger_order, stranger_own_sig = self._sign_order(STRANGER_PK, side=0, salt=103)
        self.assertEqual(self.client.post("/orderbook/orders", json={"order": stranger_order, "signature": stranger_own_sig}).status_code, 403)

    def test_rejects_expired_bad_nonce_zero_amount_and_outside_price_band(self):
        # Expired
        r_exp = self._submit_order("buyer", BUYER_PK, side=0, expiry=self.chain.now - 10, salt=201)
        self.assertEqual(r_exp.status_code, 400, r_exp.text)
        # Wrong nonce
        r_nonce = self._submit_order("buyer", BUYER_PK, side=0, nonce=99, salt=202)
        self.assertEqual(r_nonce.status_code, 400, r_nonce.text)
        # Zero amount
        r_zero = self._submit_order("buyer", BUYER_PK, side=0, amount=0, salt=203)
        self.assertIn(r_zero.status_code, (400, 422), r_zero.text)
        # Outside +-20% band around 50e6 => [40e6, 60e6]
        r_high = self._submit_order("buyer", BUYER_PK, side=0, price=60_000_001, salt=204)
        self.assertEqual(r_high.status_code, 400, r_high.text)
        r_low = self._submit_order("buyer", BUYER_PK, side=0, price=39_999_999, salt=205)
        self.assertEqual(r_low.status_code, 400, r_low.text)

    def test_rejects_non_tradable_asset_kyc_frozen_nq05_and_halted(self):
        # Non-operating dossier rejected
        self.dossier.state = "offering"
        self.offering.state = "open"
        self.db.commit()
        r_not_op = self._submit_order("buyer", BUYER_PK, side=0, salt=301)
        self.assertIn(r_not_op.status_code, (400, 409), r_not_op.text)
        self.dossier.state = "operating"
        self.offering.state = "settled"
        self.db.commit()

        # Stranger without KYC rejected
        r_kyc = self._submit_order("stranger", STRANGER_PK, side=0, salt=302)
        self.assertIn(r_kyc.status_code, (400, 403), r_kyc.text)

        # Frozen buyer rejected
        self.chain.frozen[(TOKEN_ADDR.lower(), self.users["buyer"].address.lower())] = True
        r_frz = self._submit_order("buyer", BUYER_PK, side=0, salt=303)
        self.assertIn(r_frz.status_code, (400, 403), r_frz.text)
        self.chain.frozen.clear()

        # NQ05 foreignOnly blocks domestic buyer, allows foreign seller2
        self.chain.foreign_only[TOKEN_ADDR.lower()] = True
        r_dom = self._submit_order("buyer", BUYER_PK, side=0, salt=304)
        self.assertIn(r_dom.status_code, (400, 403), r_dom.text)
        r_for = self._submit_order("seller2", SELLER2_PK, side=1, salt=305)
        self.assertEqual(r_for.status_code, 200, r_for.text)
        self.chain.foreign_only[TOKEN_ADDR.lower()] = False

        # Halted asset rejected
        self.chain.trading_paused[TOKEN_ADDR.lower()] = True
        r_halt = self._submit_order("buyer", BUYER_PK, side=0, salt=306)
        self.assertIn(r_halt.status_code, (400, 409), r_halt.text)


class TestOrderbookMatchingAndSettlement(OrderbookTestBase):
    def test_full_match_executes_at_sell_price(self):
        # Resting sell at 50 mUSDC
        r_sell = self._submit_order("seller", SELLER_PK, side=1, amount=40 * E18, price=50_000_000, salt=1)
        self.assertEqual(r_sell.status_code, 200, r_sell.text)
        # Crossing buy at 55 mUSDC -> execution price MUST be 50 mUSDC (sell price)
        r_buy = self._submit_order("buyer", BUYER_PK, side=0, amount=40 * E18, price=55_000_000, salt=2)
        self.assertEqual(r_buy.status_code, 200, r_buy.text)

        body = r_buy.json()
        self.assertEqual(body["order"]["status"], "filled")
        self.assertEqual(body["order"]["filled_raw"], str(40 * E18))
        self.assertEqual(len(body["fills"]), 1)
        fill = body["fills"][0]
        self.assertEqual(fill["status"], "settled")
        self.assertEqual(fill["price_raw"], "50000000")
        self.assertEqual(fill["fill_amount_raw"], str(40 * E18))
        self.assertTrue(fill["tx_hash"].startswith("0x"))
        # Verify operator key was used
        used_pk = self.chain.settle_calls[0][0]
        self.assertEqual(used_pk.lower(), get_settings().order_settlement_operator_key.lower())

        # Audit log verified
        ok, bad_id = wf.verify_chain(self.db)
        self.assertTrue(ok, f"audit chain broken at {bad_id}")

    def test_partial_fills_and_price_time_priority_and_book_aggregation(self):
        # Two sells at 52 (older and newer) and one sell at 50 (best ask)
        r_s_52_old = self._submit_order("seller", SELLER_PK, side=1, amount=30 * E18, price=52_000_000, salt=10)
        r_s_52_new = self._submit_order("seller2", SELLER2_PK, side=1, amount=50 * E18, price=52_000_000, salt=11)
        r_s_50 = self._submit_order("seller2", SELLER2_PK, side=1, amount=20 * E18, price=50_000_000, salt=12)
        self.assertEqual(r_s_52_old.status_code, 200)
        self.assertEqual(r_s_52_new.status_code, 200)
        self.assertEqual(r_s_50.status_code, 200)

        # Resting low buy at 45 (does not cross)
        r_b_45 = self._submit_order("buyer", BUYER_PK, side=0, amount=15 * E18, price=45_000_000, salt=13)
        self.assertEqual(r_b_45.json()["order"]["status"], "open")

        # Aggressive buy for 60 @ 53: should match 20 @ 50 (s_50 -> filled), 30 @ 52 (s_52_old -> filled),
        # and 10 @ 52 (s_52_new -> partially_filled with 40 remaining)
        r_b_53 = self._submit_order("buyer", BUYER_PK, side=0, amount=60 * E18, price=53_000_000, salt=14)
        self.assertEqual(r_b_53.status_code, 200, r_b_53.text)
        b_data = r_b_53.json()
        self.assertEqual(b_data["order"]["status"], "filled")
        self.assertEqual(len(b_data["fills"]), 3)
        self.assertEqual(
            [(f["sell_order_id"], f["fill_amount_raw"], f["price_raw"]) for f in b_data["fills"]],
            [
                (r_s_50.json()["order"]["id"], str(20 * E18), "50000000"),
                (r_s_52_old.json()["order"]["id"], str(30 * E18), "52000000"),
                (r_s_52_new.json()["order"]["id"], str(10 * E18), "52000000"),
            ],
        )

        # Check fills endpoint
        r_fills = self.client.get(f"/orderbook/orders/{b_data['order']['id']}/fills")
        self.assertEqual(r_fills.status_code, 200)
        self.assertEqual(len(r_fills.json()), 3)

        # Check orderbook depth: 1 bid level (45e6, 15e18), 1 ask level (52e6, 40e18), last price 52e6
        r_book = self.client.get(f"/orderbook/assets/{self.asset.id}/book")
        self.assertEqual(r_book.status_code, 200, r_book.text)
        book = r_book.json()
        self.assertEqual(book["bids"], [{"price_raw": "45000000", "total_remaining_raw": str(15 * E18), "order_count": 1}])
        self.assertEqual(book["asks"], [{"price_raw": "52000000", "total_remaining_raw": str(40 * E18), "order_count": 1}])
        self.assertEqual(book["last_trade"]["price_raw"], "52000000")

    def test_self_trade_skipped_same_maker_and_same_onchainid_but_matches_other(self):
        # Buyer places sell via primary wallet and another sell via linked wallet (same IDENTITY_BUYER)
        r_s_primary = self._submit_order("buyer", BUYER_PK, side=1, amount=10 * E18, price=50_000_000, salt=20)
        r_s_linked = self._submit_order("buyer", BUYER_LINKED_PK, side=1, amount=10 * E18, price=50_000_000, salt=21)
        # Seller places sell at 51
        r_s_other = self._submit_order("seller", SELLER_PK, side=1, amount=10 * E18, price=51_000_000, salt=22)
        self.assertEqual(r_s_primary.status_code, 200)
        self.assertEqual(r_s_linked.status_code, 200)
        self.assertEqual(r_s_other.status_code, 200)

        # Buyer places buy @ 52: MUST skip both own primary and linked sells, and match seller @ 51!
        r_buy = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=52_000_000, salt=23)
        self.assertEqual(r_buy.status_code, 200, r_buy.text)
        self.assertEqual(len(r_buy.json()["fills"]), 1)
        self.assertEqual(r_buy.json()["fills"][0]["sell_order_id"], r_s_other.json()["order"]["id"])
        self.assertEqual(r_buy.json()["fills"][0]["price_raw"], "51000000")

    def test_settle_revert_keeps_orders_on_book_records_error_and_notifies_investor(self):
        # Resting sell with insufficient allowance simulated on settle
        r_sell = self._submit_order("seller", SELLER_PK, side=1, amount=20 * E18, price=50_000_000, salt=30)
        self.assertEqual(r_sell.status_code, 200)
        sell_id = r_sell.json()["order"]["id"]

        def _revert_allowance(*_args):
            raise ChainError(revert_detail("InsufficientAssetAllowance(uint256,uint256)"))

        self.chain.settle_behavior = _revert_allowance
        r_buy = self._submit_order("buyer", BUYER_PK, side=0, amount=20 * E18, price=50_000_000, salt=31)
        self.assertEqual(r_buy.status_code, 200, r_buy.text)

        b_data = r_buy.json()
        self.assertEqual(b_data["order"]["status"], "open")
        self.assertEqual(b_data["order"]["filled_raw"], "0")
        self.assertEqual(len(b_data["fills"]), 1)
        self.assertEqual(b_data["fills"][0]["status"], "reverted")

        # Seller order still on book with error_code = insufficient_allowance + notification created
        self._as("seller")
        my_sell = self.client.get("/orderbook/my-orders").json()["items"]
        target = next(o for o in my_sell if o["id"] == sell_id)
        self.assertEqual(target["status"], "open")
        self.assertEqual(target["error_code"], "insufficient_allowance")
        notifs = self.db.query(Notification).filter(Notification.user_id == self.users["seller"].id).all()
        self.assertGreaterEqual(len(notifs), 1)
        self.assertEqual(notifs[-1].category, "trade")

        # Insufficient balance on buyer notifies buyer and keeps orders on book
        self.db.query(Notification).delete()
        self.db.commit()

        def _revert_balance(*_args):
            raise ChainError(revert_detail("InsufficientPayment(uint256,uint256)"))

        self.chain.settle_behavior = _revert_balance
        r_buy2 = self._submit_order("buyer", BUYER_PK, side=0, amount=5 * E18, price=50_000_000, salt=32)
        self.assertEqual(r_buy2.status_code, 200)
        self.assertEqual(r_buy2.json()["order"]["status"], "open")
        self.assertEqual(r_buy2.json()["order"]["error_code"], "insufficient_balance")
        buyer_notifs = self.db.query(Notification).filter(Notification.user_id == self.users["buyer"].id).all()
        self.assertGreaterEqual(len(buyer_notifs), 1)


class TestOrderbookCancelExpirySyncAndHalt(OrderbookTestBase):
    def test_cancel_with_eip712_signature_and_reject_non_maker(self):
        r_buy = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=50_000_000, salt=40)
        order_id = r_buy.json()["order"]["id"]
        order_hash = r_buy.json()["order"]["order_hash"]

        domain = eip712.make_order_settlement_domain(CHAIN_ID, SETTLEMENT_ADDR)
        cancel_td = eip712.cancel_order_typed_data(domain, order_hash=order_hash)

        # Stranger cannot cancel
        self._as("stranger")
        stranger_sig = eip712.sign(cancel_td, STRANGER_PK)
        self.assertEqual(self.client.post(f"/orderbook/orders/{order_id}/cancel", json={"signature": stranger_sig}).status_code, 403)

        # Buyer without signature triggers 409 wallet_action_required (never signs for investor)
        self._as("buyer")
        r_no_sig = self.client.post(f"/orderbook/orders/{order_id}/cancel")
        self.assertEqual(r_no_sig.status_code, 409, r_no_sig.text)
        self.assertEqual(r_no_sig.json()["detail"]["code"], "wallet_action_required")
        self.assertEqual(r_no_sig.json()["detail"]["typed_data"]["primaryType"], "CancelOrder")

        # Buyer signing with wrong key or malformed signature fails 400
        self.assertEqual(self.client.post(f"/orderbook/orders/{order_id}/cancel", json={"signature": stranger_sig}).status_code, 400)
        self.assertEqual(self.client.post(f"/orderbook/orders/{order_id}/cancel", json={"signature": ""}).status_code, 400)

        # Valid CancelOrder signature cancels
        buyer_sig = eip712.sign(cancel_td, BUYER_PK)
        r_can = self.client.post(f"/orderbook/orders/{order_id}/cancel", json={"signature": buyer_sig})
        self.assertEqual(r_can.status_code, 200, r_can.text)
        self.assertEqual(r_can.json()["status"], "cancelled")

    def test_expired_orders_transition_when_reading_book_except_for_auditor(self):
        r_buy = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=50_000_000, expiry=self.chain.now + 60, salt=50)
        order_id = r_buy.json()["order"]["id"]

        # Advance chain clock past expiry
        self.chain.now += 120

        # Auditor read must NOT mutate DB
        self._as("auditor")
        r_aud = self.client.get(f"/orderbook/assets/{self.asset.id}/book")
        self.assertEqual(r_aud.status_code, 200)
        self.assertEqual(r_aud.json()["bids"], [])
        self.db.expire_all()
        from app.models.db import Order

        self.assertEqual(self.db.get(Order, order_id).status, "open")

        # Investor read transitions expired order in DB + audit log
        self._as("buyer")
        r_inv = self.client.get(f"/orderbook/assets/{self.asset.id}/book")
        self.assertEqual(r_inv.status_code, 200)
        self.db.expire_all()
        self.assertEqual(self.db.get(Order, order_id).status, "expired")

    def test_sync_events_cancelled_nonce_incremented_settled_and_trading_paused(self):
        r_b1 = self._submit_order("buyer", BUYER_PK, side=0, amount=20 * E18, price=50_000_000, nonce=0, salt=60)
        r_s1 = self._submit_order("seller", SELLER_PK, side=1, amount=20 * E18, price=55_000_000, nonce=0, salt=61)
        b1_id = r_b1.json()["order"]["id"]
        b1_hash = r_b1.json()["order"]["order_hash"]
        s1_id = r_s1.json()["order"]["id"]
        s1_hash = r_s1.json()["order"]["order_hash"]

        # Simulate external chain events: partial OrderSettled (5e18), OrderCancelled on s1, NonceIncremented on buyer, TradingPausedUpdated
        self.chain.block_number += 1
        self.chain.events["OrderSettled"].append(
            {
                "blockNumber": self.chain.block_number,
                "transactionIndex": 0,
                "logIndex": 0,
                "transactionHash": "0x" + "aa" * 32,
                "args": {
                    "buyHash": bytes.fromhex(b1_hash[2:]),
                    "sellHash": bytes.fromhex(s1_hash[2:]),
                    "assetToken": TOKEN_ADDR,
                    "buyer": self.users["buyer"].address,
                    "seller": self.users["seller"].address,
                    "fillAmount": 5 * E18,
                    "price": 50_000_000,
                    "cost": 250_000_000,
                    "fee": 1_250_000,
                    "tax": 250_000,
                },
            }
        )
        self.chain.events["OrderCancelled"].append(
            {
                "blockNumber": self.chain.block_number,
                "transactionIndex": 1,
                "logIndex": 1,
                "transactionHash": "0x" + "bb" * 32,
                "args": {"orderHash": bytes.fromhex(s1_hash[2:]), "maker": self.users["seller"].address},
            }
        )
        self.chain.events["NonceIncremented"].append(
            {
                "blockNumber": self.chain.block_number,
                "transactionIndex": 2,
                "logIndex": 2,
                "transactionHash": "0x" + "cc" * 32,
                "args": {"maker": self.users["buyer"].address, "newNonce": 1},
            }
        )
        self.chain.events["TradingPausedUpdated"].append(
            {
                "blockNumber": self.chain.block_number,
                "transactionIndex": 3,
                "logIndex": 3,
                "transactionHash": "0x" + "dd" * 32,
                "args": {"assetToken": TOKEN_ADDR, "paused": True, "compliance": self.users["compliance"].address},
            }
        )

        self._as("compliance")
        r_sync = self.client.post("/orderbook/sync")
        self.assertEqual(r_sync.status_code, 200, r_sync.text)

        from app.models.db import AssetTradingHalt, Order

        self.db.expire_all()
        b1 = self.db.get(Order, b1_id)
        s1 = self.db.get(Order, s1_id)
        self.assertEqual(b1.filled_raw, str(5 * E18))
        self.assertEqual(b1.status, "cancelled")
        self.assertEqual(b1.error_code, "nonce_invalidated")
        self.assertEqual(s1.filled_raw, str(5 * E18))
        self.assertEqual(s1.status, "cancelled")
        halt = self.db.query(AssetTradingHalt).filter_by(asset_id=self.asset.id).one()
        self.assertTrue(halt.halted)

        # Idempotent re-sync does not double-count filled_raw
        r_sync2 = self.client.post("/orderbook/sync")
        self.assertEqual(r_sync2.status_code, 200)
        self.db.expire_all()
        self.assertEqual(self.db.get(Order, b1_id).filled_raw, str(5 * E18))

    def test_compliance_halt_and_resume_preserves_open_and_partially_filled_states(self):
        # Create one open buy (45) and one partially_filled sell (20/50 filled)
        r_s = self._submit_order("seller", SELLER_PK, side=1, amount=50 * E18, price=50_000_000, salt=70)
        r_b_part = self._submit_order("buyer", BUYER_PK, side=0, amount=20 * E18, price=50_000_000, salt=71)
        r_b_open = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=45_000_000, salt=72)
        self.assertEqual(r_s.status_code, 200)
        self.assertEqual(r_b_part.status_code, 200)
        self.assertEqual(r_b_open.status_code, 200)

        sell_id = r_s.json()["order"]["id"]
        open_id = r_b_open.json()["order"]["id"]

        # RBAC: non-compliance rejected
        for role in ("admin", "issuer", "buyer", "auditor"):
            self._as(role)
            self.assertEqual(self.client.post(f"/orderbook/assets/{self.asset.id}/halt", json={"reason": "x"}).status_code, 403)
            self.assertEqual(self.client.post(f"/orderbook/assets/{self.asset.id}/resume", json={"reason": "x"}).status_code, 403)

        # Compliance halts
        self._as("compliance")
        r_halt = self.client.post(f"/orderbook/assets/{self.asset.id}/halt", json={"reason": "Điều tra pháp lý"})
        self.assertEqual(r_halt.status_code, 200, r_halt.text)
        self.assertTrue(r_halt.json()["halted"])
        self.assertTrue(self.chain.trading_paused[TOKEN_ADDR.lower()])

        from app.models.db import Order

        self.db.expire_all()
        self.assertEqual(self.db.get(Order, sell_id).status, "halted")
        self.assertEqual(self.db.get(Order, open_id).status, "halted")

        # Compliance resumes -> sell returns to partially_filled, open returns to open
        r_res = self.client.post(f"/orderbook/assets/{self.asset.id}/resume", json={"reason": "Hoàn tất rà soát"})
        self.assertEqual(r_res.status_code, 200, r_res.text)
        self.assertFalse(r_res.json()["halted"])
        self.assertFalse(self.chain.trading_paused[TOKEN_ADDR.lower()])

        self.db.expire_all()
        self.assertEqual(self.db.get(Order, sell_id).status, "partially_filled")
        self.assertEqual(self.db.get(Order, open_id).status, "open")

        ok, bad_id = wf.verify_chain(self.db)
        self.assertTrue(ok, f"audit chain broken at {bad_id}")

    def test_resume_marks_halted_order_that_expired_during_halt_as_expired(self):
        r_buy = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=50_000_000, expiry=self.chain.now + 60, salt=75)
        self.assertEqual(r_buy.status_code, 200)
        buy_id = r_buy.json()["order"]["id"]

        self._as("compliance")
        self.assertEqual(self.client.post(f"/orderbook/assets/{self.asset.id}/halt", json={"reason": "pause"}).status_code, 200)
        self.chain.now += 120
        self.assertEqual(self.client.post(f"/orderbook/assets/{self.asset.id}/resume", json={"reason": "resume"}).status_code, 200)

        from app.models.db import Order

        self.db.expire_all()
        self.assertEqual(self.db.get(Order, buy_id).status, "expired")


class TestOrderbookEdgeCases(OrderbookTestBase):
    def test_price_band_oracle_fallback_flagged_expired_and_skip(self):
        # 1. Token valuationPerToken == 0 and oracle == 0 -> band check skipped
        self.chain.valuation_per_token[TOKEN_ADDR.lower()] = 0
        r_skip = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=120_000_000, salt=80)
        self.assertEqual(r_skip.status_code, 200, r_skip.text)

        # 2. Oracle valuation 100_000e6 for 1000 tokens => 100e6/token, band +-20% => [80e6, 120e6]
        self.chain.oracle_valuations[TOKEN_ADDR.lower()] = (
            100_000_000_000, 100_000_000_000, self.chain.now, self.chain.now + 3600,
            self.chain.now, 2, False, b"\x01" * 32, b"\x02" * 32,
        )
        r_out = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=120_000_001, salt=81)
        self.assertEqual(r_out.status_code, 400, r_out.text)
        r_in = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=100_000_000, salt=82)
        self.assertEqual(r_in.status_code, 200, r_in.text)

        # 3. Oracle flagged -> fail closed
        self.chain.oracle_valuations[TOKEN_ADDR.lower()] = (
            100_000_000_000, 100_000_000_000, self.chain.now, self.chain.now + 3600,
            self.chain.now, 1, True, b"\x01" * 32, b"\x02" * 32,
        )
        r_flag = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=100_000_000, salt=83)
        self.assertEqual(r_flag.status_code, 400, r_flag.text)

        # 4. Oracle expired -> fail closed
        self.chain.oracle_valuations[TOKEN_ADDR.lower()] = (
            100_000_000_000, 100_000_000_000, self.chain.now - 7200, self.chain.now - 10,
            self.chain.now - 7200, 2, False, b"\x01" * 32, b"\x02" * 32,
        )
        r_oexp = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=100_000_000, salt=84)
        self.assertEqual(r_oexp.status_code, 400, r_oexp.text)

    def test_one_sell_matches_two_buys_in_price_time_priority_at_sell_price(self):
        # Two buys at 55 (older vs newer) and one at 52
        r_b_52 = self._submit_order("buyer", BUYER_PK, side=0, amount=20 * E18, price=52_000_000, salt=90)
        r_b_55_old = self._submit_order("buyer", BUYER_PK, side=0, amount=30 * E18, price=55_000_000, salt=91)
        r_b_55_new = self._submit_order("seller2", SELLER2_PK, side=0, amount=40 * E18, price=55_000_000, salt=92)
        self.assertEqual(r_b_52.status_code, 200)
        self.assertEqual(r_b_55_old.status_code, 200)
        self.assertEqual(r_b_55_new.status_code, 200)

        # Sell 50 @ 50 -> matches 30 from b_55_old first, then 20 from b_55_new; both execute at 50!
        r_sell = self._submit_order("seller", SELLER_PK, side=1, amount=50 * E18, price=50_000_000, salt=93)
        self.assertEqual(r_sell.status_code, 200, r_sell.text)
        fills = r_sell.json()["fills"]
        self.assertEqual(
            [(f["buy_order_id"], f["fill_amount_raw"], f["price_raw"]) for f in fills],
            [
                (r_b_55_old.json()["order"]["id"], str(30 * E18), "50000000"),
                (r_b_55_new.json()["order"]["id"], str(20 * E18), "50000000"),
            ],
        )

    def test_reverted_sell_does_not_block_healthy_sell_for_incoming_buy(self):
        r_bad_sell = self._submit_order("seller", SELLER_PK, side=1, amount=10 * E18, price=50_000_000, salt=100)
        r_good_sell = self._submit_order("seller2", SELLER2_PK, side=1, amount=10 * E18, price=51_000_000, salt=101)
        bad_sell_addr = self.users["seller"].address.lower()

        def _revert_for_seller(_buy, _bsig, sell, _ssig, _amt):
            if sell[0].lower() == bad_sell_addr:
                raise ChainError(revert_detail("InsufficientAssetBalance(uint256,uint256)"))

        self.chain.settle_behavior = _revert_for_seller
        r_buy = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=52_000_000, salt=102)
        self.assertEqual(r_buy.status_code, 200, r_buy.text)
        body = r_buy.json()
        self.assertEqual(body["order"]["status"], "filled")
        self.assertEqual([f["status"] for f in body["fills"]], ["reverted", "settled"])
        self.assertEqual(body["fills"][1]["sell_order_id"], r_good_sell.json()["order"]["id"])
        from app.models.db import Order

        self.db.expire_all()
        self.assertEqual(self.db.get(Order, r_bad_sell.json()["order"]["id"]).status, "open")
        self.assertEqual(self.db.get(Order, r_bad_sell.json()["order"]["id"]).error_code, "insufficient_balance")

    def test_sync_multiple_settled_events_for_same_order_does_not_double_count_chain_filled(self):
        r_b = self._submit_order("buyer", BUYER_PK, side=0, amount=50 * E18, price=50_000_000, salt=110)
        r_s1 = self._submit_order("seller", SELLER_PK, side=1, amount=20 * E18, price=52_000_000, salt=111)
        r_s2 = self._submit_order("seller2", SELLER2_PK, side=1, amount=30 * E18, price=53_000_000, salt=112)
        b_id = r_b.json()["order"]["id"]
        b_hash = r_b.json()["order"]["order_hash"]
        s1_hash = r_s1.json()["order"]["order_hash"]
        s2_hash = r_s2.json()["order"]["order_hash"]

        # Two separate external settles totaling 50e18 on-chain for buyer order
        self.chain.filled[b_hash.lower()] = 50 * E18
        self.chain.filled[s1_hash.lower()] = 20 * E18
        self.chain.filled[s2_hash.lower()] = 30 * E18
        self.chain.block_number += 1
        self.chain.events["OrderSettled"].extend([
            {
                "blockNumber": self.chain.block_number,
                "transactionIndex": 0,
                "logIndex": 0,
                "transactionHash": "0x" + "e1" * 32,
                "args": {
                    "buyHash": bytes.fromhex(b_hash[2:]), "sellHash": bytes.fromhex(s1_hash[2:]),
                    "assetToken": TOKEN_ADDR, "buyer": self.users["buyer"].address,
                    "seller": self.users["seller"].address, "fillAmount": 20 * E18,
                    "price": 50_000_000, "cost": 1_000_000_000, "fee": 5_000_000, "tax": 1_000_000,
                },
            },
            {
                "blockNumber": self.chain.block_number,
                "transactionIndex": 1,
                "logIndex": 1,
                "transactionHash": "0x" + "e2" * 32,
                "args": {
                    "buyHash": bytes.fromhex(b_hash[2:]), "sellHash": bytes.fromhex(s2_hash[2:]),
                    "assetToken": TOKEN_ADDR, "buyer": self.users["buyer"].address,
                    "seller": self.users["seller2"].address, "fillAmount": 30 * E18,
                    "price": 50_000_000, "cost": 1_500_000_000, "fee": 7_500_000, "tax": 1_500_000,
                },
            },
        ])

        # Also check investor can call /sync
        self._as("buyer")
        r_sync = self.client.post("/orderbook/sync")
        self.assertEqual(r_sync.status_code, 200, r_sync.text)

        from app.models.db import Order

        self.db.expire_all()
        b_row = self.db.get(Order, b_id)
        self.assertEqual(b_row.filled_raw, str(50 * E18))
        self.assertEqual(b_row.status, "filled")

    def test_reassigned_linked_wallet_does_not_leak_prior_orders_to_new_user(self):
        # Buyer places an order using BUYER_LINKED_PK
        r_b = self._submit_order("buyer", BUYER_LINKED_PK, side=0, amount=10 * E18, price=50_000_000, salt=120)
        self.assertEqual(r_b.status_code, 200)
        order_id = r_b.json()["order"]["id"]
        order_hash = r_b.json()["order"]["order_hash"]

        # Unlink from buyer and re-approve for stranger
        lw = self.db.query(LinkedWallet).filter(LinkedWallet.user_id == self.users["buyer"].id).one()
        lw.status = "unlinked"
        self.db.add(
            LinkedWallet(
                user_id=self.users["stranger"].id,
                address=lw.address,
                address_lower=lw.address_lower,
                identity=IDENTITY_SELLER,
                status="approved",
                message="link2",
                signature="0x" + "22" * 65,
            )
        )
        self.db.commit()

        self._as("stranger")
        my = self.client.get("/orderbook/my-orders").json()["items"]
        self.assertFalse(any(o["id"] == order_id for o in my))
        cancel_td = eip712.cancel_order_typed_data(
            eip712.make_order_settlement_domain(CHAIN_ID, SETTLEMENT_ADDR), order_hash=order_hash
        )
        sig = eip712.sign(cancel_td, BUYER_LINKED_PK)
        self.assertEqual(self.client.post(f"/orderbook/orders/{order_id}/cancel", json={"signature": sig}).status_code, 403)

    def test_post_2038_expiry_and_large_nonce_persist_with_bigint(self):
        import sqlalchemy as sa
        from app.models.db import Order

        self.assertIsInstance(Order.__table__.c.expiry.type, sa.BigInteger)
        self.assertIsInstance(Order.__table__.c.nonce.type, sa.BigInteger)

        large_val = 3_000_000_000  # > 2^31 - 1 (2,147,483,647)
        self.chain.nonces[self.users["buyer"].address.lower()] = large_val
        r = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=PRICE_50, expiry=large_val, nonce=large_val, salt=125)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["order"]["expiry"], large_val)
        self.assertEqual(r.json()["order"]["nonce"], large_val)

    def test_sync_trading_paused_updated_does_not_overwrite_halt_reason_or_duplicate_audit(self):
        from app.models.db import AssetTradingHalt

        self._as("compliance")
        r_halt = self.client.post(f"/orderbook/assets/{self.asset.id}/halt", json={"reason": "Điều tra pháp lý"})
        self.assertEqual(r_halt.status_code, 200, r_halt.text)
        audit_before = self.db.query(StateTransition).filter(StateTransition.entity_type == "trading_halt").count()
        self.assertEqual(audit_before, 1)

        # Sync reads the TradingPausedUpdated event emitted by the halt tx above
        r_sync = self.client.post("/orderbook/sync")
        self.assertEqual(r_sync.status_code, 200, r_sync.text)
        self.assertEqual(r_sync.json()["halts_updated"], 0)

        self.db.expire_all()
        halt = self.db.query(AssetTradingHalt).filter_by(asset_id=self.asset.id).one()
        self.assertEqual(halt.reason, "Điều tra pháp lý")
        self.assertEqual(halt.actor, "compliance")
        audit_after = self.db.query(StateTransition).filter(StateTransition.entity_type == "trading_halt").count()
        self.assertEqual(audit_after, 1)

        # An external resume event (state actually changed) IS synced
        self.chain.block_number += 1
        self.chain.events["TradingPausedUpdated"].append(
            {
                "blockNumber": self.chain.block_number,
                "transactionIndex": 0,
                "logIndex": 0,
                "transactionHash": "0x" + "f1" * 32,
                "args": {"assetToken": TOKEN_ADDR, "paused": False, "compliance": self.users["compliance"].address},
            }
        )
        r_sync2 = self.client.post("/orderbook/sync")
        self.assertEqual(r_sync2.status_code, 200)
        self.assertEqual(r_sync2.json()["halts_updated"], 1)
        self.db.expire_all()
        self.assertFalse(self.db.query(AssetTradingHalt).filter_by(asset_id=self.asset.id).one().halted)
        ok, bad_id = wf.verify_chain(self.db)
        self.assertTrue(ok, f"audit chain broken at {bad_id}")

    def test_concurrent_match_asset_orders_serializes_per_asset_without_double_settle(self):
        from app.models.db import Order
        from app.services import orderbook as svc

        # Seed 1 sell (10) and 1 buy (10) directly without matching yet
        sell_msg, sell_sig = self._sign_order(SELLER_PK, side=1, amount=10 * E18, price=PRICE_50, salt=130)
        buy_msg, buy_sig = self._sign_order(BUYER_PK, side=0, amount=10 * E18, price=PRICE_50, salt=131)
        domain = eip712.make_order_settlement_domain(CHAIN_ID, SETTLEMENT_ADDR)
        for msg, sig, uid, ident, side_s in (
            (sell_msg, sell_sig, self.users["seller"].id, IDENTITY_SELLER, "sell"),
            (buy_msg, buy_sig, self.users["buyer"].id, IDENTITY_BUYER, "buy"),
        ):
            td = eip712.order_typed_data(
                domain, maker=msg["maker"], asset_token=TOKEN_ADDR, side=int(msg["side"]),
                amount=int(msg["amount"]), price_per_token=int(msg["pricePerToken"]),
                expiry=int(msg["expiry"]), nonce=int(msg["nonce"]), salt=int(msg["salt"]),
            )
            self.db.add(Order(
                asset_id=self.asset.id, user_id=uid, maker=msg["maker"], maker_identity=ident,
                asset_token=TOKEN_ADDR, side=side_s, amount_raw=msg["amount"], filled_raw="0",
                price_raw=msg["pricePerToken"], expiry=int(msg["expiry"]), nonce=int(msg["nonce"]),
                salt=msg["salt"], order_hash=eip712.digest_of(td), signature=sig, status="open",
            ))
        self.db.commit()

        in_settle = threading.Event()
        release_settle = threading.Event()
        orig_send = self.chain.send_signed_tx

        def _blocking_send(**kwargs):
            if kwargs["fn"].fn_name == "settle" and not in_settle.is_set():
                in_settle.set()
                release_settle.wait(timeout=5.0)
            return orig_send(**kwargs)

        errors: list[Exception] = []

        def _worker():
            s = self.Session()
            try:
                asset_row = s.get(RealEstate, self.asset.id)
                svc.match_asset_orders(s, asset_row)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
            finally:
                s.close()

        with mock.patch("app.services.orderbook.send_signed_tx", side_effect=_blocking_send):
            t1 = threading.Thread(target=_worker)
            t2 = threading.Thread(target=_worker)
            t1.start()
            self.assertTrue(in_settle.wait(timeout=5.0))
            t2.start()
            # Give Thread 2 a moment to enter match_asset_orders while Thread 1 is inside settle()
            time.sleep(0.15)
            release_settle.set()
            t1.join(timeout=5.0)
            t2.join(timeout=5.0)

        self.assertEqual(errors, [])
        self.assertEqual(len(self.chain.settle_calls), 1)
        self.db.expire_all()
        for o in self.db.query(Order).filter_by(asset_id=self.asset.id).all():
            self.assertEqual(o.filled_raw, str(10 * E18))
            self.assertEqual(o.status, "filled")

    def test_sync_order_settled_reconciles_existing_pending_fill_without_tx_hash(self):
        from app.models.db import Order, OrderFill

        r_b = self._submit_order("buyer", BUYER_PK, side=0, amount=10 * E18, price=50_000_000, salt=140)
        r_s = self._submit_order("seller", SELLER_PK, side=1, amount=10 * E18, price=55_000_000, salt=141)
        b_id = r_b.json()["order"]["id"]
        s_id = r_s.json()["order"]["id"]
        b_hash = r_b.json()["order"]["order_hash"]
        s_hash = r_s.json()["order"]["order_hash"]

        # Simulate crash after fill persisted as pending (tx_hash=None) and tx succeeded on chain
        pending_fill = OrderFill(
            asset_id=self.asset.id,
            buy_order_id=b_id,
            sell_order_id=s_id,
            fill_amount_raw=str(10 * E18),
            price_raw="50000000",
            cost_raw=str(10 * 50_000_000),
            status="pending",
            tx_hash=None,
            fee_raw="0",
            tax_raw="0",
        )
        self.db.add(pending_fill)
        self.db.commit()
        pending_id = pending_fill.id

        ev_tx = "0x" + "f9" * 32
        self.chain.block_number += 1
        self.chain.events["OrderSettled"].append(
            {
                "blockNumber": self.chain.block_number,
                "transactionIndex": 0,
                "logIndex": 0,
                "transactionHash": ev_tx,
                "args": {
                    "buyHash": bytes.fromhex(b_hash[2:]),
                    "sellHash": bytes.fromhex(s_hash[2:]),
                    "assetToken": TOKEN_ADDR,
                    "buyer": self.users["buyer"].address,
                    "seller": self.users["seller"].address,
                    "fillAmount": 10 * E18,
                    "price": 50_000_000,
                    "cost": 500_000_000,
                    "fee": 2_500_000,
                    "tax": 500_000,
                },
            }
        )

        self._as("compliance")
        r_sync = self.client.post("/orderbook/sync")
        self.assertEqual(r_sync.status_code, 200, r_sync.text)

        self.db.expire_all()
        fills = self.db.query(OrderFill).filter_by(buy_order_id=b_id, sell_order_id=s_id).all()
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0].id, pending_id)
        self.assertEqual(fills[0].status, "settled")
        self.assertEqual(fills[0].tx_hash, ev_tx)
        self.assertEqual(self.db.get(Order, b_id).status, "filled")
        self.assertEqual(self.db.get(Order, s_id).status, "filled")


if __name__ == "__main__":
    unittest.main()
