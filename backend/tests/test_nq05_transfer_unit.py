"""P1-05: NQ05 foreign_only flag in /rules API, ABI, and revert selector mapping."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.main import app
from app.models.db import Base, RealEstate, User, get_db
from app.services.auth import get_current_user
from app.services.chain import REVERT_SELECTORS, friendly_revert, load_abi


def _token_stub(initial_foreign_only: bool = False, *, legacy: bool = False):
    state = {
        "foreign_cap_bps": 3000,
        "max_holders": 50,
        "lockup_seconds": 0,
        "foreign_only": initial_foreign_only,
        "calls": [],
    }

    class Fns:
        def foreignCapBps(self):
            return SimpleNamespace(call=lambda: state["foreign_cap_bps"])

        def maxHolders(self):
            return SimpleNamespace(call=lambda: state["max_holders"])

        def lockupPeriod(self):
            return SimpleNamespace(call=lambda: state["lockup_seconds"])

        def holderCount(self):
            return SimpleNamespace(call=lambda: 1)

        def totalSupply(self):
            return SimpleNamespace(call=lambda: 1000 * 10**18)

        def foreignHeld(self):
            return SimpleNamespace(call=lambda: 0)

        def foreignCap(self):
            return SimpleNamespace(call=lambda: (1000 * 10**18 * state["foreign_cap_bps"]) // 10_000)

        def foreignShareBps(self):
            return SimpleNamespace(call=lambda: 0)

        def lockedBalanceOf(self, _addr):
            return SimpleNamespace(call=lambda: 0)

        def lockedUntil(self, _addr):
            return SimpleNamespace(call=lambda: 0)

        def transferableBalanceOf(self, _addr):
            return SimpleNamespace(call=lambda: 0)

        def setComplianceRules(self, cap_bps, max_holders, lockup_seconds):
            return SimpleNamespace(
                action="setComplianceRules",
                args=(cap_bps, max_holders, lockup_seconds),
            )

    if not legacy:
        def foreignOnly(_self):
            return SimpleNamespace(call=lambda: state["foreign_only"])

        def setForeignOnly(_self, enabled):
            return SimpleNamespace(action="setForeignOnly", args=(enabled,))

        Fns.foreignOnly = foreignOnly
        Fns.setForeignOnly = setForeignOnly

    def send_tx(*, role, user_id, action, contract_name, fn, db, note=None):
        state["calls"].append((role, user_id, action, contract_name, fn.args))
        if action == "setComplianceRules":
            state["foreign_cap_bps"], state["max_holders"], state["lockup_seconds"] = fn.args
        elif action == "setForeignOnly":
            state["foreign_only"] = bool(fn.args[0])
        return "0x" + f"{len(state['calls']):064x}"

    return SimpleNamespace(functions=Fns()), send_tx, state


class Nq05RulesApiTests(unittest.TestCase):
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
        self.addCleanup(lambda: app.dependency_overrides.clear() or app.dependency_overrides.update(prev_overrides))

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)

        self.users = {}
        for i, (name, role) in enumerate(
            [("compliance", "compliance"), ("admin", "admin"), ("issuer", "issuer"), ("investor", "investor")]
        ):
            u = User(username=name, display_name=name, role_label=role, address="0x" + f"{i + 1:040x}")
            self.db.add(u)
            self.db.commit()
            self.users[name] = u.id

        asset = RealEstate(
            title="NQ05 Residence",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="NQ5",
            token_address="0x" + "77" * 20,
            issuer_id=self.users["issuer"],
            status="tokenized",
        )
        self.db.add(asset)
        self.db.commit()
        self.asset_id = asset.id

    def as_user(self, name: str):
        uid = self.users[name]

        def _me():
            s = self.Session()
            try:
                yield s.get(User, uid)
            finally:
                s.close()

        app.dependency_overrides[get_current_user] = _me

    def test_get_rules_and_list_rules_expose_foreign_only(self):
        token, _send, state = _token_stub(initial_foreign_only=False)
        with patch("app.api.rules.asset_token", return_value=token):
            self.as_user("investor")
            res = self.client.get(f"/rules/{self.asset_id}")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertFalse(res.json()["foreign_only"])

            state["foreign_only"] = True
            self.as_user("compliance")
            listed = self.client.get("/rules")
            self.assertEqual(listed.status_code, 200, listed.text)
            self.assertEqual(len(listed.json()), 1)
            self.assertTrue(listed.json()[0]["foreign_only"])

    def test_legacy_token_without_foreign_only_defaults_false(self):
        token, _send, _state = _token_stub(legacy=True)
        with patch("app.api.rules.asset_token", return_value=token):
            self.as_user("investor")
            res = self.client.get(f"/rules/{self.asset_id}")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertFalse(res.json()["foreign_only"])

    def test_put_foreign_only_requires_compliance(self):
        for role in ("admin", "issuer", "investor"):
            with self.subTest(role=role):
                self.as_user(role)
                res = self.client.put(f"/rules/{self.asset_id}/foreign-only", json={"foreign_only": True})
                self.assertEqual(res.status_code, 403, res.text)

    def test_put_foreign_only_toggles_flag(self):
        token, send_tx, state = _token_stub(initial_foreign_only=False)
        with (
            patch("app.api.rules.asset_token", return_value=token),
            patch("app.api.rules.send_role_tx", side_effect=send_tx),
        ):
            self.as_user("compliance")
            r_on = self.client.put(f"/rules/{self.asset_id}/foreign-only", json={"foreign_only": True})
            self.assertEqual(r_on.status_code, 200, r_on.text)
            self.assertTrue(r_on.json()["foreign_only"])
            self.assertEqual(r_on.json()["tx_hash"], "0x" + f"{1:064x}")

            r_off = self.client.put(f"/rules/{self.asset_id}/foreign-only", json={"foreign_only": False})
            self.assertEqual(r_off.status_code, 200, r_off.text)
            self.assertFalse(r_off.json()["foreign_only"])
            self.assertEqual(r_off.json()["tx_hash"], "0x" + f"{2:064x}")

        self.assertEqual(
            state["calls"],
            [
                ("compliance", self.users["compliance"], "setForeignOnly", "AssetToken", (True,)),
                ("compliance", self.users["compliance"], "setForeignOnly", "AssetToken", (False,)),
            ],
        )

    def test_put_rules_optional_foreign_only(self):
        token, send_tx, state = _token_stub(initial_foreign_only=False)
        with (
            patch("app.api.rules.asset_token", return_value=token),
            patch("app.api.rules.send_role_tx", side_effect=send_tx),
        ):
            self.as_user("compliance")
            # Backwards-compatible payload: only setComplianceRules is sent.
            r1 = self.client.put(
                f"/rules/{self.asset_id}",
                json={"foreign_cap_bps": 10_000, "max_holders": 50, "lockup_seconds": 0},
            )
            self.assertEqual(r1.status_code, 200, r1.text)
            self.assertFalse(r1.json()["foreign_only"])
            self.assertNotIn("foreign_only_tx_hash", r1.json())

            # Optional foreign_only sends both txs and returns foreign_only_tx_hash.
            r2 = self.client.put(
                f"/rules/{self.asset_id}",
                json={"foreign_cap_bps": 10_000, "max_holders": 50, "lockup_seconds": 0, "foreign_only": True},
            )
            self.assertEqual(r2.status_code, 200, r2.text)
            self.assertTrue(r2.json()["foreign_only"])
            self.assertEqual(r2.json()["foreign_only_tx_hash"], "0x" + f"{3:064x}")

        self.assertEqual(
            [c[2] for c in state["calls"]],
            ["setComplianceRules", "setComplianceRules", "setForeignOnly"],
        )

    def test_unknown_asset_returns_404(self):
        self.as_user("compliance")
        res = self.client.put("/rules/999999/foreign-only", json={"foreign_only": True})
        self.assertEqual(res.status_code, 404, res.text)

    def test_abi_and_revert_selector_registered(self):
        load_abi.cache_clear()
        abi = load_abi("AssetToken")
        names = {(item.get("type"), item.get("name")) for item in abi}
        self.assertIn(("function", "foreignOnly"), names)
        self.assertIn(("function", "setForeignOnly"), names)
        self.assertIn(("event", "ForeignOnlyUpdated"), names)
        self.assertIn(("error", "NotForeignResident"), names)

        sel = "0x" + Web3.keccak(text="NotForeignResident(address)")[:4].hex().removeprefix("0x")
        self.assertIn(sel, REVERT_SELECTORS)
        msg = friendly_revert(f"execution reverted: custom error {sel}000000000000000000000000")
        self.assertIsNotNone(msg)
        self.assertIn("nước ngoài", msg)
        self.assertIn(sel, msg)


if __name__ == "__main__":
    unittest.main()
