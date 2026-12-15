"""P1-04: KYC onboarding wizard — selfie, questionnaire, step progress, claims summary.

Legacy POST /kyc/submit (name + id only) stays valid for existing tests. The wizard path
requires all five steps before pending; compliance sees selfie + questionnaire.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import Base, InvestorProfile, KycApplication, OcrExtraction, User, get_db

COMPLIANCE = SimpleNamespace(
    id=3, role_label="compliance", address="0x" + "33" * 20, username="compliance",
    display_name="Compliance", email=None,
)
INVESTOR = SimpleNamespace(
    id=4, role_label="investor", address="0x" + "44" * 20, username="inv",
    display_name="Inv", email=None,
)

SELFIE_BYTES = b"\xff\xd8\xfffake-jpeg-selfie"
QUESTIONNAIRE = {
    "experience": "beginner",
    "risk_tolerance": "medium",
    "source_of_funds": "salary",
    "annual_income": "100-500m",
    "professional": False,
    "understands_rwa_risks": True,
}


class KycOnboardingApi(unittest.TestCase):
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
        self.issue = mock.Mock(return_value={"identity": "0x" + "1d" * 20, "tx_hashes": ["0x" + "aa" * 32]})
        patches = [
            mock.patch("app.api.kyc._on_chain_verified", side_effect=lambda a: self.verified),
            mock.patch("app.api.kyc._on_chain_foreign", return_value=False),
            mock.patch("app.api.kyc._whitelist_address", return_value="0x" + "ee" * 32),
            mock.patch("app.api.kyc.send_role_tx", return_value="0x" + "dd" * 32),
            mock.patch("app.api.kyc.contract"),
            mock.patch("app.api.kyc.onchainid.issue_claims", self.issue),
            mock.patch("app.api.kyc.onchainid.revoke_claims", return_value=[]),
            mock.patch("app.api.kyc.onchainid.update_residency", return_value=[]),
            mock.patch("app.api.kyc.onchainid.status", return_value={
                "identity": None, "verified": False, "tier": 0, "foreign": None, "country": None,
            }),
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

    def add_ocr(self) -> int:
        db = self.Session()
        row = OcrExtraction(
            kind="cccd",
            user_id=INVESTOR.id,
            image_sha256="ab" * 32,
            extracted_json="{}",
            confidence=90.0,
            engine="test",
            status="pending",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        oid = row.id
        db.close()
        return oid

    def fill_wizard(self, *, skip: str | None = None) -> None:
        if skip != "profile":
            r = self.client.put(
                "/kyc/me/onboarding/profile",
                json={"full_name": "Nguyễn Văn A", "id_number": "079200001234"},
            )
            self.assertEqual(r.status_code, 200, r.text)
        if skip != "documents":
            oid = self.add_ocr()
            r = self.client.put("/kyc/me/onboarding/documents", json={"ocr_extraction_id": oid})
            self.assertEqual(r.status_code, 200, r.text)
        if skip != "selfie":
            r = self.client.post(
                "/kyc/me/onboarding/selfie",
                files={"file": ("selfie.jpg", SELFIE_BYTES, "image/jpeg")},
            )
            self.assertEqual(r.status_code, 200, r.text)
        if skip != "questionnaire":
            r = self.client.put("/kyc/me/onboarding/questionnaire", json={"answers": QUESTIONNAIRE})
            self.assertEqual(r.status_code, 200, r.text)

    def test_onboarding_starts_incomplete(self):
        r = self.client.get("/kyc/me/onboarding")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertFalse(body["can_submit"])
        for key in ("profile", "documents", "selfie", "questionnaire"):
            self.assertFalse(body["steps"][key]["done"], key)
        self.assertTrue(body["steps"]["wallet"]["done"])
        self.assertEqual(body["steps"]["wallet"]["address"].lower(), INVESTOR.address.lower())
        self.assertIn("claims", body)
        self.assertIn("kyc", body["claims"])
        self.assertIn("tier", body["claims"])
        self.assertIn("residency", body["claims"])
        self.assertIn("expires_at", body["claims"])

    def test_submit_onboarding_requires_all_steps(self):
        self.fill_wizard(skip="selfie")
        r = self.client.post("/kyc/me/onboarding/submit")
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("selfie", r.json()["detail"].lower())

    def test_full_wizard_submit_moves_to_pending(self):
        self.fill_wizard()
        prog = self.client.get("/kyc/me/onboarding").json()
        self.assertTrue(prog["can_submit"])
        r = self.client.post("/kyc/me/onboarding/submit")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "pending")
        self.assertEqual(self.profile().kyc_status, "pending")
        db = self.Session()
        app = db.query(KycApplication).filter(KycApplication.id == r.json()["id"]).one()
        self.assertEqual(app.status, "pending")
        self.assertEqual(app.selfie_sha256, hashlib.sha256(SELFIE_BYTES).hexdigest())
        self.assertTrue(app.selfie_enc)
        answers = json.loads(app.questionnaire_json or "{}")
        self.assertEqual(answers["experience"], "beginner")
        self.assertTrue(app.ocr_extraction_id)
        db.close()

    def test_selfie_hash_returned_on_upload(self):
        self.client.put(
            "/kyc/me/onboarding/profile",
            json={"full_name": "Nguyễn Văn A", "id_number": "079200001234"},
        )
        r = self.client.post(
            "/kyc/me/onboarding/selfie",
            files={"file": ("selfie.jpg", SELFIE_BYTES, "image/jpeg")},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["selfie_sha256"], hashlib.sha256(SELFIE_BYTES).hexdigest())

    def test_compliance_pending_includes_selfie_and_questionnaire(self):
        self.fill_wizard()
        kid = self.client.post("/kyc/me/onboarding/submit").json()["id"]
        self.as_user = COMPLIANCE
        r = self.client.get("/kyc/pending")
        self.assertEqual(r.status_code, 200, r.text)
        row = next(x for x in r.json() if x["id"] == kid)
        self.assertTrue(row["selfie_sha256"])
        self.assertTrue(row["has_selfie"])
        self.assertEqual(row["questionnaire"]["experience"], "beginner")
        self.assertFalse(row["questionnaire"]["professional"])

    def test_compliance_can_fetch_selfie_bytes(self):
        self.fill_wizard()
        kid = self.client.post("/kyc/me/onboarding/submit").json()["id"]
        self.as_user = COMPLIANCE
        r = self.client.get(f"/kyc/{kid}/selfie")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.content, SELFIE_BYTES)
        self.assertEqual(r.headers.get("content-type"), "image/jpeg")
        self.assertEqual(r.headers.get("x-content-type-options"), "nosniff")

    def test_rejects_svg_selfie_even_if_image_mime(self):
        self.client.put(
            "/kyc/me/onboarding/profile",
            json={"full_name": "Nguyễn Văn A", "id_number": "079200001234"},
        )
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        r = self.client.post(
            "/kyc/me/onboarding/selfie",
            files={"file": ("x.svg", svg, "image/svg+xml")},
        )
        self.assertEqual(r.status_code, 400, r.text)

    def test_rejects_empty_questionnaire_strings(self):
        self.client.put(
            "/kyc/me/onboarding/profile",
            json={"full_name": "Nguyễn Văn A", "id_number": "079200001234"},
        )
        bad = {**QUESTIONNAIRE, "experience": "   "}
        r = self.client.put("/kyc/me/onboarding/questionnaire", json={"answers": bad})
        self.assertEqual(r.status_code, 400, r.text)

    def test_cannot_edit_onboarding_while_pending(self):
        self.fill_wizard()
        self.client.post("/kyc/me/onboarding/submit")
        r = self.client.put(
            "/kyc/me/onboarding/documents",
            json={"ocr_extraction_id": self.add_ocr()},
        )
        self.assertEqual(r.status_code, 409, r.text)
        r2 = self.client.post(
            "/kyc/me/onboarding/selfie",
            files={"file": ("selfie.jpg", SELFIE_BYTES, "image/jpeg")},
        )
        self.assertEqual(r2.status_code, 409, r2.text)
        prog = self.client.get("/kyc/me/onboarding").json()
        self.assertEqual(prog["status"], "pending")
        self.assertIsNone(prog["draft_id"])

    def test_approve_with_tier_still_works_after_onboarding(self):
        self.fill_wizard()
        kid = self.client.post("/kyc/me/onboarding/submit").json()["id"]
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/{kid}/approve?tier=2&foreign=false")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["tier"], 2)
        p = self.profile()
        self.assertEqual((p.kyc_status, p.tier), ("approved", 2))

    def test_claims_surface_after_approval(self):
        self.fill_wizard()
        kid = self.client.post("/kyc/me/onboarding/submit").json()["id"]
        self.as_user = COMPLIANCE
        self.client.post(f"/kyc/{kid}/approve?tier=1")
        self.as_user = INVESTOR
        r = self.client.get("/kyc/me/onboarding")
        self.assertEqual(r.status_code, 200, r.text)
        claims = r.json()["claims"]
        self.assertEqual(claims["tier"], 1)
        self.assertEqual(claims["residency"], 704)
        self.assertTrue(claims["expires_at"])
        self.assertEqual(claims["kyc_status"], "approved")


if __name__ == "__main__":
    unittest.main()
