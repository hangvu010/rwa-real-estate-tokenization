"""P1-01: outside LAB_MODE, legacy create/tokenize asset APIs are admin-only;
issuers must use the dossier workflow. In LAB_MODE the old paths still work."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import Base, RealEstate, User, get_db
from app.services.auth import get_current_user

DRAFT_BODY = {
    "title": "Căn hộ gate",
    "subtype": "apartment",
    "location": "Q1, TP.HCM",
    "symbol": "GATE",
}


class LegacyAssetGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        self.db = self.Session()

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
            [("admin", "admin"), ("issuer", "issuer"), ("investor", "investor")]
        ):
            u = User(username=name, display_name=name, role_label=role, address="0x" + f"{i + 1:040x}")
            self.db.add(u)
            self.db.commit()
            self.users[name] = u.id

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()
        os.unlink(self.tmp.name)

    def as_user(self, name: str):
        uid = self.users[name]

        def _me():
            s = self.Session()
            try:
                return s.get(User, uid)
            finally:
                s.close()

        app.dependency_overrides[get_current_user] = _me

    def _seed_draft(self, owner: str = "issuer") -> int:
        row = RealEstate(
            title="Nháp gate",
            subtype="apartment",
            location="Q1",
            symbol="NHAP",
            issuer_id=self.users[owner],
            status="draft",
        )
        self.db.add(row)
        self.db.commit()
        return row.id

    def _assert_use_dossier_flow(self, response):
        self.assertEqual(response.status_code, 403, response.text)
        detail = response.json()["detail"]
        self.assertEqual(detail["code"], "use_dossier_flow")
        self.assertIn("/workflow/dossiers", detail["message"])

    def _assert_not_use_dossier_flow(self, response):
        detail = response.json().get("detail") if response.headers.get("content-type", "").startswith("application/json") else None
        code = detail.get("code") if isinstance(detail, dict) else None
        self.assertNotEqual(code, "use_dossier_flow", response.text)

    def test_issuer_blocked_outside_lab_on_all_three(self):
        self.as_user("issuer")
        draft_id = self._seed_draft("issuer")
        with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=False)):
            self._assert_use_dossier_flow(self.client.post("/assets", json=DRAFT_BODY))
            self._assert_use_dossier_flow(self.client.post("/assets/drafts", json=DRAFT_BODY))
            self._assert_use_dossier_flow(self.client.post(f"/assets/{draft_id}/tokenize"))

    def test_admin_not_blocked_outside_lab(self):
        self.as_user("admin")
        draft_id = self._seed_draft("admin")
        with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=False)):
            r_draft = self.client.post("/assets/drafts", json=DRAFT_BODY)
            self._assert_not_use_dossier_flow(r_draft)
            self.assertEqual(r_draft.status_code, 200, r_draft.text)

            # create/tokenize may fail later (no chain); must not be refused for use_dossier_flow
            r_create = self.client.post("/assets", json=DRAFT_BODY)
            self._assert_not_use_dossier_flow(r_create)

            r_tok = self.client.post(f"/assets/{draft_id}/tokenize")
            self._assert_not_use_dossier_flow(r_tok)

    def test_issuer_allowed_in_lab_mode(self):
        self.as_user("issuer")
        with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=True)):
            r = self.client.post("/assets/drafts", json=DRAFT_BODY)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["status"], "draft")
            self.assertIsNone(r.json()["token_address"])
