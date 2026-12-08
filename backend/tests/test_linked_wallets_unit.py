"""P1-06: Link multiple wallets to one ONCHAINID.

TDD suite covering:
1. Replay-safe ASCII EIP-191 ownership challenge (nonce, chain_id, expires_at, real identity) & signature validation.
2. Conflict & identity-hijack prevention + DB partial unique index enforcement.
3. Fail-closed behavior when ONCHAINID / ClaimIdentityRegistry is unavailable.
4. Compliance RBAC, KYC expiry/verified checks, strict residency country requirement, and status validation.
5. ONCHAINID service helpers (register_linked_wallet, unlink_wallet) fail-closed & conflict guards.
6. Hash-chained audit log entries (entity_type='linked_wallet') including wallet/identity context & verify_chain.
7. Per-identity tier limits across primary + linked + unlinked wallets, fail-closed RPC reads, and unlinked cancel/refund.
8. Alembic migration 0017 upgrade & downgrade (linked_wallets partial unique index + linked_wallet_challenges).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.models.db import (
    AssetDossier,
    Base,
    InvestorProfile,
    LinkedWallet,
    LinkedWalletChallenge,
    Offering,
    StateTransition,
    User,
    get_db,
)
from app.services import eip712, onchainid, workflow as wf

ADMIN_PK = "0x" + "11" * 32
ISSUER_PK = "0x" + "22" * 32
COMPLIANCE_PK = "0x" + "33" * 32
INV1_PK = "0x" + "44" * 32
INV2_PK = "0x" + "55" * 32
WALLET2_PK = "0x" + "66" * 32
WALLET3_PK = "0x" + "77" * 32
WALLET4_PK = "0x" + "88" * 32

ADMIN = SimpleNamespace(
    id=1, role_label="admin", address=Account.from_key(ADMIN_PK).address,
    username="admin", display_name="Admin", email=None,
)
ISSUER = SimpleNamespace(
    id=2, role_label="issuer", address=Account.from_key(ISSUER_PK).address,
    username="issuer", display_name="Issuer", email=None,
)
COMPLIANCE = SimpleNamespace(
    id=3, role_label="compliance", address=Account.from_key(COMPLIANCE_PK).address,
    username="compliance", display_name="Compliance", email=None,
)
INVESTOR = SimpleNamespace(
    id=4, role_label="investor", address=Account.from_key(INV1_PK).address,
    username="investorA", display_name="Investor A", email=None,
)
INVESTOR2 = SimpleNamespace(
    id=5, role_label="investor", address=Account.from_key(INV2_PK).address,
    username="investorB", display_name="Investor B", email=None,
)
WALLET2 = Account.from_key(WALLET2_PK).address
WALLET3 = Account.from_key(WALLET3_PK).address
WALLET4 = Account.from_key(WALLET4_PK).address

IDENTITY_A = Web3.to_checksum_address("0x" + "1d" * 20)
IDENTITY_B = Web3.to_checksum_address("0x" + "2d" * 20)
ZERO_ADDR = "0x" + "00" * 20
E18 = 10**18


def _sign_personal(message: str, private_key: str) -> str:
    signed = Account.sign_message(encode_defunct(text=message), private_key=private_key)
    return "0x" + bytes(signed.signature).hex()


def _malleable_twin(sig_hex: str) -> str:
    """Flip s -> N - s and v -> 27/28 twin (valid secp256k1, rejected by OZ/low-s rules)."""
    raw = bytearray(bytes.fromhex(sig_hex.removeprefix("0x")))
    s = int.from_bytes(raw[32:64], "big")
    v = raw[64]
    twin_s = eip712.SECP256K1_N - s
    twin_v = 28 if v in (27, 0) else 27
    raw[32:64] = twin_s.to_bytes(32, "big")
    raw[64] = twin_v
    return "0x" + bytes(raw).hex()


class LinkedWalletsApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        db = self.Session()
        for u in (ADMIN, ISSUER, COMPLIANCE, INVESTOR, INVESTOR2):
            db.add(User(
                id=u.id,
                username=u.username,
                display_name=u.display_name,
                role_label=u.role_label,
                address=u.address,
            ))
        db.add(InvestorProfile(
            user_id=INVESTOR.id,
            kyc_status="approved",
            tier=1,
            residency_country=704,
            kyc_expires_at=datetime.utcnow() + timedelta(days=365),
            onchain_identity=IDENTITY_A,
        ))
        db.add(InvestorProfile(
            user_id=INVESTOR2.id,
            kyc_status="none",
            tier=0,
        ))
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

        self.onchain_available = True
        self.chain_identities: dict[str, str] = {
            INVESTOR.address.lower(): IDENTITY_A,
        }
        self.owner_chain_status: dict = {
            "identity": IDENTITY_A,
            "verified": True,
            "tier": 1,
            "foreign": False,
            "country": 704,
        }
        self.register_mock = mock.Mock(return_value="0x" + "ab" * 32)
        self.unlink_mock = mock.Mock(return_value="0x" + "cd" * 32)
        patches = [
            mock.patch("app.api.kyc.onchainid.available", side_effect=lambda: self.onchain_available),
            mock.patch(
                "app.api.kyc.onchainid.identity_of",
                side_effect=lambda w: self.chain_identities.get(Web3.to_checksum_address(w).lower()),
            ),
            mock.patch("app.api.kyc.onchainid.status", side_effect=lambda _w: dict(self.owner_chain_status)),
            mock.patch("app.api.kyc.onchainid.register_linked_wallet", self.register_mock),
            mock.patch("app.api.kyc.onchainid.unlink_wallet", self.unlink_mock),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def _challenge(self, addr: str) -> dict:
        r = self.client.get(f"/kyc/me/linked-wallets/challenge?address={addr}")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _request_link(self, addr: str = WALLET2, pk: str = WALLET2_PK, label: str = "Ledger") -> dict:
        ch = self._challenge(addr)
        sig = _sign_personal(ch["message"], pk)
        r = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": addr, "signature": sig, "nonce": ch["nonce"], "label": label},
        )
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_challenge_requires_approved_kyc_and_is_ascii_with_nonce(self):
        # Unapproved investor cannot request a linked-wallet challenge
        self.as_user = INVESTOR2
        r_no_kyc = self.client.get(f"/kyc/me/linked-wallets/challenge?address={WALLET3}")
        self.assertEqual(r_no_kyc.status_code, 409, r_no_kyc.text)

        self.as_user = INVESTOR
        self.assertEqual(self.client.get(f"/kyc/me/linked-wallets/challenge?address={ZERO_ADDR}").status_code, 400)
        self.assertEqual(self.client.get(f"/kyc/me/linked-wallets/challenge?address={INVESTOR.address}").status_code, 400)

        ch = self._challenge(WALLET2)
        self.assertTrue(ch["message"].isascii(), "Challenge message must be pure ASCII for wallet UTF-8 consistency")
        self.assertIn(WALLET2, ch["message"])
        self.assertIn(IDENTITY_A, ch["message"])
        self.assertIn(ch["nonce"], ch["message"])
        self.assertIn(str(ch["chain_id"]), ch["message"])
        self.assertEqual(ch["identity"], IDENTITY_A)

    def test_signature_validation_and_replay_protection(self):
        ch = self._challenge(WALLET2)

        # Missing / malformed signature -> 400
        self.assertEqual(
            self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": "0x1234", "nonce": ch["nonce"]}).status_code,
            400,
        )

        # Signature signed by wrong wallet (primary key instead of WALLET2_PK) -> 400
        wrong_sig = _sign_personal(ch["message"], INV1_PK)
        r_wrong = self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": wrong_sig, "nonce": ch["nonce"]})
        self.assertEqual(r_wrong.status_code, 400, r_wrong.text)

        # Malleable high-s twin signature -> 400
        good_sig = _sign_personal(ch["message"], WALLET2_PK)
        high_s_sig = _malleable_twin(good_sig)
        r_mal = self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": high_s_sig, "nonce": ch["nonce"]})
        self.assertEqual(r_mal.status_code, 400, r_mal.text)

        # Valid signature from new wallet -> 201 pending; raw signature NOT returned
        r_ok = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": WALLET2, "signature": good_sig, "nonce": ch["nonce"], "label": "Hardware"},
        )
        self.assertEqual(r_ok.status_code, 201, r_ok.text)
        data = r_ok.json()
        self.assertEqual(data["status"], "pending")
        self.assertNotIn("signature", data)
        self.assertIn("signature_preview", data)

        # Compliance rejects so wallet becomes free again; replaying the OLD signature/nonce MUST fail (400)
        self.as_user = COMPLIANCE
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{data['id']}/reject").status_code, 200)
        self.as_user = INVESTOR
        r_replay = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": WALLET2, "signature": good_sig, "nonce": ch["nonce"]},
        )
        self.assertEqual(r_replay.status_code, 400, r_replay.text)

        # Expired challenge is rejected (400)
        ch2 = self._challenge(WALLET2)
        db = self.Session()
        c_row = db.query(LinkedWalletChallenge).filter(LinkedWalletChallenge.nonce == ch2["nonce"]).one()
        c_row.expires_at = datetime.utcnow() - timedelta(minutes=1)
        db.commit()
        db.close()
        expired_sig = _sign_personal(ch2["message"], WALLET2_PK)
        r_exp = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": WALLET2, "signature": expired_sig, "nonce": ch2["nonce"]},
        )
        self.assertEqual(r_exp.status_code, 400, r_exp.text)

    def test_fail_closed_when_onchainid_unavailable(self):
        row = self._request_link(WALLET2, WALLET2_PK)
        link_id = row["id"]

        # Turn off ONCHAINID availability
        self.onchain_available = False

        # Investor challenge & request fail closed (503)
        self.assertEqual(self.client.get(f"/kyc/me/linked-wallets/challenge?address={WALLET3}").status_code, 503)

        # Compliance approve fails closed (503) and keeps row pending + no audit written
        self.as_user = COMPLIANCE
        r_app = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r_app.status_code, 503, r_app.text)
        self.register_mock.assert_not_called()

        # Approve with chain available, then turn off chain and verify unlink fails closed (503)
        self.onchain_available = True
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/approve").status_code, 200)
        self.onchain_available = False
        r_un = self.client.post(f"/kyc/linked-wallets/{link_id}/unlink")
        self.assertEqual(r_un.status_code, 503, r_un.text)
        self.unlink_mock.assert_not_called()

        db = self.Session()
        self.assertEqual(db.get(LinkedWallet, link_id).status, "approved")
        db.close()

    def test_rejects_wallet_bound_to_another_identity_or_user_and_db_partial_unique_index(self):
        # Already another user's primary address -> 409 at challenge
        r_user = self.client.get(f"/kyc/me/linked-wallets/challenge?address={INVESTOR2.address}")
        self.assertEqual(r_user.status_code, 409, r_user.text)

        # Already bound on-chain to another ONCHAINID -> 409 at challenge
        self.chain_identities[WALLET2.lower()] = IDENTITY_B
        r_chain = self.client.get(f"/kyc/me/linked-wallets/challenge?address={WALLET2}")
        self.assertEqual(r_chain.status_code, 409, r_chain.text)

        # Clear chain conflict, create pending link, duplicate request must be rejected -> 409
        self.chain_identities.pop(WALLET2.lower())
        ch = self._challenge(WALLET2)
        sig = _sign_personal(ch["message"], WALLET2_PK)
        self.assertEqual(
            self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": sig, "nonce": ch["nonce"]}).status_code,
            201,
        )
        # DB partial unique index prevents concurrent active rows at DB level too
        db = self.Session()
        try:
            db.add(LinkedWallet(
                user_id=INVESTOR2.id,
                address=WALLET2,
                address_lower=WALLET2.lower(),
                identity=IDENTITY_B,
                status="pending",
                message="m",
                signature="0x" + "11" * 65,
            ))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()
        finally:
            db.close()

        # If wallet gets bound on chain to another identity before approval, compliance approve rejects -> 409
        link_id = self.client.get("/kyc/me/linked-wallets").json()["wallets"][0]["id"]
        self.chain_identities[WALLET2.lower()] = IDENTITY_B
        self.as_user = COMPLIANCE
        r_app = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r_app.status_code, 409, r_app.text)
        self.register_mock.assert_not_called()

    def test_compliance_approval_checks_expiry_onchain_verified_residency_and_rbac(self):
        row = self._request_link(WALLET2, WALLET2_PK)
        link_id = row["id"]

        for actor in (INVESTOR, ISSUER, ADMIN):
            self.as_user = actor
            self.assertEqual(self.client.get("/kyc/linked-wallets").status_code, 403)
            self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/approve").status_code, 403)
            self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/reject").status_code, 403)
            self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/unlink").status_code, 403)

        self.as_user = COMPLIANCE
        self.assertEqual(self.client.get("/kyc/linked-wallets?status=invalid_state").status_code, 400)

        # Expired KYC blocks approval -> 409
        db = self.Session()
        prof = db.query(InvestorProfile).filter(InvestorProfile.user_id == INVESTOR.id).one()
        prof.kyc_expires_at = datetime.utcnow() - timedelta(hours=1)
        db.commit()
        db.close()
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/approve").status_code, 409)

        # Restore expiry, mark chain unverified -> 409
        db = self.Session()
        prof = db.query(InvestorProfile).filter(InvestorProfile.user_id == INVESTOR.id).one()
        prof.kyc_expires_at = datetime.utcnow() + timedelta(days=365)
        prof.residency_country = None
        db.commit()
        db.close()
        self.owner_chain_status["verified"] = False
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/approve").status_code, 409)

        # Restore verified, set residency country missing on BOTH DB & chain -> 409 (no silent 704 fallback)
        self.owner_chain_status["verified"] = True
        self.owner_chain_status["country"] = None
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/approve").status_code, 409)
        self.register_mock.assert_not_called()

        # Provide country on chain -> approve succeeds
        self.owner_chain_status["country"] = 410
        r_ok = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        self.assertEqual(self.register_mock.call_args.kwargs["country"], 410)
        self.assertNotIn("signature", r_ok.json())

        # Unlink works and cannot be repeated
        r_un = self.client.post(f"/kyc/linked-wallets/{link_id}/unlink", json={"reason": "Compromised key"})
        self.assertEqual(r_un.status_code, 200, r_un.text)
        self.assertEqual(r_un.json()["status"], "unlinked")
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/unlink").status_code, 400)

    def test_reject_allows_fresh_challenge_and_audit_log_is_hash_chained(self):
        row = self._request_link(WALLET2, WALLET2_PK)
        link_id = row["id"]

        self.as_user = COMPLIANCE
        r_rej = self.client.post(
            f"/kyc/linked-wallets/{link_id}/reject",
            json={"reason": "Invalid label", "reason_code": "BAD_WALLET"},
        )
        self.assertEqual(r_rej.status_code, 200, r_rej.text)

        # Investor requests again with a fresh challenge
        self.as_user = INVESTOR
        row2 = self._request_link(WALLET2, WALLET2_PK, label="Retry")
        self.as_user = COMPLIANCE
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{row2['id']}/approve").status_code, 200)
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{row2['id']}/unlink", json={"reason": "Lost key"}).status_code, 200)

        db = self.Session()
        try:
            ok, bad = wf.verify_chain(db)
            self.assertEqual((ok, bad), (True, None))
            rows = (
                db.query(StateTransition)
                .filter(StateTransition.entity_type == "linked_wallet")
                .order_by(StateTransition.id)
                .all()
            )
            self.assertEqual(
                [(r.from_state, r.to_state) for r in rows],
                [
                    ("none", "pending"),
                    ("pending", "rejected"),
                    ("none", "pending"),
                    ("pending", "approved"),
                    ("approved", "unlinked"),
                ],
            )
            self.assertIn(WALLET2, rows[1].reason)
            self.assertIn(WALLET2, rows[4].reason)
            self.assertEqual(rows[3].tx_hash, "0x" + "ab" * 32)
            self.assertEqual(rows[4].tx_hash, "0x" + "cd" * 32)
        finally:
            db.close()

    def test_max_linked_wallets_limit_enforced(self):
        for i in range(5):
            pk = "0x" + f"{0x90 + i:02x}" * 32
            addr = Account.from_key(pk).address
            self._request_link(addr, pk, label=f"W{i}")
        pk6 = "0x" + "9a" * 32
        addr6 = Account.from_key(pk6).address
        r6 = self.client.get(f"/kyc/me/linked-wallets/challenge?address={addr6}")
        self.assertEqual(r6.status_code, 409, r6.text)

    def test_onboarding_step5_marks_multi_wallet_ready(self):
        self.as_user = INVESTOR2
        r = self.client.get("/kyc/me/onboarding")
        self.assertEqual(r.status_code, 200, r.text)
        wallet_step = r.json()["steps"]["wallet"]
        self.assertFalse(wallet_step["multi_wallet_soon"])
        self.assertEqual(wallet_step["linked_count"], 0)

    def test_approve_rejects_db_vs_onchain_identity_mismatch_and_rpc_error(self):
        row = self._request_link(WALLET2, WALLET2_PK)
        link_id = row["id"]
        self.as_user = COMPLIANCE

        # Chain reports different ONCHAINID than DB -> 409
        self.owner_chain_status["identity"] = IDENTITY_B
        r_mismatch = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r_mismatch.status_code, 409, r_mismatch.text)
        self.register_mock.assert_not_called()

        # RPC error reading onchainid.status -> sanitized 503 (must not leak internal RPC message)
        with mock.patch("app.api.kyc.onchainid.status", side_effect=RuntimeError("RPC down")):
            r_rpc = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
            self.assertEqual(r_rpc.status_code, 503, r_rpc.text)
            self.assertNotIn("RPC down", r_rpc.text)
            self.register_mock.assert_not_called()

        # Restore owner status, then simulate RPC error reading identity_of(target_wallet) -> sanitized 503
        self.owner_chain_status["identity"] = IDENTITY_A
        with mock.patch(
            "app.api.kyc.onchainid.identity_of",
            side_effect=RuntimeError("http://internal-node:8545 down"),
        ):
            r_rpc2 = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
            self.assertEqual(r_rpc2.status_code, 503, r_rpc2.text)
            self.assertNotIn("internal-node", r_rpc2.text)
            self.register_mock.assert_not_called()

    def test_reconcile_stuck_approving_and_unlinking_rows(self):
        # Subcase A: crash while status='approving' AFTER on-chain registerIdentity succeeded
        w2 = self._request_link(WALLET2, WALLET2_PK)
        w2_id = w2["id"]
        db = self.Session()
        try:
            row = db.get(LinkedWallet, w2_id)
            row.status = "approving"
            row.reviewed_at = datetime.utcnow()
            db.commit()
        finally:
            db.close()
        self.chain_identities[WALLET2.lower()] = IDENTITY_A

        self.as_user = COMPLIANCE
        self.register_mock.reset_mock()
        r_rec_app = self.client.post(f"/kyc/linked-wallets/{w2_id}/approve")
        self.assertEqual(r_rec_app.status_code, 200, r_rec_app.text)
        self.assertEqual(r_rec_app.json()["status"], "approved")
        self.register_mock.assert_not_called()

        # Subcase B & C: fresh in-flight approving -> 409; stale approving (not yet on-chain) -> retry -> 200
        self.as_user = INVESTOR
        w3 = self._request_link(WALLET3, WALLET3_PK)
        w3_id = w3["id"]
        db = self.Session()
        try:
            row3 = db.get(LinkedWallet, w3_id)
            row3.status = "approving"
            row3.reviewed_at = datetime.utcnow()
            db.commit()
        finally:
            db.close()

        self.as_user = COMPLIANCE
        self.register_mock.reset_mock()
        r_inflight_app = self.client.post(f"/kyc/linked-wallets/{w3_id}/approve")
        self.assertEqual(r_inflight_app.status_code, 409, r_inflight_app.text)
        self.register_mock.assert_not_called()

        db = self.Session()
        try:
            row3 = db.get(LinkedWallet, w3_id)
            row3.reviewed_at = datetime.utcnow() - timedelta(minutes=5)
            db.commit()
        finally:
            db.close()
        r_stale_app = self.client.post(f"/kyc/linked-wallets/{w3_id}/approve")
        self.assertEqual(r_stale_app.status_code, 200, r_stale_app.text)
        self.assertEqual(r_stale_app.json()["status"], "approved")
        self.register_mock.assert_called_once()

        # Subcase D: crash while status='unlinking' AFTER on-chain deleteIdentity succeeded
        db = self.Session()
        try:
            row2 = db.get(LinkedWallet, w2_id)
            row2.status = "unlinking"
            row2.unlinked_at = datetime.utcnow()
            db.commit()
        finally:
            db.close()
        self.chain_identities.pop(WALLET2.lower(), None)

        self.unlink_mock.reset_mock()
        r_rec_un = self.client.post(f"/kyc/linked-wallets/{w2_id}/unlink")
        self.assertEqual(r_rec_un.status_code, 200, r_rec_un.text)
        self.assertEqual(r_rec_un.json()["status"], "unlinked")
        self.unlink_mock.assert_not_called()

        # Subcase E & F: fresh in-flight unlinking -> 409; stale unlinking (still on-chain) -> retry -> 200
        db = self.Session()
        try:
            row3 = db.get(LinkedWallet, w3_id)
            row3.status = "unlinking"
            row3.unlinked_at = datetime.utcnow()
            db.commit()
        finally:
            db.close()
        self.chain_identities[WALLET3.lower()] = IDENTITY_A

        self.unlink_mock.reset_mock()
        r_inflight_un = self.client.post(f"/kyc/linked-wallets/{w3_id}/unlink")
        self.assertEqual(r_inflight_un.status_code, 409, r_inflight_un.text)
        self.unlink_mock.assert_not_called()

        db = self.Session()
        try:
            row3 = db.get(LinkedWallet, w3_id)
            row3.unlinked_at = datetime.utcnow() - timedelta(minutes=5)
            db.commit()
        finally:
            db.close()
        r_stale_un = self.client.post(f"/kyc/linked-wallets/{w3_id}/unlink")
        self.assertEqual(r_stale_un.status_code, 200, r_stale_un.text)
        self.assertEqual(r_stale_un.json()["status"], "unlinked")
        self.unlink_mock.assert_called_once()

        # Verify reconciliation audit transitions were recorded on WALLET2
        db = self.Session()
        try:
            transitions = (
                db.query(StateTransition)
                .filter(StateTransition.entity_type == "linked_wallet", StateTransition.entity_id == w2_id)
                .order_by(StateTransition.id)
                .all()
            )
            self.assertEqual(
                [(t.from_state, t.to_state) for t in transitions],
                [("none", "pending"), ("approving", "approved"), ("unlinking", "unlinked")],
            )
        finally:
            db.close()

    def test_approve_and_unlink_release_transient_claim_on_chain_error(self):
        row = self._request_link(WALLET2, WALLET2_PK)
        link_id = row["id"]
        self.as_user = COMPLIANCE

        # If register_linked_wallet raises ChainError, row reverts from approving -> pending
        self.register_mock.side_effect = onchainid.ChainError("gas fail")
        r_fail_app = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r_fail_app.status_code, 400, r_fail_app.text)
        db = self.Session()
        self.assertEqual(db.get(LinkedWallet, link_id).status, "pending")
        db.close()

        # Retry succeeds once chain recovers
        self.register_mock.side_effect = None
        self.register_mock.return_value = "0x" + "ab" * 32
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/approve").status_code, 200)

        # If unlink_wallet raises ChainError, row reverts from unlinking -> approved
        self.unlink_mock.side_effect = onchainid.ChainError("rpc fail")
        r_fail_un = self.client.post(f"/kyc/linked-wallets/{link_id}/unlink")
        self.assertEqual(r_fail_un.status_code, 400, r_fail_un.text)
        db = self.Session()
        self.assertEqual(db.get(LinkedWallet, link_id).status, "approved")
        db.close()

        # Retry succeeds once chain recovers
        self.unlink_mock.side_effect = None
        self.unlink_mock.return_value = "0x" + "cd" * 32
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/unlink").status_code, 200)

    def test_new_challenge_invalidates_previous_unused_challenge(self):
        ch1 = self._challenge(WALLET2)
        ch2 = self._challenge(WALLET2)
        self.assertNotEqual(ch1["nonce"], ch2["nonce"])

        sig1 = _sign_personal(ch1["message"], WALLET2_PK)
        r1 = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": WALLET2, "signature": sig1, "nonce": ch1["nonce"]},
        )
        self.assertEqual(r1.status_code, 400, r1.text)

        sig2 = _sign_personal(ch2["message"], WALLET2_PK)
        r2 = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": WALLET2, "signature": sig2, "nonce": ch2["nonce"]},
        )
        self.assertEqual(r2.status_code, 201, r2.text)


class OnchainidLinkedWalletServiceTest(unittest.TestCase):
    def test_register_and_unlink_linked_wallet(self):
        reg = mock.Mock()
        reg.functions.identity.return_value.call.return_value = ZERO_ADDR
        reg.functions.contains.return_value.call.return_value = True
        reg.functions.registerIdentity.return_value = "REG_FN"
        reg.functions.deleteIdentity.return_value = "DEL_FN"

        with (
            mock.patch.object(onchainid, "available", return_value=True),
            mock.patch.object(onchainid, "contract", return_value=reg),
            mock.patch.object(onchainid, "send_role_tx", side_effect=["0x" + "11" * 32, "0x" + "22" * 32]) as send,
        ):
            tx1 = onchainid.register_linked_wallet(None, wallet=WALLET2, identity=IDENTITY_A, country=704, actor_id=3)
            self.assertEqual(tx1, "0x" + "11" * 32)
            reg.functions.registerIdentity.assert_called_once_with(WALLET2, IDENTITY_A, 704)
            self.assertEqual(send.call_args_list[0].args[:4], ("compliance", 3, "registerLinkedWallet", "ClaimIdentityRegistry"))

            tx2 = onchainid.unlink_wallet(None, wallet=WALLET2, actor_id=3)
            self.assertEqual(tx2, "0x" + "22" * 32)
            reg.functions.deleteIdentity.assert_called_once_with(WALLET2)
            self.assertEqual(send.call_args_list[1].args[:4], ("compliance", 3, "deleteIdentity", "ClaimIdentityRegistry"))

    def test_register_and_unlink_fail_closed_when_unavailable(self):
        with mock.patch.object(onchainid, "available", return_value=False):
            with self.assertRaises(onchainid.ChainError):
                onchainid.register_linked_wallet(None, wallet=WALLET2, identity=IDENTITY_A, country=704, actor_id=3)
            with self.assertRaises(onchainid.ChainError):
                onchainid.unlink_wallet(None, wallet=WALLET2, actor_id=3)

    def test_register_linked_wallet_rejects_wallet_bound_to_other_identity(self):
        reg = mock.Mock()
        reg.functions.identity.return_value.call.return_value = IDENTITY_B

        with (
            mock.patch.object(onchainid, "available", return_value=True),
            mock.patch.object(onchainid, "contract", return_value=reg),
            mock.patch.object(onchainid, "send_role_tx") as send,
        ):
            with self.assertRaises(onchainid.ChainError):
                onchainid.register_linked_wallet(None, wallet=WALLET2, identity=IDENTITY_A, country=704, actor_id=3)
            send.assert_not_called()


class IdentityWideTierLimitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        db = self.Session()
        db.add(User(id=2, username="issuer", display_name="Issuer", role_label="issuer", address=ISSUER.address))
        db.add(User(id=3, username="compliance", display_name="Compliance", role_label="compliance", address=COMPLIANCE.address))
        db.add(User(id=4, username="investorA", display_name="Investor A", role_label="investor", address=INVESTOR.address))
        db.add(User(id=5, username="investorB", display_name="Investor B", role_label="investor", address=INVESTOR2.address))
        db.add(InvestorProfile(
            user_id=INVESTOR.id,
            kyc_status="approved",
            tier=1,
            residency_country=704,
            kyc_expires_at=datetime.utcnow() + timedelta(days=365),
            onchain_identity=IDENTITY_A,
        ))
        db.add(InvestorProfile(
            user_id=INVESTOR2.id,
            kyc_status="approved",
            tier=2,
            residency_country=704,
            kyc_expires_at=datetime.utcnow() + timedelta(days=365),
            onchain_identity=IDENTITY_B,
        ))
        d = AssetDossier(id=1, issuer_id=ISSUER.id, title="Căn hộ Lam Sơn", state="offering", max_supply_tokens=1000)
        db.add(d)
        db.add(Offering(
            id=10,
            dossier_id=1,
            state="open",
            chain_offering_id=7,
            price_raw="50000000",
            soft_cap_tokens=100,
            hard_cap_tokens=1000,
            min_purchase_tokens=1,
            tier1_max_tokens=200,
            tier2_max_tokens=500,
            opens_at=datetime.utcnow() - timedelta(days=1),
            closes_at=datetime.utcnow() + timedelta(days=10),
        ))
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

        self.identity_subscribed = 150 * E18
        self.identity_call_raises: Exception | None = None
        self.chain_identities: dict[str, str] = {
            INVESTOR.address.lower(): IDENTITY_A,
            INVESTOR2.address.lower(): IDENTITY_B,
        }
        self.positions: dict[str, tuple[int, int, int]] = {
            INVESTOR.address.lower(): (150 * E18, 150 * 50_000_000, 1),  # Escrowed
        }

        def _identity_subscribed(_cid, _ident):
            def _call():
                if self.identity_call_raises is not None:
                    raise self.identity_call_raises
                return self.identity_subscribed

            return SimpleNamespace(call=_call)

        def _send_addr_tx(**kwargs):
            # When subscribe tx runs from a wallet, dynamically update mock positions & identitySubscribed
            if kwargs.get("action") == "subscribeOffering":
                addr = Web3.to_checksum_address(kwargs["address"]).lower()
                old_amt, old_paid, _ = self.positions.get(addr, (0, 0, 0))
                # Test subscribes 50 tokens when succeeding
                added = 50 * E18
                self.positions[addr] = (old_amt + added, old_paid + 50 * 50_000_000, 1)
                self.identity_subscribed += added
            return "0x" + "99" * 32

        escrow = mock.Mock()
        escrow.address = "0x" + "ec" * 20
        escrow.functions.status.return_value.call.return_value = 1  # Active
        escrow.functions.sold.return_value.call.return_value = 150 * E18
        escrow.functions.investorCount.return_value.call.return_value = 1
        escrow.functions.isSettled.return_value.call.return_value = False
        escrow.functions.identitySubscribed.side_effect = _identity_subscribed
        escrow.functions.positionOf.side_effect = lambda _cid, w: SimpleNamespace(
            call=lambda: self.positions.get(Web3.to_checksum_address(w).lower(), (0, 0, 0))
        )
        escrow.functions.subscribe.return_value = "SUB_FN"
        escrow.functions.cancelSubscription.return_value = "CANCEL_FN"
        escrow.functions.claimRefund.return_value = "REFUND_FN"

        usdc = mock.Mock()
        usdc.functions.balanceOf.return_value.call.return_value = 1_000_000 * 10**6

        self.send_addr_tx = mock.Mock(side_effect=_send_addr_tx)
        patches = [
            mock.patch("app.services.offerings.available", return_value=True),
            mock.patch("app.services.offerings.escrow", return_value=escrow),
            mock.patch("app.services.offerings.sync", return_value=[]),
            mock.patch(
                "app.services.offerings.onchainid.status",
                return_value={"identity": IDENTITY_A, "verified": True, "tier": 1, "foreign": False, "country": 704},
            ),
            mock.patch(
                "app.services.offerings.onchainid.identity_of",
                side_effect=lambda w: self.chain_identities.get(Web3.to_checksum_address(w).lower()),
            ),
            mock.patch("app.api.offerings.contract", return_value=usdc),
            mock.patch("app.api.offerings.ensure_allowance"),
            mock.patch("app.api.offerings.check_otp"),
            mock.patch("app.api.offerings.send_address_tx", self.send_addr_tx),
            mock.patch("app.api.kyc.onchainid.available", return_value=True),
            mock.patch(
                "app.api.kyc.onchainid.identity_of",
                side_effect=lambda w: self.chain_identities.get(Web3.to_checksum_address(w).lower()),
            ),
            mock.patch(
                "app.api.kyc.onchainid.status",
                side_effect=lambda w: {
                    "identity": self.chain_identities.get(Web3.to_checksum_address(w).lower()),
                    "verified": True,
                    "tier": 1,
                    "foreign": False,
                    "country": 704,
                },
            ),
            mock.patch("app.api.kyc.onchainid.register_linked_wallet", return_value="0x" + "ab" * 32),
            mock.patch("app.api.kyc.onchainid.unlink_wallet", return_value="0x" + "cd" * 32),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def _link_and_approve_wallet2(self) -> int:
        self.as_user = INVESTOR
        ch = self.client.get(f"/kyc/me/linked-wallets/challenge?address={WALLET2}").json()
        sig = _sign_personal(ch["message"], WALLET2_PK)
        link_id = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": WALLET2, "signature": sig, "nonce": ch["nonce"]},
        ).json()["id"]
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r.status_code, 200, r.text)
        self.as_user = INVESTOR
        return link_id

    def test_tier_limit_aggregates_dynamically_and_unlinked_wallet_can_cancel_or_refund(self):
        link_id = self._link_and_approve_wallet2()

        # Eligibility reflects 150 already subscribed across identity (50 remaining out of 200)
        view = self.client.get("/offerings/10")
        self.assertEqual(view.status_code, 200, view.text)
        elig = view.json()["eligibility"]
        self.assertEqual(elig["identity_subscribed_tokens"], 150)
        self.assertEqual(elig["remaining_tokens"], 50)
        self.assertEqual(len(view.json()["linked_wallets"]), 2)

        # Unlinked wallet W3 is rejected (403)
        r_unlinked = self.client.post("/offerings/10/subscribe", json={"amount": "10", "wallet": WALLET3})
        self.assertEqual(r_unlinked.status_code, 403, r_unlinked.text)

        # Secondary wallet W2 cannot subscribe 60 tokens (150 + 60 > 200 tier1 limit) -> 400
        r_over = self.client.post("/offerings/10/subscribe", json={"amount": "60", "wallet": WALLET2})
        self.assertEqual(r_over.status_code, 400, r_over.text)
        self.send_addr_tx.assert_not_called()

        # Secondary wallet W2 subscribes remaining 50 tokens -> 200, mock updates positions[W2] & identity_subscribed=200
        r_ok = self.client.post("/offerings/10/subscribe", json={"amount": "50", "wallet": WALLET2})
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        self.assertEqual(self.send_addr_tx.call_args.kwargs["address"], WALLET2)

        # W1 now has 0 remaining (150 + 50 == 200)
        view_after = self.client.get("/offerings/10").json()
        self.assertEqual(view_after["eligibility"]["identity_subscribed_tokens"], 200)
        self.assertEqual(view_after["eligibility"]["remaining_tokens"], 0)
        self.assertEqual(len(view_after["positions_by_wallet"]), 2)

        # Unlink W2 -> W2 position MUST STILL count toward identity limit even if on-chain counter were 0
        self.as_user = COMPLIANCE
        self.client.post(f"/kyc/linked-wallets/{link_id}/unlink")
        self.as_user = INVESTOR
        self.identity_subscribed = 0
        r_over_w1 = self.client.post("/offerings/10/subscribe", json={"amount": "1"})
        self.assertEqual(r_over_w1.status_code, 400, r_over_w1.text)

        # Unlinked W2 CANNOT subscribe anymore (403)
        self.assertEqual(self.client.post("/offerings/10/subscribe", json={"amount": "1", "wallet": WALLET2}).status_code, 403)

        # Unlinked W2 CAN still cancel subscription & claim refund for its existing position
        r_cancel = self.client.post("/offerings/10/cancel-subscription", json={"wallet": WALLET2})
        self.assertEqual(r_cancel.status_code, 200, r_cancel.text)
        self.assertEqual(self.send_addr_tx.call_args.kwargs["address"], WALLET2)
        r_refund = self.client.post("/offerings/10/claim-refund", json={"wallet": WALLET2})
        self.assertEqual(r_refund.status_code, 200, r_refund.text)
        self.assertEqual(self.send_addr_tx.call_args.kwargs["address"], WALLET2)

    def test_identity_subscribed_rpc_error_fails_closed(self):
        self.identity_call_raises = RuntimeError("RPC timeout")
        r = self.client.post("/offerings/10/subscribe", json={"amount": "10"})
        self.assertIn(r.status_code, (400, 503), r.text)
        self.send_addr_tx.assert_not_called()

    def test_unlinked_wallet_reassigned_to_another_user_cannot_be_acted_on_or_pollute_limit(self):
        # User A links and approves W2, then Compliance unlinks W2
        link_id = self._link_and_approve_wallet2()
        self.as_user = COMPLIANCE
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/unlink").status_code, 200)

        # User B links and approves the same W2 under IDENTITY_B and subscribes 100 tokens on W2
        self.as_user = INVESTOR2
        ch_b = self.client.get(f"/kyc/me/linked-wallets/challenge?address={WALLET2}").json()
        sig_b = _sign_personal(ch_b["message"], WALLET2_PK)
        link_b = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": WALLET2, "signature": sig_b, "nonce": ch_b["nonce"]},
        ).json()["id"]
        self.as_user = COMPLIANCE
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_b}/approve").status_code, 200)
        self.chain_identities[WALLET2.lower()] = IDENTITY_B
        self.positions[WALLET2.lower()] = (100 * E18, 100 * 50_000_000, 1)

        # User A MUST NOT see W2 in positions_by_wallet, MUST NOT inherit User B's 100 tokens,
        # and MUST get 403 when trying to cancel or refund W2!
        self.as_user = INVESTOR
        view_a = self.client.get("/offerings/10").json()
        addrs_a = [p["address"].lower() for p in view_a["positions_by_wallet"]]
        self.assertNotIn(WALLET2.lower(), addrs_a)
        self.assertEqual(view_a["eligibility"]["identity_subscribed_tokens"], 150)
        self.assertEqual(view_a["eligibility"]["remaining_tokens"], 50)
        self.assertEqual(
            self.client.post("/offerings/10/cancel-subscription", json={"wallet": WALLET2}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/offerings/10/claim-refund", json={"wallet": WALLET2}).status_code,
            403,
        )
        self.send_addr_tx.assert_not_called()

    def test_unlinked_wallet_reassigned_then_unlinked_again_stays_isolated_from_prior_owner(self):
        # User A links and approves W2 -> Compliance unlinks W2 (row id=1, status='unlinked')
        link_a = self._link_and_approve_wallet2()
        self.as_user = COMPLIANCE
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_a}/unlink").status_code, 200)

        # User B links and approves W2 (row id=2), buys 100 tokens, then Compliance unlinks W2 from User B too
        self.as_user = INVESTOR2
        ch_b = self.client.get(f"/kyc/me/linked-wallets/challenge?address={WALLET2}").json()
        sig_b = _sign_personal(ch_b["message"], WALLET2_PK)
        link_b = self.client.post(
            "/kyc/me/linked-wallets",
            json={"address": WALLET2, "signature": sig_b, "nonce": ch_b["nonce"]},
        ).json()["id"]
        self.as_user = COMPLIANCE
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_b}/approve").status_code, 200)
        self.positions[WALLET2.lower()] = (100 * E18, 100 * 50_000_000, 1)
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_b}/unlink").status_code, 200)
        self.chain_identities.pop(WALLET2.lower(), None)

        # User A MUST NOT see W2, inherit User B's 100 tokens, or cancel/refund W2
        self.as_user = INVESTOR
        view_a = self.client.get("/offerings/10").json()
        addrs_a = [p["address"].lower() for p in view_a["positions_by_wallet"]]
        self.assertNotIn(WALLET2.lower(), addrs_a)
        self.assertEqual(view_a["eligibility"]["identity_subscribed_tokens"], 150)
        self.assertEqual(view_a["eligibility"]["remaining_tokens"], 50)
        self.assertEqual(
            self.client.post("/offerings/10/cancel-subscription", json={"wallet": WALLET2}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/offerings/10/claim-refund", json={"wallet": WALLET2}).status_code,
            403,
        )
        self.send_addr_tx.assert_not_called()

        # User B (the most recent owner of W2) STILL sees W2 and can cancel W2's old position
        self.as_user = INVESTOR2
        view_b = self.client.get("/offerings/10").json()
        addrs_b = [p["address"].lower() for p in view_b["positions_by_wallet"]]
        self.assertIn(WALLET2.lower(), addrs_b)
        r_cancel_b = self.client.post("/offerings/10/cancel-subscription", json={"wallet": WALLET2})
        self.assertEqual(r_cancel_b.status_code, 200, r_cancel_b.text)
        self.assertEqual(self.send_addr_tx.call_args.kwargs["address"], WALLET2)

    def test_unlinked_wallet_excluded_when_identity_of_rpc_fails(self):
        link_id = self._link_and_approve_wallet2()
        self.as_user = COMPLIANCE
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/unlink").status_code, 200)

        self.as_user = INVESTOR
        with mock.patch("app.api.offerings.onchainid.identity_of", side_effect=RuntimeError("RPC down")):
            r = self.client.post("/offerings/10/cancel-subscription", json={"wallet": WALLET2})
            self.assertEqual(r.status_code, 403, r.text)
        self.send_addr_tx.assert_not_called()


class Migration0017(unittest.TestCase):
    def test_upgrade_and_downgrade_on_a_scratch_db(self):
        import sqlalchemy as sa

        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            url = f"sqlite:///{d}/m.db"
            env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(backend)}
            run = lambda *a: subprocess.run(  # noqa: E731
                [sys.executable, "-m", "alembic", *a],
                cwd=backend, env=env, check=True, capture_output=True,
            )
            run("upgrade", "head")
            insp = sa_inspect(sa.create_engine(url))
            tables_up = set(insp.get_table_names())
            self.assertIn("linked_wallets", tables_up)
            self.assertIn("linked_wallet_challenges", tables_up)
            idx_names = {i["name"] for i in insp.get_indexes("linked_wallets")}
            self.assertIn("uq_linked_wallets_active_address", idx_names)

            run("downgrade", "0016")
            tables_down = set(sa_inspect(sa.create_engine(url)).get_table_names())
            self.assertNotIn("linked_wallets", tables_down)
            self.assertNotIn("linked_wallet_challenges", tables_down)


if __name__ == "__main__":
    unittest.main()
