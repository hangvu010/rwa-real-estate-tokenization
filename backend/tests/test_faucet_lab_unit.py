"""P1-09: MockUSDC faucet is lab-only; outside LAB_MODE POST /usdc/faucet returns 404
and GET /config exposes lab_mode so the UI hides faucet buttons."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.main import app
from app.models.db import Base, User, get_db
from app.services.auth import get_current_user

_FAUCET_CAP = 1_000_000 * 10**6

# Strong secrets so Settings accepts LAB_MODE=false (public Anvil keys are refused).
_STRONG = {
    "JWT_SECRET": "x" * 48,
    "PII_ENC_KEY": "11" * 32,
    "ADMIN_PRIVATE_KEY": "0x" + "a1" * 32,
    "ISSUER_PRIVATE_KEY": "0x" + "a2" * 32,
    "COMPLIANCE_PRIVATE_KEY": "0x" + "a3" * 32,
}
_LAB_ONLY_KEYS = (
    "INVESTOR_A_PRIVATE_KEY",
    "INVESTOR_B_PRIVATE_KEY",
    "EXTRA_LAB_KEYS",
    "BOARD_PRIVATE_KEYS",
    "APPRAISER_PRIVATE_KEYS",
)


def _usdc_contract_stub(balance: int = 10_000 * 10**6):
    class Fns:
        def balanceOf(self, _addr):
            return SimpleNamespace(call=lambda: balance)

        def faucet(self, amount):
            return SimpleNamespace(name="faucet", amount=amount)

        def transfer(self, to, amount):
            return SimpleNamespace(name="transfer", to=to, amount=amount)

    return SimpleNamespace(functions=Fns())


class FaucetLabOnlyTests(unittest.TestCase):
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

        self._saved_env = {k: os.environ.get(k) for k in ("LAB_MODE", *_STRONG, *_LAB_ONLY_KEYS)}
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
        self.users = {}
        for i, (name, role) in enumerate(
            [
                ("admin", "admin"),
                ("compliance", "compliance"),
                ("issuer", "issuer"),
                ("investor", "investor"),
                ("auditor", "auditor"),
            ]
        ):
            u = User(username=name, display_name=name, role_label=role, address="0x" + f"{i + 1:040x}")
            self.db.add(u)
            self.db.commit()
            self.users[name] = u.id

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

    def _set_lab_mode(self, enabled: bool) -> None:
        self._restore_env(self._saved_env)
        if enabled:
            os.environ["LAB_MODE"] = "true"
        else:
            for key, value in _STRONG.items():
                os.environ[key] = value
            for key in _LAB_ONLY_KEYS:
                os.environ[key] = ""
            os.environ["LAB_MODE"] = "false"
        get_settings.cache_clear()
        self.assertIs(get_settings().lab_mode, enabled)

    def as_user(self, name: str | None) -> None:
        if name is None:
            app.dependency_overrides.pop(get_current_user, None)
            return
        uid = self.users[name]

        def _me():
            s = self.Session()
            try:
                yield s.get(User, uid)
            finally:
                s.close()

        app.dependency_overrides[get_current_user] = _me

    def test_faucet_returns_404_outside_lab_for_investor_and_issuer(self):
        self._set_lab_mode(False)
        for role in ("investor", "issuer"):
            with self.subTest(role=role):
                self.as_user(role)
                with (
                    patch("app.api.usdc.contract") as mock_contract,
                    patch("app.api.usdc.send_address_tx") as mock_addr_tx,
                    patch("app.api.usdc.send_role_tx") as mock_role_tx,
                    patch("app.api.usdc.top_up_gas") as mock_top_up,
                ):
                    res = self.client.post("/usdc/faucet", json={"amount": "1000000"})
                self.assertEqual(res.status_code, 404, res.text)
                self.assertEqual(res.json()["detail"], "Not Found")
                mock_contract.assert_not_called()
                mock_addr_tx.assert_not_called()
                mock_role_tx.assert_not_called()
                mock_top_up.assert_not_called()

    def test_faucet_returns_404_outside_lab_for_unauthenticated_and_non_trader_roles(self):
        self._set_lab_mode(False)
        for role in (None, "admin", "compliance", "auditor"):
            with self.subTest(role=role):
                self.as_user(role)
                res = self.client.post("/usdc/faucet", json={"amount": "1000000"})
                self.assertEqual(res.status_code, 404, res.text)
                self.assertEqual(res.json()["detail"], "Not Found")

    def test_faucet_returns_404_outside_lab_even_with_malformed_or_missing_body(self):
        self._set_lab_mode(False)
        self.as_user("investor")
        cases = (
            ("empty_json", {"json": {}}),
            ("no_body", {}),
            ("bad_json", {"content": b"{bad", "headers": {"content-type": "application/json"}}),
        )
        for label, kwargs in cases:
            with self.subTest(case=label):
                res = self.client.post("/usdc/faucet", **kwargs)
                self.assertEqual(res.status_code, 404, res.text)
                self.assertEqual(res.json()["detail"], "Not Found")

    def test_usdc_balance_still_works_outside_lab(self):
        self._set_lab_mode(False)
        self.as_user("investor")
        stub = _usdc_contract_stub(balance=50_000_000)
        with patch("app.api.usdc.contract", return_value=stub):
            res = self.client.get("/usdc/me")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["balance"], "50000000")
        self.assertEqual(body["decimals"], 6)

    def test_faucet_works_in_lab_mode_for_custodial_and_browser_wallets(self):
        self._set_lab_mode(True)
        stub = _usdc_contract_stub(balance=10_000 * 10**6)

        for role in ("issuer", "investor"):
            with self.subTest(mode="custodial", role=role):
                self.as_user(role)
                with (
                    patch("app.api.usdc.contract", return_value=stub),
                    patch("app.api.usdc.key_for_address", return_value="0xkey"),
                    patch("app.api.usdc.send_address_tx", return_value="0x" + "aa" * 32) as mock_send,
                ):
                    res = self.client.post("/usdc/faucet", json={"amount": "1000000"})
                self.assertEqual(res.status_code, 200, res.text)
                body = res.json()
                self.assertEqual(body["amount"], "1000000")
                self.assertEqual(body["balance"], str(10_000 * 10**6))
                self.assertEqual(body["tx_hash"], "0x" + "aa" * 32)
                mock_send.assert_called_once()
                self.assertEqual(mock_send.call_args.kwargs["action"], "faucet")
                self.assertEqual(mock_send.call_args.kwargs["contract_name"], "MockUSDC")

        self.as_user("investor")
        with (
            patch("app.api.usdc.contract", return_value=stub),
            patch("app.api.usdc.key_for_address", return_value=None),
            patch("app.api.usdc.send_role_tx", side_effect=["0x" + "bb" * 32, "0x" + "cc" * 32]) as mock_role_tx,
            patch("app.api.usdc.top_up_gas") as mock_top_up,
        ):
            res = self.client.post("/usdc/faucet", json={"amount": "5000000"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["tx_hash"], "0x" + "cc" * 32)
        self.assertEqual(mock_role_tx.call_count, 2)
        self.assertEqual(mock_role_tx.call_args_list[0].args[0], "admin")
        self.assertEqual(mock_role_tx.call_args_list[0].args[2], "faucet")
        self.assertEqual(mock_role_tx.call_args_list[1].args[2], "faucetTransfer")
        mock_top_up.assert_called_once()

        # Cap check and role gate remain intact in LAB_MODE=true.
        over_cap = self.client.post("/usdc/faucet", json={"amount": str(_FAUCET_CAP + 1)})
        self.assertEqual(over_cap.status_code, 400, over_cap.text)

        for role in ("admin", "compliance", "auditor"):
            with self.subTest(denied_role=role):
                self.as_user(role)
                denied = self.client.post("/usdc/faucet", json={"amount": "1000000"})
                self.assertEqual(denied.status_code, 403, denied.text)

    def test_public_config_exposes_lab_mode(self):
        fake_web3 = MagicMock()
        fake_web3.eth.chain_id = 31337
        with (
            patch("app.main.get_web3", return_value=fake_web3),
            patch("app.main.load_deployments", return_value={}),
            patch("app.main.is_up", return_value=False),
            patch("app.main.smtp_configured", return_value=False),
        ):
            self._set_lab_mode(False)
            off = self.client.get("/config")
            self.assertEqual(off.status_code, 200, off.text)
            self.assertIs(off.json().get("lab_mode"), False)

            self._set_lab_mode(True)
            on = self.client.get("/config")
            self.assertEqual(on.status_code, 200, on.text)
            self.assertIs(on.json().get("lab_mode"), True)

    def test_faucet_hidden_from_openapi_when_started_outside_lab(self):
        self.assertIn("/usdc/faucet", app.openapi()["paths"])

        env = os.environ.copy()
        env.update(_STRONG)
        for key in _LAB_ONLY_KEYS:
            env[key] = ""
        env["LAB_MODE"] = "false"

        code = (
            "from app.main import app; "
            "paths = app.openapi()['paths']; "
            "assert '/usdc/faucet' not in paths, paths.keys(); "
            "assert '/usdc/me' in paths, paths.keys(); "
            "print('ok')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(Path(__file__).resolve().parents[1]),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}")
        self.assertEqual(proc.stdout.strip(), "ok")
