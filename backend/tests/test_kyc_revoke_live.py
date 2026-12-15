"""Freeze with opt-in KYC revocation against a real chain (skips unless ONCHAINID is reachable).

Throwaway Anvil + Deploy.s.sol, then:
LAB_MODE=true DEPLOYMENTS_PATH=<json> CHAIN_RPC_URL=<rpc> pytest tests/test_kyc_revoke_live.py

After POST /kyc/freeze with revoke_kyc=true the investor is unverified on both ClaimIdentityRegistry
and the legacy IdentityRegistry, and a transfer from that wallet reverts. Forced transfer to a
wallet whose claims were revoked is refused."""

from __future__ import annotations

import os
import tempfile
import time
import unittest

from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.core.config import LAB_DEFAULTS
from app.models.db import Base, EnforcementAction, InvestorProfile, User, get_db
from app.services import onchainid
from tests.lab_seed import mint_legacy

E18 = 10**18
SHA = "ab" * 32
KEYS = {
    "issuer": LAB_DEFAULTS["issuer_private_key"],
    "compliance": LAB_DEFAULTS["compliance_private_key"],
    "investorA": LAB_DEFAULTS["investor_a_private_key"],
    "investorB": LAB_DEFAULTS["investor_b_private_key"],
}
ROLES = {"issuer": "issuer", "compliance": "compliance", "investorA": "investor", "investorB": "investor"}


class LiveKycRevokeOnFreeze(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from app.services.chain import get_web3, load_deployments

            cls.w3 = get_web3()
            cls.w3.eth.block_number
            deps = load_deployments()
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"chain not reachable: {exc}")
        if not onchainid.available() or not deps.get("AssetFactory"):
            raise unittest.SkipTest("ONCHAINID / AssetFactory not deployed")
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        cls.engine = create_engine(f"sqlite:///{cls.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(cls.engine)
        cls.Session = sessionmaker(bind=cls.engine, autoflush=False)
        db = cls.Session()
        cls.ids = {}
        for i, (name, pk) in enumerate(KEYS.items(), start=1):
            db.add(User(id=i, username=name, display_name=name, role_label=ROLES[name],
                        address=Account.from_key(pk).address))
            cls.ids[name] = i
        db.commit()
        db.close()
        from app.main import app
        from app.services.auth import get_current_user

        cls.app = app
        cls.who = "compliance"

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
        for name in ("issuer", "investorA", "investorB"):
            cls.call("compliance", "POST", f"/kyc/whitelist/{cls.ids[name]}?foreign=false&tier=1")
        asset = cls.call("issuer", "POST", "/assets", {
            "title": "KYC revoke live", "subtype": "land", "location": "Q7", "symbol": "KRV"})
        cls.asset_id = asset["id"]
        cls.token_addr = asset["token_address"]
        mint_legacy(cls.token_addr, cls.addr("investorA"), 10 * E18)

    @classmethod
    def tearDownClass(cls):  # noqa: F811 - restore the shared lab wallets for later live tests
        for name in ("investorA", "investorB"):
            cls.call("compliance", "POST", f"/kyc/whitelist/{cls.ids[name]}?foreign=false&tier=1", expect=None)
        cls._cleanup()

    @classmethod
    def _cleanup(cls):
        cls.app.dependency_overrides.clear()
        cls.engine.dispose()
        os.unlink(cls.tmp.name)

    @classmethod
    def addr(cls, who) -> str:
        return Account.from_key(KEYS[who]).address

    @classmethod
    def call(cls, who, method, path, body=None, expect=200):
        cls.who = who
        r = cls.client.request(method, path, json=body)
        if expect is not None:
            assert r.status_code == expect, f"{method} {path} as {who}: {r.status_code} {r.text}"
        return r.json() if r.content else None

    def legacy_verified(self, who) -> bool:
        from app.services.chain import contract

        return bool(contract("IdentityRegistry").functions.isVerified(self.addr(who)).call())

    def transfer_from_a_to_b(self):
        from app.services.chain import asset_token

        acct = Account.from_key(KEYS["investorA"])
        token = asset_token(self.token_addr)
        tx = token.functions.transfer(self.addr("investorB"), E18).build_transaction({
            "from": acct.address, "nonce": self.w3.eth.get_transaction_count(acct.address, "pending"),
            "chainId": self.w3.eth.chain_id, "gas": 400_000, "gasPrice": self.w3.eth.gas_price})
        signed = acct.sign_transaction(tx)
        h = self.w3.eth.send_raw_transaction(getattr(signed, "raw_transaction", None) or signed.rawTransaction)
        return self.w3.eth.wait_for_transaction_receipt(h, timeout=120).status

    def test_freeze_with_revoke_blocks_transfers(self):
        self.assertTrue(onchainid.status(self.addr("investorA"))["verified"])
        self.assertEqual(self.transfer_from_a_to_b(), 1)

        res = self.call("compliance", "POST", "/kyc/freeze", {
            "asset_id": self.asset_id, "user_id": self.ids["investorA"], "frozen": True,
            "reason_code": "COURT_ORDER", "reason_text": "Lenh toa an live test", "basis_doc_sha256": SHA,
            "revoke_kyc": True})
        rev = res["kyc_revocation"]
        self.assertTrue(rev["ok"], rev)
        self.assertTrue(rev["claim_tx_hashes"])
        self.assertTrue(rev["whitelist_tx_hash"])

        self.assertFalse(onchainid.status(self.addr("investorA"))["verified"])
        self.assertFalse(self.legacy_verified("investorA"))
        self.assertEqual(self.transfer_from_a_to_b(), 0)

        db = self.Session()
        try:
            prof = db.query(InvestorProfile).filter(
                InvestorProfile.user_id == self.ids["investorA"]).one_or_none()
            self.assertIsNotNone(prof)
            self.assertEqual(prof.kyc_status, "revoked")
            kinds = [r.kind for r in db.query(EnforcementAction).order_by(EnforcementAction.id).all()]
            self.assertEqual(kinds, ["freeze", "claim_revoke"])
        finally:
            db.close()

        # Retry is safe: nothing left to revoke.
        again = self.call("compliance", "POST", "/kyc/freeze", {
            "asset_id": self.asset_id, "user_id": self.ids["investorA"], "frozen": True,
            "reason_code": "COURT_ORDER", "reason_text": "Lenh toa an live test", "basis_doc_sha256": SHA,
            "revoke_kyc": True})["kyc_revocation"]
        self.assertTrue(again["ok"] and again["already_revoked"], again)

        # Unfreeze does not restore KYC.
        self.call("compliance", "POST", "/kyc/freeze", {
            "asset_id": self.asset_id, "user_id": self.ids["investorA"], "frozen": False,
            "reason_code": "ERROR_CORRECTION", "reason_text": "Mo bang live test"})
        self.assertFalse(onchainid.status(self.addr("investorA"))["verified"])
        # Unfrozen but KYC revoked: the transfer still reverts.
        self.assertEqual(self.transfer_from_a_to_b(), 0)

        # Forced transfer to the revoked wallet is refused (receiver check reads ONCHAINID too).
        mint_legacy(self.token_addr, self.addr("investorB"), 2 * E18)
        r = self.call("compliance", "POST", "/compliance/forced-transfer", {
            "asset_id": self.asset_id, "from_user_id": self.ids["investorB"],
            "to_user_id": self.ids["investorA"], "amount": str(E18), "reason": "Thu hoi vi mat khoa"}, expect=400)
        self.assertIn("KYC", str(r["detail"]))


if __name__ == "__main__":
    unittest.main()
