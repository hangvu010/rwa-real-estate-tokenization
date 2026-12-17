"""P1-05: NQ05 foreign_only & trusted_escrow in /rules API, ABI, and revert selector mapping."""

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
from web3.exceptions import BadFunctionCallOutput, ContractLogicError

from app.main import app
from app.models.db import Base, RealEstate, User, get_db
from app.services.auth import get_current_user
from app.services.chain import REVERT_SELECTORS, friendly_revert, load_abi


def _token_stub(initial_foreign_only: bool = False, *, legacy_exc: Exception | None = None):
    state = {
        "foreign_cap_bps": 3000,
        "max_holders": 50,
        "lockup_seconds": 0,
        "foreign_only": initial_foreign_only,
        "trusted_escrow": {},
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

    if legacy_exc is None:
        def foreignOnly(_self):
            return SimpleNamespace(call=lambda: state["foreign_only"])

        def setForeignOnly(_self, enabled):
            return SimpleNamespace(action="setForeignOnly", args=(enabled,))

        def trustedEscrow(_self, addr):
            return SimpleNamespace(call=lambda: bool(state["trusted_escrow"].get(addr.lower(), False)))

        def setTrustedEscrow(_self, addr, allowed):
            return SimpleNamespace(action="setTrustedEscrow", args=(addr, allowed))

        Fns.foreignOnly = foreignOnly
        Fns.setForeignOnly = setForeignOnly
        Fns.trustedEscrow = trustedEscrow
        Fns.setTrustedEscrow = setTrustedEscrow
    elif not isinstance(legacy_exc, AttributeError):
        def raising_foreign_only(_self):
            def _call():
                raise legacy_exc

            return SimpleNamespace(call=_call)

        def raising_trusted_escrow(_self, _addr):
            def _call():
                raise legacy_exc

            return SimpleNamespace(call=_call)

        Fns.foreignOnly = raising_foreign_only
        Fns.trustedEscrow = raising_trusted_escrow

    def send_tx(*, role, user_id, action, contract_name, fn, db, note=None):
        state["calls"].append((role, user_id, action, contract_name, fn.args))
        if action == "setComplianceRules":
            state["foreign_cap_bps"], state["max_holders"], state["lockup_seconds"] = fn.args
        elif action == "setForeignOnly":
            state["foreign_only"] = bool(fn.args[0])
        elif action == "setTrustedEscrow":
            addr, allowed = fn.args
            state["trusted_escrow"][addr.lower()] = bool(allowed)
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
        self.client = TestClient(app, raise_server_exceptions=True)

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

    def test_legacy_token_fallbacks_to_false_only_on_missing_method(self):
        self.as_user("investor")
        for exc in (
            AttributeError("no foreignOnly"),
            BadFunctionCallOutput("empty"),
            ContractLogicError("reverted"),
        ):
            with self.subTest(exc=type(exc).__name__):
                token, _send, _state = _token_stub(legacy_exc=exc)
                with patch("app.api.rules.asset_token", return_value=token):
                    res = self.client.get(f"/rules/{self.asset_id}")
                    self.assertEqual(res.status_code, 200, res.text)
                    self.assertFalse(res.json()["foreign_only"])

    def test_rpc_failures_are_not_swallowed_as_false(self):
        from app.api.rules import rule_state

        self.as_user("investor")
        for exc in (ConnectionError("rpc down"), TimeoutError("rpc timeout")):
            with self.subTest(exc=type(exc).__name__):
                token, _send, _state = _token_stub(legacy_exc=exc)
                with self.assertRaises(type(exc)):
                    rule_state(token)
                with patch("app.api.rules.asset_token", return_value=token):
                    res = self.client.get(f"/rules/{self.asset_id}")
                    self.assertEqual(res.status_code, 500, res.text)
                    self.assertIn(str(exc), res.json()["detail"])

    def test_get_rules_exposes_trusted_escrow_status(self):
        market_addr = "0x" + "cd" * 20
        market_cs = Web3.to_checksum_address(market_addr)
        token, _send, state = _token_stub(initial_foreign_only=True)
        state["trusted_escrow"][market_addr.lower()] = True
        self.as_user("investor")
        with (
            patch("app.api.rules.asset_token", return_value=token),
            patch("app.api.rules.load_deployments", return_value={"Marketplace": market_addr}),
        ):
            r_default = self.client.get(f"/rules/{self.asset_id}")
            self.assertEqual(r_default.status_code, 200, r_default.text)
            self.assertEqual(r_default.json()["trusted_escrow"], {"address": market_cs, "allowed": True})

            other_addr = "0x" + "ef" * 20
            r_query = self.client.get(f"/rules/{self.asset_id}?escrow={other_addr}")
            self.assertEqual(r_query.status_code, 200, r_query.text)
            self.assertEqual(
                r_query.json()["trusted_escrow"],
                {"address": Web3.to_checksum_address(other_addr), "allowed": False},
            )

            for bad_q in ("not-an-address", ""):
                r_bad = self.client.get(f"/rules/{self.asset_id}?escrow={bad_q}")
                self.assertEqual(r_bad.status_code, 400, r_bad.text)

    def test_put_endpoints_return_400_for_legacy_tokens(self):
        self.as_user("compliance")
        escrow_addr = "0x" + "ab" * 20
        for exc in (
            AttributeError("no method"),
            BadFunctionCallOutput("empty"),
            ContractLogicError("reverted"),
        ):
            with self.subTest(exc=type(exc).__name__):
                token, _send, _state = _token_stub(legacy_exc=exc)
                with patch("app.api.rules.asset_token", return_value=token):
                    r_fo = self.client.put(f"/rules/{self.asset_id}/foreign-only", json={"foreign_only": True})
                    self.assertEqual(r_fo.status_code, 400, r_fo.text)
                    self.assertIn("Dành cho NĐT nước ngoài", r_fo.json()["detail"])

                    r_esc = self.client.put(
                        f"/rules/{self.asset_id}/trusted-escrow",
                        json={"escrow": escrow_addr, "allowed": True},
                    )
                    self.assertEqual(r_esc.status_code, 400, r_esc.text)
                    self.assertIn("ví ký quỹ tin cậy", r_esc.json()["detail"])

    def test_put_foreign_only_requires_compliance(self):
        for role in ("admin", "issuer", "investor"):
            with self.subTest(role=role):
                self.as_user(role)
                res = self.client.put(f"/rules/{self.asset_id}/foreign-only", json={"foreign_only": True})
                self.assertEqual(res.status_code, 403, res.text)

    def test_put_foreign_only_toggles_flag_and_skips_redundant_tx(self):
        market_addr = "0x" + "cd" * 20
        market_cs = Web3.to_checksum_address(market_addr)
        token, send_tx, state = _token_stub(initial_foreign_only=False)
        with (
            patch("app.api.rules.asset_token", return_value=token),
            patch("app.api.rules.send_role_tx", side_effect=send_tx),
            patch("app.api.rules.load_deployments", return_value={"Marketplace": market_addr}),
        ):
            self.as_user("compliance")
            # Already false -> no tx sent.
            r_noop = self.client.put(f"/rules/{self.asset_id}/foreign-only", json={"foreign_only": False})
            self.assertEqual(r_noop.status_code, 200, r_noop.text)
            self.assertFalse(r_noop.json()["foreign_only"])
            self.assertIsNone(r_noop.json()["tx_hash"])
            self.assertEqual(r_noop.json()["trusted_escrow"], {"address": market_cs, "allowed": False})

            # Enabling NQ05 while foreign_cap_bps < 10000 is refused with HTTP 400 (0 txs sent).
            r_low_cap = self.client.put(f"/rules/{self.asset_id}/foreign-only", json={"foreign_only": True})
            self.assertEqual(r_low_cap.status_code, 400, r_low_cap.text)
            self.assertIn("100%", r_low_cap.json()["detail"])
            self.assertEqual(state["calls"], [])

            # Once foreign_cap_bps == 10000, toggling NQ05 on and off succeeds.
            state["foreign_cap_bps"] = 10_000
            r_on = self.client.put(f"/rules/{self.asset_id}/foreign-only", json={"foreign_only": True})
            self.assertEqual(r_on.status_code, 200, r_on.text)
            self.assertTrue(r_on.json()["foreign_only"])
            self.assertEqual(r_on.json()["tx_hash"], "0x" + f"{1:064x}")
            self.assertEqual(r_on.json()["trusted_escrow"], {"address": market_cs, "allowed": False})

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

    def test_put_rules_is_single_atomic_tx(self):
        market_addr = "0x" + "cd" * 20
        market_cs = Web3.to_checksum_address(market_addr)
        token, send_tx, state = _token_stub(initial_foreign_only=False)
        with (
            patch("app.api.rules.asset_token", return_value=token),
            patch("app.api.rules.send_role_tx", side_effect=send_tx),
            patch("app.api.rules.load_deployments", return_value={"Marketplace": market_addr}),
        ):
            self.as_user("compliance")
            res = self.client.put(
                f"/rules/{self.asset_id}",
                json={"foreign_cap_bps": 10_000, "max_holders": 50, "lockup_seconds": 0},
            )
            self.assertEqual(res.status_code, 200, res.text)
            self.assertFalse(res.json()["foreign_only"])
            self.assertEqual(res.json()["trusted_escrow"], {"address": market_cs, "allowed": False})
            self.assertNotIn("foreign_only_tx_hash", res.json())

        self.assertEqual([c[2] for c in state["calls"]], ["setComplianceRules"])

    def test_put_trusted_escrow(self):
        escrow_addr = "0x" + "ab" * 20
        escrow_cs = Web3.to_checksum_address(escrow_addr)
        token, send_tx, state = _token_stub(initial_foreign_only=False)

        for role in ("admin", "issuer", "investor"):
            with self.subTest(role=role):
                self.as_user(role)
                r_denied = self.client.put(
                    f"/rules/{self.asset_id}/trusted-escrow",
                    json={"escrow": escrow_addr, "allowed": True},
                )
                self.assertEqual(r_denied.status_code, 403, r_denied.text)

        self.as_user("compliance")
        for bad in ("", "   ", "not-an-address", "0x" + "00" * 20):
            with self.subTest(bad=bad):
                r_bad = self.client.put(
                    f"/rules/{self.asset_id}/trusted-escrow",
                    json={"escrow": bad, "allowed": True},
                )
                self.assertEqual(r_bad.status_code, 400, r_bad.text)

        with (
            patch("app.api.rules.asset_token", return_value=token),
            patch("app.api.rules.send_role_tx", side_effect=send_tx),
        ):
            r_allow = self.client.put(
                f"/rules/{self.asset_id}/trusted-escrow",
                json={"escrow": escrow_addr, "allowed": True},
            )
            self.assertEqual(r_allow.status_code, 200, r_allow.text)
            self.assertEqual(r_allow.json()["escrow"], escrow_cs)
            self.assertTrue(r_allow.json()["allowed"])
            self.assertEqual(r_allow.json()["tx_hash"], "0x" + f"{1:064x}")
            self.assertEqual(r_allow.json()["foreign_cap_bps"], 3000)
            self.assertFalse(r_allow.json()["foreign_only"])
            self.assertEqual(r_allow.json()["trusted_escrow"], {"address": escrow_cs, "allowed": True})

            r_noop = self.client.put(
                f"/rules/{self.asset_id}/trusted-escrow",
                json={"escrow": escrow_addr, "allowed": True},
            )
            self.assertEqual(r_noop.status_code, 200, r_noop.text)
            self.assertIsNone(r_noop.json()["tx_hash"])
            self.assertEqual(r_noop.json()["trusted_escrow"], {"address": escrow_cs, "allowed": True})

        self.assertEqual(
            state["calls"],
            [("compliance", self.users["compliance"], "setTrustedEscrow", "AssetToken", (escrow_cs, True))],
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
        self.assertIn(("function", "trustedEscrow"), names)
        self.assertIn(("function", "setTrustedEscrow"), names)
        self.assertIn(("event", "ForeignOnlyUpdated"), names)
        self.assertIn(("event", "TrustedEscrowUpdated"), names)
        self.assertIn(("error", "NotForeignResident"), names)

        sel = "0x" + Web3.keccak(text="NotForeignResident(address)")[:4].hex().removeprefix("0x")
        self.assertIn(sel, REVERT_SELECTORS)
        msg = friendly_revert(f"execution reverted: custom error {sel}000000000000000000000000")
        self.assertIsNotNone(msg)
        self.assertIn("nước ngoài", msg)
        self.assertNotIn(sel, msg)
        self.assertNotIn("[0x", msg)


if __name__ == "__main__":
    unittest.main()
