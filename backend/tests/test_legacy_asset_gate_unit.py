"""P1-01: outside LAB_MODE, legacy create/tokenize asset APIs are admin-only;
issuers must use the dossier workflow. In LAB_MODE the old issuer-only paths still work."""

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

TOKEN_ADDR = "0x" + "ab" * 20
TX_HASH = "0x" + "ef" * 32
ROLE_DENIED = "Vai trò của bạn không được phép thao tác này"


def _fake_tokenize(row, issuer, db):
    """Isolate unit tests from IPFS/RPC; still mutates the row like the real helper."""
    row.token_address = TOKEN_ADDR
    row.metadata_uri = "ipfs://bafy-gate"
    row.metadata_cid = "bafy-gate"
    row.metadata_sha256 = "0x" + "cd" * 32
    row.create_tx_hash = TX_HASH
    row.status = "tokenized"
    return {"tx_hash": TX_HASH, "valuation_tx_hash": None}


class LegacyAssetGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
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
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def as_user(self, name: str):
        uid = self.users[name]

        def _me():
            s = self.Session()
            try:
                yield s.get(User, uid)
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
        self.assertIsInstance(detail, dict)
        self.assertEqual(detail["code"], "use_dossier_flow")
        self.assertIn("/workflow/dossiers", detail["message"])

    def _assert_role_denied(self, response):
        self.assertEqual(response.status_code, 403, response.text)
        detail = response.json()["detail"]
        self.assertEqual(detail, ROLE_DENIED)

    def _post_all_three(self, draft_id: int):
        return (
            self.client.post("/assets", json=DRAFT_BODY),
            self.client.post("/assets/drafts", json=DRAFT_BODY),
            self.client.post(f"/assets/{draft_id}/tokenize"),
        )

    def test_issuer_blocked_outside_lab_on_all_three(self):
        self.as_user("issuer")
        draft_id = self._seed_draft("issuer")
        with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=False)):
            for r in self._post_all_three(draft_id):
                self._assert_use_dossier_flow(r)

    def test_admin_allowed_outside_lab_on_all_three(self):
        self.as_user("admin")
        draft_id = self._seed_draft("admin")
        with (
            patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=False)),
            patch("app.api.assets._tokenize", side_effect=_fake_tokenize) as tok,
        ):
            r_create, r_draft, r_tok = self._post_all_three(draft_id)

            self.assertEqual(r_draft.status_code, 200, r_draft.text)
            self.assertEqual(r_draft.json()["status"], "draft")
            self.assertIsNone(r_draft.json()["token_address"])

            self.assertEqual(r_create.status_code, 200, r_create.text)
            self.assertEqual(r_create.json()["token_address"], TOKEN_ADDR)
            self.assertEqual(r_create.json()["tx_hash"], TX_HASH)

            self.assertEqual(r_tok.status_code, 200, r_tok.text)
            self.assertEqual(r_tok.json()["token_address"], TOKEN_ADDR)
            self.assertEqual(r_tok.json()["status"], "tokenized")

            self.assertEqual(tok.call_count, 2)

    def test_issuer_allowed_in_lab_mode_on_all_three(self):
        self.as_user("issuer")
        draft_id = self._seed_draft("issuer")
        with (
            patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=True)),
            patch("app.api.assets._tokenize", side_effect=_fake_tokenize) as tok,
        ):
            r_create, r_draft, r_tok = self._post_all_three(draft_id)

            self.assertEqual(r_draft.status_code, 200, r_draft.text)
            self.assertEqual(r_draft.json()["status"], "draft")
            self.assertIsNone(r_draft.json()["token_address"])

            self.assertEqual(r_create.status_code, 200, r_create.text)
            self.assertEqual(r_create.json()["token_address"], TOKEN_ADDR)

            self.assertEqual(r_tok.status_code, 200, r_tok.text)
            self.assertEqual(r_tok.json()["status"], "tokenized")
            self.assertEqual(tok.call_count, 2)

    def test_admin_still_refused_in_lab_mode(self):
        """Lab keeps the pre-P1 issuer-only gate so existing role-separation tests stay valid."""
        self.as_user("admin")
        draft_id = self._seed_draft("admin")
        with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=True)):
            for r in self._post_all_three(draft_id):
                self._assert_role_denied(r)

    def test_investor_refused_in_both_modes(self):
        self.as_user("investor")
        draft_id = self._seed_draft("issuer")
        for lab_mode in (False, True):
            with self.subTest(lab_mode=lab_mode):
                with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=lab_mode)):
                    for r in self._post_all_three(draft_id):
                        self._assert_role_denied(r)
