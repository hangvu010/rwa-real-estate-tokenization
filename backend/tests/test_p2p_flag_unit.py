"""P2-04: P2P off-market transfers disabled by default; escrow still credited for dividends."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.core.config import Settings, get_settings
from app.main import app
from app.models.db import Base, RealEstate, User, get_db
from app.services.auth import get_current_user
from app.services.holders import attribute_escrow, with_escrow_owners

E = 10**18
MARKET = "0x" + "33" * 20
SELLER = "0x" + "aa" * 20
TOKEN = "0x" + "11" * 20


def ck(a: str) -> str:
    return Web3.to_checksum_address(a)


class P2PFlagUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        self.addCleanup(self.engine.dispose)
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))

        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db = self.Session()
        self.addCleanup(self.db.close)

        prev_overrides = dict(app.dependency_overrides)
        self.addCleanup(self._restore_overrides, prev_overrides)

        self._saved_env = {k: os.environ.get(k) for k in ("LAB_MODE", "P2P_TRANSFER_ENABLED")}
        self.addCleanup(self._restore_env, self._saved_env)

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

        self.investor = User(
            username="inv",
            display_name="inv",
            role_label="investor",
            address="0x" + "01" * 20,
        )
        self.db.add(self.investor)
        self.db.flush()
        self.db.add(
            RealEstate(
                title="Escrow Asset",
                subtype="apartment",
                location="HN",
                symbol="ESC",
                token_address=TOKEN,
                issuer_id=self.investor.id,
            )
        )
        self.db.commit()

        uid = self.investor.id

        def _me():
            s = self.Session()
            try:
                return s.get(User, uid)
            finally:
                s.close()

        app.dependency_overrides[get_current_user] = _me

    @staticmethod
    def _restore_overrides(prev: dict) -> None:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)

    @staticmethod
    def _restore_env(saved: dict[str, str | None]) -> None:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()

    def _set_p2p(self, enabled: bool | None) -> None:
        self._restore_env(self._saved_env)
        os.environ.setdefault("LAB_MODE", "true")
        if enabled is None:
            os.environ.pop("P2P_TRANSFER_ENABLED", None)
        else:
            os.environ["P2P_TRANSFER_ENABLED"] = "true" if enabled else "false"
        get_settings.cache_clear()

    def test_p2p_disabled_by_default(self):
        # Ignore local .env that might set P2P_TRANSFER_ENABLED=true.
        settings = Settings(_env_file=None, lab_mode=True)
        self.assertFalse(settings.p2p_transfer_enabled)

    def test_config_exposes_p2p_flag(self):
        self._set_p2p(False)
        res = self.client.get("/config")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIs(res.json()["p2p_transfer_enabled"], False)

        self._set_p2p(True)
        res = self.client.get("/config")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIs(res.json()["p2p_transfer_enabled"], True)

    def test_transfer_returns_403_when_disabled(self):
        self._set_p2p(False)
        with (
            patch("app.api.assets._token_for_asset") as tok,
            patch("app.api.assets.send_address_tx") as send_tx,
        ):
            res = self.client.post(
                "/assets/1/transfer",
                json={"to": "0x" + "02" * 20, "amount": str(E)},
            )
        self.assertEqual(res.status_code, 403, res.text)
        self.assertEqual(res.json()["detail"], "p2p_disabled")
        tok.assert_not_called()
        send_tx.assert_not_called()

    def test_bad_amount_still_400_when_p2p_disabled(self):
        self._set_p2p(False)
        with patch("app.api.assets._token_for_asset") as tok:
            res = self.client.post(
                "/assets/1/transfer",
                json={"to": "0x" + "02" * 20, "amount": "0"},
            )
        self.assertEqual(res.status_code, 400, res.text)
        tok.assert_not_called()

    def test_transfer_allowed_when_enabled(self):
        self._set_p2p(True)
        token_mock = MagicMock()
        token_mock.functions.transfer.return_value = "FN"
        with (
            patch("app.api.assets._token_for_asset", return_value=(SimpleNamespace(token_address=TOKEN), token_mock)),
            patch("app.api.assets.send_address_tx", return_value="0xabc") as send_tx,
        ):
            res = self.client.post(
                "/assets/1/transfer",
                json={"to": "0x" + "02" * 20, "amount": str(E)},
            )
        self.assertEqual(res.status_code, 200, res.text)
        send_tx.assert_called_once()
        self.assertEqual(res.json()["tx_hash"], "0xabc")


class DividendEscrowConfirm(unittest.TestCase):
    """Confirm escrowed Marketplace tokens still credit the seller (dividends path)."""

    def test_attribute_escrow_credits_seller_for_dividend_snapshot(self):
        balances = {ck(MARKET): 6 * E, ck(SELLER): 4 * E}
        out = attribute_escrow(balances, {ck(SELLER): 6 * E}, MARKET)
        self.assertEqual(out[ck(SELLER)], 10 * E)
        self.assertNotIn(ck(MARKET), out)

    def test_with_escrow_owners_uses_marketplace_replay(self):
        balances = {ck(MARKET): 3 * E, ck(SELLER): E}
        market = SimpleNamespace(address=MARKET)
        with (
            patch("app.services.holders._marketplace", return_value=market),
            patch("app.services.holders.marketplace_escrow", return_value={ck(SELLER): 3 * E}) as esc,
        ):
            out = with_escrow_owners(balances, TOKEN, block=42)
        esc.assert_called_once()
        self.assertEqual(out, {ck(SELLER): 4 * E})

    def test_dividend_plan_calls_with_escrow_owners(self):
        """Business path: dividends.plan credits escrow via with_escrow_owners."""
        from app.api import dividends as dividends_api

        row = SimpleNamespace(id=1, token_address=TOKEN, symbol="ESC", create_tx_hash=None)
        balances = {ck(MARKET): 3 * E, ck(SELLER): E}
        credited = {ck(SELLER): 4 * E}
        token = MagicMock()
        token.functions.ISSUER_ROLE.return_value.call.return_value = b"\x00" * 32
        token.functions.hasRole.return_value.call.return_value = False
        token.functions.isFrozen.return_value.call.return_value = False
        token.functions.totalSupply.return_value.call.return_value = 4 * E
        registry = MagicMock()
        registry.functions.isVerified.return_value.call.return_value = True
        w3 = MagicMock()
        w3.eth.block_number = 99

        with (
            patch("app.api.dividends.get_web3", return_value=w3),
            patch("app.api.dividends.asset_token", return_value=token),
            patch("app.api.dividends.contract", return_value=registry),
            patch("app.api.dividends.holders_at", return_value=balances),
            patch("app.api.dividends.with_escrow_owners", return_value=credited) as weo,
            patch("app.api.dividends.user_by_address", return_value=None),
        ):
            out = dividends_api.plan(row, total=1000, db=MagicMock())

        weo.assert_called_once_with(balances, TOKEN, 99)
        self.assertEqual(len(out["payouts"]), 1)
        self.assertEqual(out["payouts"][0]["address"], ck(SELLER))
        self.assertEqual(out["payouts"][0]["balance"], str(4 * E))


if __name__ == "__main__":
    unittest.main()
