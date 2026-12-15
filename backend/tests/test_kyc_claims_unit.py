"""kyc.py issues and revokes ONCHAINID claims (no chain: the chain calls are replaced).

The legacy whitelist is still written (old assets, Marketplace, DocumentRegistry read it); on top
of it every approval gives the wallet an ONCHAINID with KYC / tier / residency claims, every
removal revokes them, and the investor's KYC profile follows the workflow state machine."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from eth_abi import decode
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.core.config import Settings
from app.models.db import Base, InvestorProfile, KycApplication, StateTransition, User, get_db
from app.services import onchainid

COMPLIANCE = SimpleNamespace(id=3, role_label="compliance", address="0x" + "33" * 20, username="compliance",
                             display_name="Compliance", email=None)
INVESTOR = SimpleNamespace(id=4, role_label="investor", address="0x" + "44" * 20, username="inv",
                           display_name="Inv", email=None)
IDENTITY = "0x" + "1d" * 20


class LabNoticeDefault(unittest.TestCase):
    def test_lab_defaults_to_zero_notice_like_the_lab_chain(self):
        self.assertEqual(Settings(lab_mode=True).offering_notice_days, 0)

    def test_explicit_value_wins(self):
        self.assertEqual(Settings(lab_mode=True, offering_notice_days=7).offering_notice_days, 7)


class ClaimSignature(unittest.TestCase):
    def test_signature_matches_the_claim_issuer_scheme(self):
        pk = "0x" + "11" * 32
        identity = "0x" + "ab" * 20
        sig, data = onchainid.sign_claim(pk, identity, onchainid.TIER, 2, 1_900_000_000)
        self.assertEqual(decode(["uint256", "uint256"], data), (2, 1_900_000_000))
        digest = Web3.solidity_keccak(["bytes"], [
            Web3.to_bytes(hexstr=Web3.to_hex(
                __import__("eth_abi").encode(["address", "uint256", "bytes"], [identity, onchainid.TIER, data])))])
        signer = Account.recover_message(encode_defunct(primitive=digest), signature=sig)
        self.assertEqual(signer, Account.from_key(pk).address)


class KycClaimsApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        self.engine = engine
        self.Session = sessionmaker(bind=engine, autoflush=False)
        db = self.Session()
        db.add(User(id=3, username="compliance", display_name="Compliance", role_label="compliance", address=COMPLIANCE.address))
        db.add(User(id=4, username="inv", display_name="Inv", role_label="investor", address=INVESTOR.address))
        db.commit()
        db.close()
        from app.main import app
        from app.services.auth import get_current_user

        self.app = app
        self.as_user = INVESTOR

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: self.as_user
        self.client = TestClient(app)
        self.verified = False
        self.issue = mock.Mock(return_value={"identity": IDENTITY, "tx_hashes": ["0x" + "aa" * 32]})
        self.revoke = mock.Mock(return_value=["0x" + "bb" * 32])
        self.residency = mock.Mock(return_value=["0x" + "cc" * 32])
        patches = [
            mock.patch("app.api.kyc._on_chain_verified", side_effect=lambda a: self.verified),
            mock.patch("app.api.kyc._on_chain_foreign", return_value=False),
            mock.patch("app.api.kyc._whitelist_address", return_value="0x" + "ee" * 32),
            mock.patch("app.api.kyc.send_role_tx", return_value="0x" + "dd" * 32),
            mock.patch("app.api.kyc.contract"),
            mock.patch("app.api.kyc.onchainid.issue_claims", self.issue),
            mock.patch("app.api.kyc.onchainid.revoke_claims", self.revoke),
            mock.patch("app.api.kyc.onchainid.update_residency", self.residency),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def profile(self) -> InvestorProfile:
        db = self.Session()
        try:
            return db.query(InvestorProfile).filter(InvestorProfile.user_id == INVESTOR.id).one()
        finally:
            db.close()

    def submit(self) -> int:
        self.as_user = INVESTOR
        r = self.client.post("/kyc/submit", json={"full_name": "Nguyễn Văn A", "id_number": "079200001234"})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def test_submit_moves_profile_to_pending(self):
        self.submit()
        self.assertEqual(self.profile().kyc_status, "pending")

    def test_approve_issues_claims_with_tier_and_residency(self):
        kid = self.submit()
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/{kid}/approve?tier=2")
        self.assertEqual(r.status_code, 200, r.text)
        args = self.issue.call_args
        self.assertEqual(args.kwargs["wallet"], Web3.to_checksum_address(INVESTOR.address))
        self.assertEqual((args.kwargs["tier"], args.kwargs["country"]), (2, 704))
        self.assertEqual(r.json()["onchain_identity"], IDENTITY)
        p = self.profile()
        self.assertEqual((p.kyc_status, p.tier, p.residency_country, p.onchain_identity), ("approved", 2, 704, IDENTITY))

    def test_foreign_approval_without_country_gets_residency_zero(self):
        kid = self.submit()
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/{kid}/approve?foreign=true")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((self.issue.call_args.kwargs["tier"], self.issue.call_args.kwargs["country"]), (1, 0))

    def test_foreign_flag_and_vietnam_country_conflict(self):
        kid = self.submit()
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/{kid}/approve?foreign=true&country=704")
        self.assertEqual(r.status_code, 400)
        self.issue.assert_not_called()

    def test_reject_records_reason_code(self):
        kid = self.submit()
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/{kid}/reject", json={"reason": "Ảnh CCCD mờ", "reason_code": "DOC_UNREADABLE"})
        self.assertEqual(r.status_code, 200, r.text)
        p = self.profile()
        self.assertEqual((p.kyc_status, p.rejection_count), ("rejected", 1))
        db = self.Session()
        last = db.query(StateTransition).order_by(StateTransition.id.desc()).first()
        db.close()
        self.assertEqual((last.to_state, last.reason_code), ("rejected", "DOC_UNREADABLE"))

    def test_unwhitelist_revokes_claims(self):
        kid = self.submit()
        self.as_user = COMPLIANCE
        self.client.post(f"/kyc/{kid}/approve")
        self.verified = True
        r = self.client.post(f"/kyc/unwhitelist/{INVESTOR.id}")
        self.assertEqual(r.status_code, 200, r.text)
        self.revoke.assert_called_once()
        self.assertEqual(self.revoke.call_args.kwargs["wallet"], Web3.to_checksum_address(INVESTOR.address))
        self.assertEqual(self.profile().kyc_status, "revoked")

    def test_direct_lab_whitelist_onboards_without_a_submit(self):
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/whitelist/{INVESTOR.id}?foreign=false")
        self.assertEqual(r.status_code, 200, r.text)
        self.issue.assert_called_once()
        self.assertEqual(self.profile().kyc_status, "approved")

    def test_nationality_change_reissues_residency(self):
        self.verified = True
        self.as_user = COMPLIANCE
        with mock.patch("app.api.kyc._set_nationality", return_value=["0x" + "01" * 32]):
            r = self.client.post("/kyc/nationality", json={"user_id": INVESTOR.id, "foreign": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.residency.call_args.kwargs["country"], 0)

    def test_third_rejection_locks_new_submissions(self):
        for _ in range(3):
            kid = self.submit()
            self.as_user = COMPLIANCE
            self.client.post(f"/kyc/{kid}/reject", json={"reason": "Sai", "reason_code": "X"})
        self.as_user = INVESTOR
        r = self.client.post("/kyc/submit", json={"full_name": "A", "id_number": "079200001234"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("locked", r.json()["detail"]["missing"])

    def test_existing_kyc_rows_untouched_on_failure(self):
        kid = self.submit()
        self.issue.side_effect = onchainid.ChainError("revert")
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/{kid}/approve")
        self.assertEqual(r.status_code, 400)
        db = self.Session()
        self.assertEqual(db.get(KycApplication, kid).status, "pending")
        db.close()
        self.assertEqual(self.profile().kyc_status, "pending")


if __name__ == "__main__":
    unittest.main()
