"""P1-03: issuer dossier wizard — 7 data-collection steps, documents before tokenize, completeness.

State-machine edges stay in workflow.py; this module covers the extra fields, dossier documents
(photos + inspection), appraisals, terms draft, and the completeness / ready-to-submit API.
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

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from app.models.db import AssetDossier, Base, User, get_db
from app.services import workflow as wf
from app.services.auth import get_current_user

NOW = datetime(2026, 12, 8, 3, 0, 0)
ISSUER = SimpleNamespace(id=2, role_label="issuer")
COMPLIANCE = SimpleNamespace(id=3, role_label="compliance")
ADMIN = SimpleNamespace(id=1, role_label="admin")
SHA = "ab" * 32


class WizardDb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        for u in (ADMIN, ISSUER, COMPLIANCE):
            self.db.add(User(id=u.id, username=f"u{u.id}", display_name=f"U{u.id}", role_label=u.role_label,
                             address="0x" + f"{u.id:02d}" * 20))
        self.db.commit()

        from app.main import app
        self.app = app
        self.as_user = ISSUER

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

    def _create(self, **extra) -> int:
        body = {
            "title": "Căn hộ Lam Sơn 12A",
            "subtype": "apartment",
            "address": "12 Lam Sơn, Q1, TP.HCM",
            "area_m2": 84,
            "certificate_no": "CS 01234",
            "certificate_sha256": SHA,
            "max_supply_tokens": 3360,
            **extra,
        }
        r = self.client.post("/workflow/dossiers", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]


class SaveNewFields(WizardDb):
    def test_patch_stores_basic_info_gcn_and_terms_draft(self):
        did = self._create()
        r = self.client.patch(f"/workflow/dossiers/{did}", json={
            "province": "TP. Hồ Chí Minh",
            "commune": "Phường Bến Nghé",
            "lat": 10.7769,
            "lng": 106.7009,
            "land_area_m2": 50.5,
            "floor_area_m2": 84.0,
            "year_built": 2018,
            "floors": 25,
            "condition": "đang cho thuê",
            "certificate_issue_no": "CT 7788",
            "parcel_no": "thửa 12",
            "map_sheet": "12",
            "land_purpose": "ở tại đô thị",
            "land_term": "lâu dài",
            "ownership_form": "sở hữu riêng",
            "owner_name": "Công ty TNHH ABC",
            "owner_legal": {
                "id_card": True,
                "co_owner_consent": True,
                "no_dispute": True,
                "no_seizure": True,
                "mortgage_cleared": True,
                "planning_ok": True,
                "building_permit": True,
                "lease_contract": False,
            },
            "expected_yield_bps": 850,
            "ai_valuation_raw": str(160_000 * 10**6),
            "terms_draft": {
                "price_raw": "50000000",
                "soft_cap_tokens": 1600,
                "hard_cap_tokens": 2688,
                "min_purchase_tokens": 1,
                "tier1_max_tokens": 200,
                "tier2_max_tokens": 2000,
                "opens_at": (NOW + timedelta(days=16)).isoformat() + "Z",
                "closes_at": (NOW + timedelta(days=30)).isoformat() + "Z",
                "foreign_only": False,
                "fee_bps": 150,
                "retained_tokens": 672,
                "retained_lockup_days": 365,
                "max_per_investor": 500,
            },
        })
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["province"], "TP. Hồ Chí Minh")
        self.assertEqual(body["year_built"], 2018)
        self.assertEqual(body["owner_name"], "Công ty TNHH ABC")
        self.assertEqual(body["terms_draft"]["price_raw"], "50000000")
        self.assertFalse(body["terms_draft"]["foreign_only"])
        self.assertEqual(body["expected_yield_bps"], 850)

    def test_spv_extra_fields(self):
        did = self._create()
        r = self.client.put(f"/workflow/dossiers/{did}/spv", json={
            "name": "Lam Son SPV",
            "enterprise_code": "0312345678",
            "registered_address": "Q1",
            "charter_sha256": SHA,
            "wallet_address": "0x" + "22" * 20,
            "charter_capital_raw": str(10_000_000_000),
            "representative_name": "Nguyễn Văn A",
            "transfer_contract_sha256": "cd" * 32,
            "spv_certificate_sha256": "ef" * 32,
        })
        self.assertEqual(r.status_code, 200, r.text)
        spv = r.json()["spv"]
        self.assertEqual(spv["representative_name"], "Nguyễn Văn A")
        self.assertEqual(spv["charter_capital_raw"], str(10_000_000_000))
        self.assertEqual(spv["transfer_contract_sha256"], "cd" * 32)


class DocumentsAndPhotos(WizardDb):
    def test_register_photos_and_inspection_counts(self):
        did = self._create()
        for i in range(6):
            r = self.client.post(f"/workflow/dossiers/{did}/documents", json={
                "kind": "photo",
                "filename": f"photo-{i}.jpg",
                "sha256": f"{i:02x}" * 32,
                "content_type": "image/jpeg",
                "size_bytes": 1000 + i,
            })
            self.assertEqual(r.status_code, 201, r.text)
        r = self.client.post(f"/workflow/dossiers/{did}/documents", json={
            "kind": "inspection",
            "filename": "kiem-dinh.pdf",
            "sha256": "11" * 32,
            "content_type": "application/pdf",
            "size_bytes": 4096,
        })
        self.assertEqual(r.status_code, 201, r.text)
        docs = self.client.get(f"/workflow/dossiers/{did}/documents").json()
        self.assertEqual(sum(1 for d in docs if d["kind"] == "photo"), 6)
        self.assertEqual(sum(1 for d in docs if d["kind"] == "inspection"), 1)

    def test_fewer_than_six_photos_is_incomplete(self):
        did = self._create()
        for i in range(5):
            self.client.post(f"/workflow/dossiers/{did}/documents", json={
                "kind": "photo", "filename": f"p{i}.jpg", "sha256": f"{i+1:02x}" * 32,
            })
        self.client.post(f"/workflow/dossiers/{did}/documents", json={
            "kind": "inspection", "filename": "kd.pdf", "sha256": "aa" * 32,
        })
        c = self.client.get(f"/workflow/dossiers/{did}/completeness").json()
        step4 = next(s for s in c["steps"] if s["key"] == "photos")
        self.assertFalse(step4["ok"])
        self.assertIn("photos.min_6", c["missing"])

    def test_multipart_upload_falls_back_to_local_cid_when_ipfs_fails(self):
        did = self._create()
        from unittest.mock import patch
        with patch("app.services.ipfs.add_bytes", side_effect=RuntimeError("ipfs down")):
            r = self.client.post(
                f"/workflow/dossiers/{did}/documents/upload",
                data={"kind": "photo"},
                files={"file": ("out.jpg", b"fake-image-bytes", "image/jpeg")},
            )
        self.assertEqual(r.status_code, 201, r.text)
        body = r.json()
        self.assertEqual(body["kind"], "photo")
        self.assertTrue(body["cid"].startswith("local-"), body["cid"])
        self.assertEqual(len(body["sha256"]), 64)


class Appraisals(WizardDb):
    def test_needs_two_appraisals(self):
        did = self._create()
        r = self.client.put(f"/workflow/dossiers/{did}/appraisals", json={
            "appraisals": [
                {"appraiser": "TDV One", "value_raw": str(170_000 * 10**6),
                 "report_sha256": "a1" * 32, "valid_until": (NOW + timedelta(days=60)).isoformat() + "Z",
                 "signature": "0x" + "11" * 65},
            ],
        })
        self.assertEqual(r.status_code, 200, r.text)
        c = self.client.get(f"/workflow/dossiers/{did}/completeness").json()
        self.assertIn("appraisals.min_2", c["missing"])
        r = self.client.put(f"/workflow/dossiers/{did}/appraisals", json={
            "appraisals": [
                {"appraiser": "TDV One", "value_raw": str(170_000 * 10**6),
                 "report_sha256": "a1" * 32, "valid_until": (NOW + timedelta(days=60)).isoformat() + "Z",
                 "signature": "0x" + "11" * 65},
                {"appraiser": "TDV Two", "value_raw": str(165_000 * 10**6),
                 "report_sha256": "a2" * 32, "valid_until": (NOW + timedelta(days=60)).isoformat() + "Z",
                 "signature": "0x" + "22" * 65},
            ],
        })
        self.assertEqual(r.status_code, 200, r.text)
        c = self.client.get(f"/workflow/dossiers/{did}/completeness").json()
        self.assertNotIn("appraisals.min_2", c["missing"])


class CompletenessAndSubmitGate(WizardDb):
    def _fill_minimum_wizard(self, did: int):
        self.client.patch(f"/workflow/dossiers/{did}", json={
            "province": "TP.HCM", "commune": "Bến Nghé", "condition": "tốt",
            "year_built": 2018, "floors": 20, "land_area_m2": 50, "floor_area_m2": 84,
            "certificate_issue_no": "CT1", "parcel_no": "12", "map_sheet": "1",
            "land_purpose": "ở", "land_term": "lâu dài", "ownership_form": "riêng",
            "owner_name": "Nguyễn A",
            "owner_legal": {
                "id_card": True, "co_owner_consent": True, "no_dispute": True,
                "no_seizure": True, "mortgage_cleared": True, "planning_ok": True,
                "building_permit": True, "lease_contract": False,  # optional
            },
            "expected_yield_bps": 800,
            "terms_draft": {
                "price_raw": "50000000", "soft_cap_tokens": 100, "hard_cap_tokens": 1000,
                "min_purchase_tokens": 1, "tier1_max_tokens": 50, "tier2_max_tokens": 200,
                "opens_at": (NOW + timedelta(days=16)).isoformat() + "Z",
                "closes_at": (NOW + timedelta(days=30)).isoformat() + "Z",
                "foreign_only": False, "fee_bps": 100, "retained_tokens": 0,
                "retained_lockup_days": 0, "max_per_investor": 100,
            },
        })
        self.client.put(f"/workflow/dossiers/{did}/spv", json={
            "name": "SPV X", "enterprise_code": "031", "charter_capital_raw": "1000",
            "representative_name": "A", "transfer_contract_sha256": "bb" * 32,
            "spv_certificate_sha256": "cc" * 32, "charter_sha256": SHA,
        })
        for i in range(6):
            self.client.post(f"/workflow/dossiers/{did}/documents", json={
                "kind": "photo", "filename": f"p{i}.jpg", "sha256": f"{i+3:02x}" * 32,
            })
        self.client.post(f"/workflow/dossiers/{did}/documents", json={
            "kind": "inspection", "filename": "kd.pdf", "sha256": "dd" * 32,
        })
        self.client.put(f"/workflow/dossiers/{did}/appraisals", json={
            "appraisals": [
                {"appraiser": "A", "value_raw": "100000000000", "report_sha256": "e1" * 32,
                 "valid_until": (NOW + timedelta(days=30)).isoformat() + "Z", "signature": "0x" + "33" * 65},
                {"appraiser": "B", "value_raw": "99000000000", "report_sha256": "e2" * 32,
                 "valid_until": (NOW + timedelta(days=30)).isoformat() + "Z", "signature": "0x" + "44" * 65},
            ],
        })

    def test_defaults_price_50_musdc_and_nq05_off(self):
        did = self._create()
        c = self.client.get(f"/workflow/dossiers/{did}/completeness").json()
        self.assertEqual(c["price_raw"], "50000000")
        self.assertFalse(c["foreign_only"])

    def test_incomplete_dossier_is_not_ready_and_submit_is_blocked(self):
        did = self._create()
        self.client.put(f"/workflow/dossiers/{did}/spv", json={"name": "SPV", "enterprise_code": "1"})
        c = self.client.get(f"/workflow/dossiers/{did}/completeness").json()
        self.assertFalse(c["ready_to_submit"])
        self.assertFalse(c["complete"])
        self.assertTrue(len(c["missing"]) > 0)
        # Wizard-aware submit gate (does not change the P0 machine edges themselves).
        r = self.client.post(f"/workflow/dossiers/{did}/transitions", json={"to": "submitted", "wizard": True})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()["detail"]["code"], "wizard_incomplete")
        self.assertTrue(r.json()["detail"]["missing"])

    def test_complete_wizard_is_ready_and_can_submit(self):
        did = self._create()
        self._fill_minimum_wizard(did)
        c = self.client.get(f"/workflow/dossiers/{did}/completeness").json()
        self.assertTrue(c["complete"], c["missing"])
        self.assertTrue(c["ready_to_submit"])
        self.assertEqual(c["price_raw"], "50000000")
        self.assertFalse(c["foreign_only"])
        for step in c["steps"]:
            self.assertTrue(step["ok"], step)
        r = self.client.post(f"/workflow/dossiers/{did}/transitions", json={"to": "submitted", "wizard": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "submitted")

    def test_legacy_submit_without_wizard_flag_still_uses_p0_guard_only(self):
        """Existing clients / tests omit wizard=true; P0 completeness (title…SPV) still applies."""
        did = self._create()
        self.client.put(f"/workflow/dossiers/{did}/spv", json={"name": "SPV", "enterprise_code": "1"})
        r = self.client.post(f"/workflow/dossiers/{did}/transitions", json={"to": "submitted"})
        self.assertEqual(r.status_code, 200, r.text)


class Migration0015(unittest.TestCase):
    def test_upgrade_and_downgrade(self):
        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            url = f"sqlite:///{d}/m.db"
            env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(backend)}
            run = lambda *a: subprocess.run(  # noqa: E731
                [sys.executable, "-m", "alembic", *a], cwd=backend, env=env, check=True, capture_output=True,
            )
            run("upgrade", "head")
            tables = set(inspect(create_engine(url)).get_table_names())
            self.assertIn("dossier_documents", tables)
            cols = {c["name"] for c in inspect(create_engine(url)).get_columns("asset_dossiers")}
            self.assertTrue({"province", "terms_draft", "appraisals_json", "owner_legal"} <= cols)
            run("downgrade", "0014")
            tables = set(inspect(create_engine(url)).get_table_names())
            self.assertNotIn("dossier_documents", tables)


class WizardHelpers(unittest.TestCase):
    def test_wizard_missing_lists_step_keys(self):
        d = AssetDossier(
            id=1, issuer_id=2, title="X", subtype="apartment", address="a", area_m2=10,
            certificate_no="1", certificate_sha256=SHA, max_supply_tokens=100,
        )
        d.spv = None
        d.documents = []
        d.appraisals_json = []
        d.owner_legal = {}
        d.terms_draft = {}
        missing = wf.wizard_missing(d)
        self.assertIn("spv", missing)
        self.assertIn("photos.min_6", missing)
        self.assertIn("inspection", missing)
        self.assertIn("appraisals.min_2", missing)
        self.assertIn("terms_draft", missing)

    def test_lease_contract_is_optional_for_completeness(self):
        d = SimpleNamespace(
            title="X", subtype="apartment", address="a", area_m2=10,
            province="HCM", commune="1", condition="tốt", year_built=2018, floors=10,
            certificate_no="1", certificate_sha256=SHA, certificate_issue_no="CT",
            parcel_no="1", map_sheet="1", land_purpose="ở", land_term="lâu dài",
            ownership_form="riêng", owner_name="A", max_supply_tokens=100,
            owner_legal={
                "id_card": True, "co_owner_consent": True, "no_dispute": True,
                "no_seizure": True, "mortgage_cleared": True, "planning_ok": True,
                "building_permit": True, "lease_contract": False,
            },
            appraisals_json=[
                {"appraiser": "A", "value_raw": "1", "report_sha256": "a1" * 32, "signature": "s"},
                {"appraiser": "B", "value_raw": "1", "report_sha256": "a2" * 32, "signature": "s"},
            ],
            terms_draft={"price_raw": "50000000", "soft_cap_tokens": 1, "hard_cap_tokens": 2},
            spv=SimpleNamespace(
                name="SPV", enterprise_code="1", charter_capital_raw="1",
                representative_name="A", transfer_contract_sha256="bb" * 32,
                spv_certificate_sha256="cc" * 32,
            ),
            documents=[SimpleNamespace(kind="photo") for _ in range(6)]
            + [SimpleNamespace(kind="inspection")],
        )
        missing = wf.wizard_missing(d)
        self.assertNotIn("owner_legal.lease_contract", missing)
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
