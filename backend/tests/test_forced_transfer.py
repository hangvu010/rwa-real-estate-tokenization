"""Forced transfer (compliance recovery) and the chain-agnostic signing helpers.

Unit part runs without a chain. The live part needs a running demo-up lab
(Anvil or Besu + Kubo + API); it creates its own property and restores the
wallets it touches.
"""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.models.db import get_db
from app.services import chain as chain_mod
from app.services.auth import get_current_user
from test_compliance_rules import TOKEN, _call
from tests.lab_seed import mint_legacy  # noqa: E402

USERS = {
    1: SimpleNamespace(id=1, role_label="admin", address="0x" + "a1" * 20, username="admin", display_name="Admin"),
    3: SimpleNamespace(id=3, role_label="compliance", address="0x" + "c3" * 20, username="compliance", display_name="Compliance"),
    4: SimpleNamespace(id=4, role_label="investor", address="0x" + "44" * 20, username="investorA", display_name="Investor A"),
    5: SimpleNamespace(id=5, role_label="investor", address="0x" + "55" * 20, username="investorB", display_name="Investor B"),
}
BODY = {"asset_id": 1, "from_user_id": 4, "to_user_id": 5, "amount": str(5 * TOKEN), "reason": "Mất khóa ví, có quyết định của tòa"}


class FakeDb:
    def get(self, _model, key):
        return USERS.get(key)


def fake_token(balance: int, frozen: bool = False):
    token = MagicMock()
    token.functions.balanceOf.return_value.call.return_value = balance
    token.functions.isFrozen.return_value.call.return_value = frozen
    return token


class ForcedTransferApi(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)
        app.dependency_overrides[get_db] = lambda: FakeDb()
        self.as_role(3)
        self.asset = SimpleNamespace(id=1, token_address="0x" + "77" * 20, symbol="SUN")
        # These cases cover the legacy registry check; ONCHAINID is covered in test_kyc_revoke_unit.
        p = patch("app.api.forced.onchainid.available", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        app.dependency_overrides.clear()

    def as_role(self, uid: int):
        app.dependency_overrides[get_current_user] = lambda: USERS[uid]

    def post(self, **changes):
        return self.client.post("/compliance/forced-transfer", json={**BODY, **changes})

    def test_only_compliance(self):
        for uid in (1, 4):
            with self.subTest(uid=uid):
                self.as_role(uid)
                res = self.post()
                self.assertEqual(res.status_code, 403, res.text)
                self.assertIn("không có quyền", res.json()["detail"])
                self.assertEqual(self.client.get("/compliance/forced-transfers").status_code, 403)

    def test_validation_is_vietnamese_and_before_chain(self):
        cases = [
            ({"reason": "  "}, "lý do"),
            ({"reason": "x" * 301}, "quá dài"),
            ({"amount": "0"}, "lớn hơn 0"),
            ({"amount": "abc"}, "không hợp lệ"),
            ({"to_user_id": 4}, "phải khác nhau"),
        ]
        with patch("app.api.forced.asset_token") as token:
            for change, word in cases:
                with self.subTest(change=change):
                    res = self.post(**change)
                    self.assertEqual(res.status_code, 400, res.text)
                    self.assertIn(word, res.json()["detail"])
            token.assert_not_called()

    def test_chain_side_checks(self):
        with patch("app.api.forced._asset_or_404", return_value=self.asset), patch(
            "app.api.forced.send_role_tx"
        ) as send:
            with patch("app.api.forced.asset_token", return_value=fake_token(2 * TOKEN)), patch(
                "app.api.forced._on_chain_verified", return_value=True
            ):
                res = self.post()
                self.assertEqual(res.status_code, 400)
                self.assertIn("không đủ", res.json()["detail"])
            with patch("app.api.forced.asset_token", return_value=fake_token(10 * TOKEN)), patch(
                "app.api.forced._on_chain_verified", return_value=False
            ):
                res = self.post()
                self.assertEqual(res.status_code, 400)
                self.assertIn("chưa được xác minh KYC", res.json()["detail"])
            with patch("app.api.forced.asset_token", return_value=fake_token(10 * TOKEN, frozen=True)), patch(
                "app.api.forced._on_chain_verified", return_value=True
            ):
                res = self.post()
                self.assertEqual(res.status_code, 400)
                self.assertIn("tạm khóa", res.json()["detail"])
            with patch("app.api.forced.asset_token", return_value=fake_token(10 * TOKEN)), patch(
                "app.api.forced._on_chain_verified", return_value=True
            ):
                res = self.post(to_user_id=1)
                self.assertEqual(res.status_code, 400)
                self.assertIn("nhà đầu tư", res.json()["detail"])
            send.assert_not_called()

    def test_success_is_audited_with_reason(self):
        token = fake_token(10 * TOKEN)
        with patch("app.api.forced._asset_or_404", return_value=self.asset), patch(
            "app.api.forced.asset_token", return_value=token
        ), patch("app.api.forced._on_chain_verified", return_value=True), patch(
            "app.api.forced.onchainid.available", return_value=False
        ), patch(
            "app.api.forced.send_role_tx", return_value="0x" + "ab" * 32
        ) as send:
            res = self.post(reason="  Mất   khóa ví  ")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["reason"], "Mất khóa ví")
        kwargs = send.call_args.kwargs
        self.assertEqual(kwargs["role"], "compliance")
        self.assertEqual(kwargs["action"], "forced_transfer")
        self.assertEqual(kwargs["user_id"], 3)
        note = json.loads(kwargs["note"])
        self.assertEqual(note["reason"], "Mất khóa ví")
        self.assertEqual(note["amount"], str(5 * TOKEN))
        token.functions.forcedTransfer.assert_called_once()


