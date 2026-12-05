"""Separation of duties at the API: each role is refused outside its job.

Unit part runs without a chain (403 happens before any RPC call). The live part
runs against a demo-up lab and checks the contracts refuse the same things.
"""

from __future__ import annotations

import json
import os
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.services.auth import get_current_user

ADMIN_ONLY = [
    ("GET", "/admin/overview", None),
    ("GET", "/admin/roles", None),
    ("POST", "/admin/roles/grant", {"user_id": 4, "role": "issuer"}),
    ("POST", "/admin/roles/revoke", {"user_id": 2, "role": "issuer"}),
    ("POST", "/admin/assets/1/pause", None),
    ("POST", "/admin/assets/1/unpause", None),
]
COMPLIANCE_ONLY = [
    ("GET", "/kyc/pending", None),
    ("GET", "/kyc/lab-wallets", None),
    ("POST", "/kyc/whitelist/4", None),
    ("POST", "/kyc/unwhitelist/4", None),
    ("POST", "/kyc/1/approve", None),
    ("POST", "/kyc/1/reject", None),
    ("GET", "/kyc/freezes/1", None),
    ("POST", "/kyc/freeze", {"asset_id": 1, "user_id": 4, "frozen": True}),
    ("POST", "/kyc/nationality", {"user_id": 5, "foreign": True}),
    ("GET", "/rules", None),
    ("PUT", "/rules/1", {"foreign_cap_bps": 3000, "max_holders": 50, "lockup_seconds": 0}),
]
TRADERS_ONLY = [
    ("POST", "/usdc/faucet", {"amount": "1000000"}),
    ("POST", "/assets/1/transfer", {"to": "0x" + "11" * 20, "amount": "1"}),
    ("POST", "/sales/1/buy", {"amount": "1"}),
    ("POST", "/market/listings", {"asset_id": 1, "amount": "1", "price_per_token": "1"}),
]
ISSUER_ONLY = [
    ("POST", "/assets", {"title": "x", "subtype": "apartment", "location": "x", "symbol": "X"}),
    ("POST", "/assets/1/mint", {"to": "0x" + "11" * 20, "amount": "1"}),
    ("POST", "/sales", {"asset_id": 1, "amount": "1", "price_per_token": "1"}),
]


class ApiRoleRefusals(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def as_role(self, role: str):
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=99, role_label=role, address="0x" + "22" * 20, username=role, display_name=role
        )

    def assert_refused(self, role: str, routes):
        self.as_role(role)
        for method, path, body in routes:
            with self.subTest(role=role, route=f"{method} {path}"):
                res = self.client.request(method, path, json=body)
                self.assertEqual(res.status_code, 403, res.text)

    def test_admin_refused_compliance_work(self):
        self.assert_refused("admin", COMPLIANCE_ONLY)

    def test_admin_refused_trading_and_issuing(self):
        self.assert_refused("admin", TRADERS_ONLY + ISSUER_ONLY)

    def test_compliance_refused_role_management(self):
        self.assert_refused("compliance", ADMIN_ONLY)

    def test_compliance_refused_trading_and_issuing(self):
        self.assert_refused("compliance", TRADERS_ONLY + ISSUER_ONLY)

    def test_issuer_refused_admin_and_compliance(self):
        self.assert_refused("issuer", ADMIN_ONLY + COMPLIANCE_ONLY)

    def test_investor_refused_admin_compliance_and_issuer(self):
        self.assert_refused("investor", ADMIN_ONLY + COMPLIANCE_ONLY + ISSUER_ONLY)


API = os.environ.get("LAB_API_URL", "http://127.0.0.1:8000")


def _call(method: str, path: str, body=None, token: str | None = None):
    headers = {"content-type": "application/json"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"{API}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


class LiveRoleSeparation(unittest.TestCase):
    """Against a running lab: the chain itself refuses role mixing."""

    @classmethod
    def setUpClass(cls):
        try:
            _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        cls.tokens = {}
        for name in ("admin", "compliance", "issuer", "investorA"):
            status, body = _call("POST", "/auth/login", {"username": name, "password": "lab"})
            if status != 200:
                raise unittest.SkipTest("lab users not seeded")
            cls.tokens[name] = body["access_token"]
        status, accounts = _call("GET", "/auth/accounts")
        cls.ids = {a["username"]: a["id"] for a in accounts}
        from tests.test_compliance_rules import admin_handed_over

        if admin_handed_over(cls.tokens["admin"]):
            raise unittest.SkipTest("admin rights handed over to multisig+timelock (see test_governance_live)")

    def test_roles_matrix_is_separated(self):
        status, rows = _call("GET", "/admin/roles", token=self.tokens["admin"])
        self.assertEqual(status, 200, rows)
        by_name = {r["username"]: r["roles"] for r in rows}
        self.assertEqual(by_name["admin"], {"admin": True, "compliance": False, "issuer": False})
        self.assertTrue(by_name["compliance"]["compliance"])
        self.assertFalse(by_name["compliance"]["admin"])
        self.assertTrue(by_name["issuer"]["issuer"])

    def test_admin_wallet_cannot_get_compliance(self):
        status, body = _call(
            "POST", "/admin/roles/grant", {"user_id": self.ids["admin"], "role": "compliance"}, self.tokens["admin"]
        )
        self.assertEqual(status, 400, body)

    def test_admin_grants_and_revokes_issuer(self):
        # admin can grant + revoke issuer on an investor wallet; investor never becomes admin
        status, body = _call(
            "POST", "/admin/roles/grant", {"user_id": self.ids["investorA"], "role": "issuer"}, self.tokens["admin"]
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(body["roles"]["issuer"])
        status, body = _call(
            "POST", "/admin/roles/revoke", {"user_id": self.ids["investorA"], "role": "issuer"}, self.tokens["admin"]
        )
        self.assertEqual(status, 200, body)
        self.assertFalse(body["roles"]["issuer"])
        self.assertFalse(body["roles"]["admin"])


if __name__ == "__main__":
    unittest.main()
