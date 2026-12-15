"""TDD unit tests for Cụm 2 fixes (register/reject KYC sync, linked wallet collision,
post-rejection & renewal KYC onboarding, admin role sync, admin overview counts, P1-08 seed).
"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.models.db import (
    AssetDossier,
    Base,
    InvestorProfile,
    KycApplication,
    LinkedWallet,
    Notification,
    Offering,
    User,
    get_db,
)
from app.services.auth import get_current_user
from app.services.crypto import hash_password


class _Cum2Db(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        for uid, uname, role, addr in (
            (1, "admin", "admin", "0x" + "11" * 20),
            (2, "issuer", "issuer", "0x" + "22" * 20),
            (3, "compliance", "compliance", "0x" + "33" * 20),
            (4, "investorA", "investor", "0x" + "44" * 20),
        ):
            self.db.add(
                User(
                    id=uid,
                    username=uname,
                    display_name=uname,
                    role_label=role,
                    address=addr,
                    password_hash=hash_password("lab"),
                )
            )
        self.db.commit()

        from app.main import app

        self.app = app
        self.as_user = self.db.get(User, 4)

        def _db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: self.as_user
        self.client = TestClient(app)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def _as(self, uid: int):
        self.as_user = self.db.get(User, uid)


class AuthAndKycSyncTest(_Cum2Db):
    def _reg_body(self, username="newinv", **extra):
        return {
            "username": username,
            "password": "password123",
            "display_name": "New Investor",
            "email": f"{username}@example.com",
            "full_name": "Nguyễn Văn Mới",
            "cccd": "079200001234",
            **extra,
        }

    def test_register_creates_pending_profile_and_compliance_can_reject(self):
        res = self.client.post("/auth/register", json=self._reg_body())
        self.assertEqual(res.status_code, 200, res.text)
        uid = res.json()["user"]["id"]

        prof = self.db.query(InvestorProfile).filter(InvestorProfile.user_id == uid).one()
        self.assertEqual(prof.kyc_status, "pending")

        # Notification for compliance points to /dashboard/review
        notif = (
            self.db.query(Notification)
            .filter(Notification.user_id == 3)
            .order_by(Notification.id.desc())
            .first()
        )
        self.assertIsNotNone(notif)
        self.assertEqual(notif.link, "/dashboard/review")

        # Compliance rejects without 409 transition error
        kyc_app = self.db.query(KycApplication).filter(KycApplication.user_id == uid).one()
        self._as(3)
        rej = self.client.post(f"/kyc/{kyc_app.id}/reject", json={"reason": "Ảnh mờ", "reason_code": "BLUR"})
        self.assertEqual(rej.status_code, 200, rej.text)
        self.db.refresh(prof)
        self.assertEqual(prof.kyc_status, "rejected")
        self.assertEqual(prof.rejection_count, 1)

    def test_register_blocks_wallet_already_in_linked_wallets(self):
        acct = Account.create()
        self.db.add(
            LinkedWallet(
                user_id=4,
                address=acct.address,
                address_lower=acct.address.lower(),
                status="approved",
                label="Ví phụ",
                signature="0x1234",
                message="msg",
            )
        )
        self.db.commit()

        from app.api.auth import wallet_link_message

        msg = wallet_link_message("otherinv", acct.address)
        sig = Account.sign_message(encode_defunct(text=msg), acct.key).signature.hex()
        if not sig.startswith("0x"):
            sig = "0x" + sig

        res = self.client.post(
            "/auth/register",
            json=self._reg_body("otherinv", wallet_address=acct.address, wallet_signature=sig),
        )
        self.assertEqual(res.status_code, 409, res.text)

    def test_rejected_onboarding_returns_fresh_incomplete_steps_and_counts(self):
        self.db.add(
            InvestorProfile(
                user_id=4,
                kyc_status="rejected",
                tier=0,
                rejection_count=1,
            )
        )
        self.db.add(
            KycApplication(
                user_id=4,
                full_name="Nguyễn Văn A",
                id_number="••••••••1234",
                selfie_sha256="ab" * 32,
                selfie_enc="enc",
                ocr_extraction_id=9,
                questionnaire_json='{"experience":"beginner","risk_tolerance":"low","source_of_funds":"salary","annual_income":"<100m","professional":false,"understands_rwa_risks":true}',
                status="rejected",
            )
        )
        self.db.commit()

        with patch("app.api.kyc.onchainid.status", return_value={"verified": False, "tier": 0, "foreign": None, "country": None, "identity": None}):
            res = self.client.get("/kyc/me/onboarding")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["status"], "rejected")
        self.assertFalse(body["can_submit"])
        self.assertEqual(body["rejection_count"], 1)
        self.assertIsNone(body["locked_until"])
        for k in ("profile", "documents", "selfie", "questionnaire"):
            self.assertFalse(body["steps"][k]["done"], k)

    def test_expired_profile_can_renew_onboarding_even_if_legacy_registry_verified(self):
        self.db.add(
            InvestorProfile(
                user_id=4,
                kyc_status="expired",
                tier=0,
                kyc_expires_at=datetime.utcnow() - timedelta(days=1),
            )
        )
        self.db.commit()

        with patch("app.api.kyc._on_chain_verified", return_value=True):
            res = self.client.put(
                "/kyc/me/onboarding/profile",
                json={"full_name": "Nguyễn Văn A", "id_number": "079200001234"},
            )
        self.assertEqual(res.status_code, 200, res.text)


class AdminAndSeedTest(_Cum2Db):
    def test_admin_grant_and_revoke_onchain_role_updates_db_role_label(self):
        self._as(1)  # admin
        mock_contract = MagicMock()
        mock_contract.functions.DEFAULT_ADMIN_ROLE.return_value.call.return_value = b"\x00" * 32
        mock_contract.functions.ISSUER_ROLE.return_value.call.return_value = b"\x01" * 32
        mock_contract.functions.COMPLIANCE_ROLE.return_value.call.return_value = b"\x02" * 32

        # Grant issuer -> role_label becomes "issuer"
        state = {"has_issuer": False}

        def _has_role(role_id, _addr):
            m = MagicMock()
            m.call.return_value = state["has_issuer"] if role_id == b"\x01" * 32 else False
            return m

        mock_contract.functions.hasRole.side_effect = _has_role

        def _send_role_tx(**_kw):
            state["has_issuer"] = not state["has_issuer"]
            return "0x" + "ab" * 32

        with (
            patch("app.api.admin.contract", return_value=mock_contract),
            patch("app.api.admin._issuer_targets", return_value=[("AssetFactory", mock_contract)]),
            patch("app.api.admin._require_admin_eoa"),
            patch("app.api.admin.send_role_tx", side_effect=_send_role_tx),
        ):
            g = self.client.post("/admin/roles/grant", json={"user_id": 4, "role": "issuer"})
            self.assertEqual(g.status_code, 200, g.text)
            self.assertEqual(g.json()["role_label"], "issuer")
            u4 = self.db.get(User, 4)
            self.db.refresh(u4)
            self.assertEqual(u4.role_label, "issuer")

            r = self.client.post("/admin/roles/revoke", json={"user_id": 4, "role": "issuer"})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["role_label"], "investor")
            self.db.refresh(u4)
            self.assertEqual(u4.role_label, "investor")

    def test_admin_overview_counts_p0_offerings_and_listing_review_dossiers(self):
        self._as(1)
        d1 = AssetDossier(
            issuer_id=2,
            state="listing_review",
            title="Dossier chờ admin",
            subtype="apartment",
            address="HN",
            area_m2=70,
            certificate_no="CS 1",
            certificate_sha256="aa" * 32,
            max_supply_tokens=100,
        )
        d2 = AssetDossier(
            issuer_id=2,
            state="offering",
            title="Dossier đang mở bán",
            subtype="apartment",
            address="HN",
            area_m2=80,
            certificate_no="CS 2",
            certificate_sha256="bb" * 32,
            max_supply_tokens=100,
        )
        self.db.add_all([d1, d2])
        self.db.flush()
        self.db.add(
            Offering(
                dossier_id=d2.id,
                state="open",
                price_raw="50000000",
                soft_cap_tokens=10,
                hard_cap_tokens=100,
                opens_at=datetime.utcnow() - timedelta(hours=1),
                closes_at=datetime.utcnow() + timedelta(days=5),
            )
        )
        self.db.commit()

        with patch("app.api.admin.get_web3", side_effect=RuntimeError("offline")):
            res = self.client.get("/admin/overview")
        self.assertEqual(res.status_code, 200, res.text)
        counts = res.json()["counts"]
        self.assertEqual(counts["open_sales"], 1)
        self.assertEqual(counts["pending_listing_review"], 1)

    def test_seed_creates_all_eight_lab_roles(self):
        import seed

        settings = Settings(lab_mode=True)
        # Ensure defaults populated
        from app.core.config import LAB_DEFAULTS
        for k, v in LAB_DEFAULTS.items():
            if not getattr(settings, k, None):
                setattr(settings, k, v)

        created, updated = seed.seed_lab_users(self.db, settings, "lab")
        self.assertGreaterEqual(created + updated, 8)
        rows = {u.username: u for u in self.db.query(User).all()}
        for uname, role in (
            ("admin", "admin"),
            ("issuer", "issuer"),
            ("compliance", "compliance"),
            ("investorA", "investor"),
            ("investorB", "investor"),
            ("appraiser", "appraiser"),
            ("property_manager", "property_manager"),
            ("auditor", "auditor"),
        ):
            self.assertIn(uname, rows)
            self.assertEqual(rows[uname].role_label, role)
        # No duplicate wallet addresses across the 8 seeded accounts
        addrs = [rows[u].address.lower() for u in rows]
        self.assertEqual(len(addrs), len(set(addrs)))
