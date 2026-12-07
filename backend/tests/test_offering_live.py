"""Sales v2 end to end on a real chain, in-process API (skips unless OfferingEscrow is deployed).

Throwaway Anvil + Deploy.s.sol, then:
LAB_MODE=true LAB_CUSTODIAL_SIGNING=true DEPLOYMENTS_PATH=<json> CHAIN_RPC_URL=<rpc> pytest tests/test_offering_live.py

Success: dossier -> approved -> tokenize -> offering scheduled on chain -> two investors subscribe up
to the hard cap -> finalize -> OfferingFinalized drives offering "succeeded" and asset "operating"
-> settle mints tokens, releases proceeds minus fee, "settled". Failure: soft cap missed after the
close -> "failed", asset "offering_failed", investor claims a full refund; a cancelled
subscription is refunded at once."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta

from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import LAB_DEFAULTS
from app.models.db import Base, User, get_db

E18 = 10**18
USDC = 10**6
KEYS = {
    "admin": LAB_DEFAULTS["admin_private_key"],
    "issuer": LAB_DEFAULTS["issuer_private_key"],
    "compliance": LAB_DEFAULTS["compliance_private_key"],
    "investorA": LAB_DEFAULTS["investor_a_private_key"],
    "investorB": LAB_DEFAULTS["investor_b_private_key"],
    "outsider": LAB_DEFAULTS["extra_lab_keys"].split(",")[0],
}
ROLES = {"admin": "admin", "issuer": "issuer", "compliance": "compliance", "investorA": "investor",
         "investorB": "investor", "outsider": "investor"}


class LiveOfferingFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from app.services.chain import get_web3, load_deployments

            cls.w3 = get_web3()
            cls.w3.eth.block_number
            deps = load_deployments()
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"chain not reachable: {exc}")
        if not deps.get("OfferingEscrow"):
            raise unittest.SkipTest("OfferingEscrow not deployed")
        from app.core.config import get_settings

        if not get_settings().lab_custodial_signing:
            raise unittest.SkipTest("needs LAB_CUSTODIAL_SIGNING=true (server signs for lab investors)")
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        cls.engine = create_engine(f"sqlite:///{cls.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(cls.engine)
        cls.Session = sessionmaker(bind=cls.engine, autoflush=False)
        db = cls.Session()
        cls.ids = {}
        for i, (name, pk) in enumerate(KEYS.items(), start=1):
            db.add(User(id=i, username=name, display_name=name, role_label=ROLES[name], address=Account.from_key(pk).address))
            cls.ids[name] = i
        db.commit()
        db.close()
        from app.main import app
        from app.services.auth import get_current_user

        cls.app = app
        cls.who = "admin"

        def _db():
            s = cls.Session()
            try:
                yield s
            finally:
                s.close()

        def _user():
            s = cls.Session()
            try:
                return s.get(User, cls.ids[cls.who])
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = _user
        cls.client = TestClient(app)
        cls.call("compliance", "POST", f"/kyc/whitelist/{cls.ids['issuer']}?foreign=false")
        cls.call("compliance", "POST", f"/kyc/whitelist/{cls.ids['investorA']}?foreign=false&tier=1")
        cls.call("compliance", "POST", f"/kyc/whitelist/{cls.ids['investorB']}?foreign=false&tier=2")
        for name in ("investorA", "investorB"):
            cls.call(name, "POST", "/usdc/faucet", {"amount": str(100_000 * USDC)})

    @classmethod
    def tearDownClass(cls):
        cls.app.dependency_overrides.clear()
        cls.engine.dispose()
        os.unlink(cls.tmp.name)

    @classmethod
    def call(cls, who, method, path, body=None, expect=200):
        cls.who = who
        r = cls.client.request(method, path, json=body)
        if expect is not None:
            assert r.status_code == expect, f"{method} {path} as {who}: {r.status_code} {r.text}"
        return r.json() if r.content else None

    def chain_now(self) -> int:
        return int(self.w3.eth.get_block("latest")["timestamp"])

    def travel(self, seconds: int):
        self.w3.provider.make_request("evm_increaseTime", [seconds])
        self.w3.provider.make_request("evm_mine", [])

    def approved_asset(self, symbol: str, max_supply: int) -> dict:
        d = self.call("issuer", "POST", "/workflow/dossiers", {
            "title": f"Căn hộ {symbol}", "subtype": "apartment", "address": "12 Lam Sơn, Q1", "area_m2": 84,
            "certificate_no": "CS 1", "certificate_sha256": "ab" * 32, "max_supply_tokens": max_supply}, expect=201)
        issuer_addr = Account.from_key(KEYS["issuer"]).address
        self.call("issuer", "PUT", f"/workflow/dossiers/{d['id']}/spv",
                  {"name": f"{symbol} SPV", "enterprise_code": "0312", "wallet_address": issuer_addr})
        self.call("issuer", "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": "submitted"})
        self.call("compliance", "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": "legal_review"})
        from app.services.workflow import LEGAL_CHECKLIST

        self.call("compliance", "PUT", f"/workflow/dossiers/{d['id']}/legal-review", {
            "legal_checklist": {k: {"passed": True} for k in LEGAL_CHECKLIST}, "valuation_raw": str(200_000 * USDC),
            "valuation_valid_until": (datetime.utcnow() + timedelta(days=60)).isoformat(), "spv_status": "registered"})
        self.call("compliance", "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": "listing_review"})
        self.call("admin", "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": "approved"})
        t = self.call("issuer", "POST", f"/workflow/dossiers/{d['id']}/tokenize", {"symbol": symbol})
        self.assertTrue(t["token_address"])
        self.assertTrue(t["real_estate_id"])
        # The appraised value goes on chain with the token, so Chain-DB sync sees no valuation drift.
        from app.services.chain import asset_token

        self.assertEqual(int(asset_token(t["token_address"]).functions.valuation().call()), 200_000 * USDC)
        return t

    def offering(self, dossier_id: int, **kw) -> dict:
        now = datetime.utcfromtimestamp(self.chain_now())
        body = {"soft_cap_tokens": 100, "hard_cap_tokens": 300, "min_purchase_tokens": 1, "tier1_max_tokens": 200,
                "tier2_max_tokens": 300, "opens_at": (now + timedelta(seconds=10)).isoformat(),
                "closes_at": (now + timedelta(days=5)).isoformat(), "fee_bps": 150, "retained_tokens": 100,
                "retained_lockup_days": 30}
        body.update(kw)
        o = self.call("issuer", "POST", f"/workflow/dossiers/{dossier_id}/offerings", body, expect=201)
        o = self.call("issuer", "POST", f"/workflow/offerings/{o['id']}/transitions", {"to": "scheduled"})
        self.assertIsNotNone(o["chain_offering_id"])
        # Scheduling on chain also moves the dossier to "offering".
        self.assertEqual(self.call("issuer", "GET", f"/workflow/dossiers/{dossier_id}")["state"], "offering")
        self.travel(12)
        return o

    def balance(self, token, who) -> int:
        from app.services.chain import asset_token

        return int(asset_token(token).functions.balanceOf(Account.from_key(KEYS[who]).address).call())

    def usdc(self, who) -> int:
        from app.services.chain import contract

        return int(contract("MockUSDC").functions.balanceOf(Account.from_key(KEYS[who]).address).call())

    def test_success_path(self):
        t = self.approved_asset("SV" + str(int(time.time()) % 10000), 400)
        o = self.offering(t["dossier_id"])
        oid = o["id"]
        listed = self.call("investorA", "GET", "/offerings")
        self.assertIn(oid, [x["id"] for x in listed])
        view = self.call("investorA", "GET", f"/offerings/{oid}")
        self.assertEqual(view["state"], "open")
        self.assertEqual(view["eligibility"]["limit_tokens"], 200)
        r = self.call("investorA", "POST", f"/offerings/{oid}/subscribe", {"amount": "250"}, expect=400)
        self.assertIn("hạn mức", str(r["detail"]).lower())
        r = self.call("outsider", "POST", f"/offerings/{oid}/subscribe", {"amount": "10"}, expect=400)
        self.assertIn("KYC", str(r["detail"]))
        self.call("investorA", "POST", f"/offerings/{oid}/subscribe", {"amount": "120"})
        mine = self.call("investorA", "GET", f"/offerings/{oid}")["position"]
        self.assertEqual((mine["amount_tokens"], mine["state"]), (120, "Escrowed"))
        spv_before, fee_before = self.usdc("issuer"), self.usdc("admin")
        self.call("investorB", "POST", f"/offerings/{oid}/subscribe", {"amount": "180"})
        self.call("issuer", "POST", f"/offerings/{oid}/finalize")
        d = self.call("issuer", "GET", f"/workflow/dossiers/{t['dossier_id']}")
        self.assertEqual(d["state"], "operating")
        self.assertEqual(self.call("issuer", "GET", f"/offerings/{oid}")["state"], "succeeded")
        self.call("issuer", "POST", f"/offerings/{oid}/settle", {"max_count": 50})
        self.assertEqual(self.call("issuer", "GET", f"/offerings/{oid}")["state"], "settled")
        self.assertEqual(self.balance(t["token_address"], "investorA"), 120 * E18)
        self.assertEqual(self.balance(t["token_address"], "investorB"), 180 * E18)
        self.assertEqual(self.balance(t["token_address"], "issuer"), 100 * E18)
        gross = 300 * 50 * USDC
        self.assertEqual(self.usdc("issuer") - spv_before, gross - gross * 150 // 10_000)
        self.assertEqual(self.usdc("admin") - fee_before, gross * 150 // 10_000)
        timeline = [x["to_state"] for x in self.call("issuer", "GET", f"/workflow/offerings/{oid}")["timeline"]]
        self.assertEqual(timeline, ["scheduled", "open", "succeeded", "settled"])
        self.assertEqual(self.call("compliance", "GET", "/workflow/audit/verify")["ok"], True)

    def test_failure_path_and_cancel(self):
        t = self.approved_asset("FL" + str(int(time.time()) % 10000), 400)
        o = self.offering(t["dossier_id"], soft_cap_tokens=250)
        oid = o["id"]
        self.call("investorA", "POST", f"/offerings/{oid}/subscribe", {"amount": "50"})
        before_b = self.usdc("investorB")
        self.call("investorB", "POST", f"/offerings/{oid}/subscribe", {"amount": "20"})
        self.call("investorB", "POST", f"/offerings/{oid}/cancel-subscription")
        self.assertEqual(self.usdc("investorB"), before_b)
        self.call("issuer", "POST", f"/offerings/{oid}/finalize", expect=400)  # not ended yet
        self.travel(6 * 86400)
        self.call("issuer", "POST", f"/offerings/{oid}/finalize")
        self.assertEqual(self.call("investorA", "GET", f"/offerings/{oid}")["state"], "failed")
        self.assertEqual(self.call("issuer", "GET", f"/workflow/dossiers/{t['dossier_id']}")["state"], "offering_failed")
        before_a = self.usdc("investorA")
        self.call("investorA", "POST", f"/offerings/{oid}/claim-refund")
        self.assertEqual(self.usdc("investorA") - before_a, 50 * 50 * USDC)
        self.assertEqual(self.balance(t["token_address"], "investorA"), 0)


if __name__ == "__main__":
    unittest.main()
