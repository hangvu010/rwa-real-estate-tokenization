"""Non-custodial investor signing (no chain: a fake web3 stands in for the node).

Investors sign in their browser wallet. The backend keeps only admin / issuer / compliance keys,
prepares the unsigned transaction (HTTP 409 wallet_action_required), then verifies the submitted
transaction (sender, target, calldata, success, not reused) before indexing it."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import ANVIL_PUBLIC_KEYS, LAB_DEFAULTS, Settings, get_settings
from app.main import app
from app.models.db import AuditSign, Base, User, WalletAction, get_db
from app.services import chain, wallet

INVESTOR_A_KEY = LAB_DEFAULTS["investor_a_private_key"]
INVESTOR_A = Account.from_key(INVESTOR_A_KEY).address
ADMIN = Account.from_key(LAB_DEFAULTS["admin_private_key"]).address
TARGET = "0x" + "c0" * 20
DATA = "0xa9059cbb" + "00" * 64


class FakeFn:
    """Stands in for a web3 ContractFunction: a target, calldata and a gas estimate."""

    address = TARGET
    args = ("fake",)

    def _encode_transaction_data(self):
        return DATA

    def estimate_gas(self, _tx):
        return 50_000


class FakeEth:
    def __init__(self):
        self.txs: dict[str, dict] = {}
        self.chain_id = 31337

    def get_transaction(self, h):
        return self.txs[h]

    def wait_for_transaction_receipt(self, h, timeout=120, poll_latency=0.25):
        return {"status": self.txs[h]["_status"], "transactionHash": h, "logs": [], "blockNumber": 1}

    def get_transaction_receipt(self, h):
        return self.wait_for_transaction_receipt(h)

    def get_block(self, _b):
        return {"baseFeePerGas": 0, "timestamp": 0}


class FakeW3(SimpleNamespace):
    pass


class WalletCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.eth = FakeEth()
        self.w3 = FakeW3(eth=self.eth, to_hex=lambda b: b)
        self._orig = (chain.get_web3, wallet.get_web3)
        chain.get_web3 = lambda: self.w3
        wallet.get_web3 = lambda: self.w3
        self.user = User(username="investorA", display_name="A", role_label="investor", address=INVESTOR_A)
        self.db.add(self.user)
        self.db.commit()

    def tearDown(self):
        chain.get_web3, wallet.get_web3 = self._orig
        wallet.set_request_context((), None, None)
        self.db.close()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def _mined(self, h, frm=INVESTOR_A, to=TARGET, data=DATA, status=1):
        self.eth.txs[h] = {"from": frm, "to": to, "input": data, "_status": status}


class KeyCustodyTest(WalletCase):
    def test_backend_has_no_investor_key_by_default(self):
        self.assertIsNone(chain.key_for_address(INVESTOR_A))
        self.assertIsNotNone(chain.key_for_address(ADMIN))

    def test_custodial_fallback_needs_lab_mode(self):
        with self.assertRaises(Exception):
            Settings(_env_file=None, lab_mode=False, lab_custodial_signing=True, jwt_secret="x" * 40,
                     pii_enc_key="11" * 32, admin_private_key="0x" + "a1" * 32,
                     issuer_private_key="0x" + "a2" * 32, compliance_private_key="0x" + "a3" * 32)

    def test_custodial_fallback_in_lab(self):
        os.environ["LAB_CUSTODIAL_SIGNING"] = "true"
        get_settings.cache_clear()
        try:
            self.assertEqual(chain.key_for_address(INVESTOR_A), INVESTOR_A_KEY)
        finally:
            os.environ.pop("LAB_CUSTODIAL_SIGNING")
            get_settings.cache_clear()


class PrepareTest(WalletCase):
    def test_investor_tx_becomes_wallet_request(self):
        with self.assertRaises(wallet.WalletActionRequired) as cm:
            chain.send_address_tx(address=INVESTOR_A, role_label="investor", user_id=self.user.id,
                                  action="buyPrimary", contract_name="PrimarySale", fn=FakeFn(), db=self.db)
        p = cm.exception.payload
        self.assertEqual(p["code"], "wallet_action_required")
        self.assertEqual(p["kind"], "tx")
        self.assertEqual(p["tx"]["from"], INVESTOR_A)
        self.assertEqual(p["tx"]["to"].lower(), TARGET)
        self.assertEqual(p["tx"]["data"], DATA)
        self.assertEqual(p["tx"]["chainId"], hex(31337))
        self.assertIsNone(p.get("action_id"))

    def test_finalized_action_is_stored(self):
        with self.assertRaises(wallet.WalletActionRequired) as cm:
            chain.send_address_tx(address=INVESTOR_A, role_label="investor", user_id=self.user.id,
                                  action="buyPrimary", contract_name="PrimarySale", fn=FakeFn(), db=self.db,
                                  wallet_action=("test.echo", {"n": 7}))
        action_id = cm.exception.payload["action_id"]
        row = self.db.query(WalletAction).filter_by(public_id=action_id).one()
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.data, DATA)


class VerifyTest(WalletCase):
    def _send_with(self, hashes):
        wallet.set_request_context(tuple(hashes), None, None)
        return chain.send_address_tx(address=INVESTOR_A, role_label="investor", user_id=self.user.id,
                                     action="list", contract_name="Marketplace", fn=FakeFn(), db=self.db)

    def test_matching_submitted_tx_is_accepted_and_audited(self):
        self._mined("0x" + "11" * 32)
        h = self._send_with(["0x" + "11" * 32])
        self.assertEqual(h, "0x" + "11" * 32)
        self.assertEqual(self.db.query(AuditSign).filter_by(tx_hash=h).count(), 1)

    def test_tx_from_other_sender_is_ignored(self):
        self._mined("0x" + "12" * 32, frm=ADMIN)
        with self.assertRaises(wallet.WalletActionRequired):
            self._send_with(["0x" + "12" * 32])

    def test_tx_with_other_calldata_is_ignored(self):
        self._mined("0x" + "13" * 32, data="0xdeadbeef")
        with self.assertRaises(wallet.WalletActionRequired):
            self._send_with(["0x" + "13" * 32])

    def test_reverted_tx_is_an_error(self):
        self._mined("0x" + "14" * 32, status=0)
        with self.assertRaises(chain.ChainError):
            self._send_with(["0x" + "14" * 32])

    def test_tx_hash_cannot_be_reused(self):
        self._mined("0x" + "15" * 32)
        self._send_with(["0x" + "15" * 32])
        with self.assertRaises(wallet.WalletActionRequired):
            self._send_with(["0x" + "15" * 32])


class ConfirmEndpointTest(WalletCase):
    def setUp(self):
        super().setUp()

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        from app.services.auth import get_current_user

        app.dependency_overrides[get_db] = _db
        uid = self.user.id
        app.dependency_overrides[get_current_user] = lambda: self.db.get(User, uid)
        self.client = TestClient(app)
        wallet.FINALIZERS["test.echo"] = lambda db, user, tx_hash, ctx: {"tx_hash": tx_hash, "n": ctx["n"]}

    def tearDown(self):
        app.dependency_overrides.clear()
        wallet.FINALIZERS.pop("test.echo", None)
        super().tearDown()

    def _pending(self):
        try:
            chain.send_address_tx(address=INVESTOR_A, role_label="investor", user_id=self.user.id,
                                  action="buyPrimary", contract_name="PrimarySale", fn=FakeFn(), db=self.db,
                                  wallet_action=("test.echo", {"n": 7}))
        except wallet.WalletActionRequired as exc:
            return exc.payload["action_id"]
        self.fail("expected a wallet request")

    def test_api_answers_409_with_the_unsigned_tx(self):
        from fastapi import APIRouter

        r = APIRouter()

        @r.post("/_t/wallet")
        def _t():
            chain.send_address_tx(address=INVESTOR_A, role_label="investor", user_id=None, action="x",
                                  contract_name="X", fn=FakeFn(), db=self.db)

        app.include_router(r)
        res = self.client.post("/_t/wallet")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["detail"]["code"], "wallet_action_required")

    def test_confirm_runs_the_finalizer_once(self):
        action_id = self._pending()
        self._mined("0x" + "21" * 32)
        res = self.client.post(f"/wallet/actions/{action_id}/confirm", json={"tx_hash": "0x" + "21" * 32})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json(), {"tx_hash": "0x" + "21" * 32, "n": 7})
        again = self.client.post(f"/wallet/actions/{action_id}/confirm", json={"tx_hash": "0x" + "21" * 32})
        self.assertEqual(again.status_code, 409)

    def test_confirm_rejects_a_mismatching_tx(self):
        action_id = self._pending()
        self._mined("0x" + "22" * 32, data="0xdeadbeef")
        res = self.client.post(f"/wallet/actions/{action_id}/confirm", json={"tx_hash": "0x" + "22" * 32})
        self.assertEqual(res.status_code, 400)

    def test_wallet_headers_reach_the_request_context(self):
        from fastapi import APIRouter

        r = APIRouter()

        @r.get("/_t/ctx")
        def _ctx():
            return {"tx": list(wallet.submitted_tx_hashes()), "sig": wallet.submitted_signature()}

        app.include_router(r)
        res = self.client.get("/_t/ctx", headers={"X-Wallet-Tx": "0xaa, 0xbb", "X-Wallet-Signature": "0x12",
                                                   "X-Wallet-Deadline": "99"})
        self.assertEqual(res.json(), {"tx": ["0xaa", "0xbb"], "sig": ["0x12", 99]})


class TypedDataTest(WalletCase):
    def test_investor_typed_data_needs_wallet(self):
        from app.api.signatures import _sign_or_verify

        typed = {"types": {}, "message": {"deadline": 5}}
        with self.assertRaises(wallet.WalletActionRequired) as cm:
            _sign_or_verify(typed, self.user, None)
        self.assertEqual(cm.exception.payload["kind"], "typed_data")
        self.assertEqual(cm.exception.payload["signer"], INVESTOR_A)


class OwnWalletRegistrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)

        def _db():
            s = Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)
        self.acct = Account.create()

    def tearDown(self):
        app.dependency_overrides.clear()
        os.unlink(self.tmp.name)

    def _body(self, sig):
        return {"username": "vitu", "password": "matkhau123", "display_name": "Vi Tu", "email": "v@x.vn",
                "full_name": "Nguyen Vi Tu", "cccd": "001203000123", "wallet_address": self.acct.address,
                "wallet_signature": sig}

    def test_register_with_own_wallet(self):
        from app.api.auth import wallet_link_message

        msg = wallet_link_message("vitu", self.acct.address)
        sig = Account.sign_message(encode_defunct(text=msg), self.acct.key).signature.hex()
        res = self.client.post("/auth/register", json=self._body("0x" + sig.removeprefix("0x")))
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["user"]["address"], self.acct.address)

    def test_register_with_wallet_needs_its_signature(self):
        other = Account.create()
        sig = Account.sign_message(encode_defunct(text="anything"), other.key).signature.hex()
        res = self.client.post("/auth/register", json=self._body("0x" + sig.removeprefix("0x")))
        self.assertEqual(res.status_code, 400)

    def test_public_keys_not_in_lab_list(self):
        self.assertIn(INVESTOR_A_KEY.lower(), ANVIL_PUBLIC_KEYS)


if __name__ == "__main__":
    unittest.main()


class TypedDataIsJsonSafe(unittest.TestCase):
    """Browser wallets JSON.parse the typed data: uint256 above 2**53 must travel as decimal strings."""

    def test_large_uints_become_strings(self):
        typed = {
            "domain": {"name": "X", "version": "1", "chainId": 31337, "verifyingContract": TARGET},
            "types": {"PurchaseAck": [{"name": "amount", "type": "uint256"}, {"name": "cid", "type": "string"}]},
            "primaryType": "PurchaseAck",
            "message": {"amount": 20 * 10**18 + 1, "cid": "bafy", "deadline": 1_900_000_000},
        }
        with self.assertRaises(wallet.WalletActionRequired) as ctx:
            wallet.require_typed_signature(typed, INVESTOR_A)
        payload = ctx.exception.payload
        msg = payload["typed_data"]["message"]
        self.assertEqual(msg["amount"], str(20 * 10**18 + 1))
        self.assertEqual(msg["deadline"], "1900000000")
        self.assertEqual(msg["cid"], "bafy")
        self.assertEqual(payload["typed_data"]["domain"]["chainId"], 31337)
        self.assertEqual(payload["deadline"], 1_900_000_000)
        self.assertEqual(typed["message"]["amount"], 20 * 10**18 + 1, "caller's dict is not mutated")