class ChainHelpers(unittest.TestCase):
    """Fee and chain id handling that lets the same backend sign on Anvil and Besu."""

    def w3(self, base_fee, chain_id=2026):
        w3 = MagicMock()
        w3.eth.get_block.return_value = {} if base_fee is None else {"baseFeePerGas": base_fee}
        w3.eth.gas_price = 7
        w3.eth.chain_id = chain_id
        w3.to_wei = lambda v, unit: v * 10**9
        return w3

    def test_fee_fields_per_chain(self):
        self.assertEqual(chain_mod.fee_fields(self.w3(0)), {"maxFeePerGas": 0, "maxPriorityFeePerGas": 0})
        self.assertEqual(chain_mod.fee_fields(self.w3(None)), {"gasPrice": 7})
        anvil = chain_mod.fee_fields(self.w3(875_000_000))
        self.assertEqual(anvil["maxPriorityFeePerGas"], 10**9)

    def test_chain_id_mismatch_refused(self):
        settings = SimpleNamespace(chain_id=31337, chain_rpc_url="http://x", anvil_rpc_url="http://x")
        with patch.object(chain_mod, "get_settings", return_value=settings):
            with self.assertRaises(chain_mod.ChainError) as ctx:
                chain_mod.expected_chain_id(self.w3(0, chain_id=2026))
            self.assertIn("không khớp cấu hình", str(ctx.exception))
            settings.chain_id = 2026
            self.assertEqual(chain_mod.expected_chain_id(self.w3(0, chain_id=2026)), 2026)


class LiveForcedTransfer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            _, health = _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        if not health.get("ipfs"):
            raise unittest.SkipTest("IPFS is not up")
        cls.t = {}
        for name in ("compliance", "issuer", "investorA", "investorB", "admin"):
            status, body = _call("POST", "/auth/login", {"username": name, "password": "lab"})
            if status != 200:
                raise unittest.SkipTest("lab users not seeded")
            cls.t[name] = body["access_token"]
        _, accounts = _call("GET", "/auth/accounts")
        cls.acc = {a["username"]: a for a in accounts}
        comp = cls.t["compliance"]
        for name in ("issuer", "investorA", "investorB"):
            status, body = _call("POST", f"/kyc/whitelist/{cls.acc[name]['id']}?foreign=false", token=comp)
            assert status == 200, body
        status, asset = _call(
            "POST", "/assets", {"title": "Forced test", "subtype": "land", "location": "Q7", "symbol": "FTX"}, cls.t["issuer"]
        )
        assert status == 200, asset
        cls.asset_id = asset["id"]
        mint_legacy(asset["token_address"], cls.acc["investorA"]["address"], 10 * TOKEN)

    def _balances(self):
        _, rows = _call("GET", f"/kyc/freezes/{self.asset_id}", token=self.t["compliance"])
        return {r["username"]: int(r["balance"]) for r in rows}

    def test_recover_tokens_from_frozen_wallet(self):
        comp = self.t["compliance"]
        a, b = self.acc["investorA"]["id"], self.acc["investorB"]["id"]
        status, body = _call("POST", "/kyc/freeze", {"asset_id": self.asset_id, "user_id": a, "frozen": True, "reason_code": "OTHER", "reason_text": "Live test freeze or unfreeze reason", "basis_doc_sha256": "beac364c8ed8065c8654a45da61400dd92a951bd36bf3c6a7adbaa3688ba89d2"}, comp)
        self.assertEqual(status, 200, body)
        try:
            body = {"asset_id": self.asset_id, "from_user_id": a, "to_user_id": b, "amount": str(4 * TOKEN), "reason": "Mất khóa ví (test)"}
            status, res = _call("POST", "/compliance/forced-transfer", body, self.t["admin"])
            self.assertEqual(status, 403, res)
            status, res = _call("POST", "/compliance/forced-transfer", {**body, "amount": str(11 * TOKEN)}, comp)
            self.assertEqual(status, 400, res)
            self.assertIn("không đủ", res["detail"])
            status, res = _call("POST", "/compliance/forced-transfer", body, comp)
            self.assertEqual(status, 200, res)
            self.assertTrue(res["tx_hash"].startswith("0x"))
            bal = self._balances()
            self.assertEqual(bal["investorA"], 6 * TOKEN)
            self.assertEqual(bal["investorB"], 4 * TOKEN)
            status, log = _call("GET", f"/compliance/forced-transfers?asset_id={self.asset_id}", token=comp)
            self.assertEqual(status, 200, log)
            self.assertEqual(log[0]["reason"], "Mất khóa ví (test)")
            self.assertEqual(log[0]["tx_hash"], res["tx_hash"])
        finally:
            _call("POST", "/kyc/freeze", {"asset_id": self.asset_id, "user_id": a, "frozen": False, "reason_code": "OTHER", "reason_text": "Live test freeze or unfreeze reason", "basis_doc_sha256": "beac364c8ed8065c8654a45da61400dd92a951bd36bf3c6a7adbaa3688ba89d2"}, comp)


if __name__ == "__main__":
    unittest.main()
