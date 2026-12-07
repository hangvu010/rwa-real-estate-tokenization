"""P0 domain workflow: asset dossier, offering and KYC state machines with a hash-chained audit log.

Every transition follows an explicit edge (spec "Máy trạng thái và nhật ký của hồ sơ"); anything
else is refused. Each accepted transition writes one audit row whose hash covers the previous row,
so editing history is detectable."""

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
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import AssetDossier, Base, InvestorProfile, Offering, RealEstate, Spv, StateTransition, User, get_db
from app.services import workflow as wf

NOW = datetime(2026, 12, 8, 3, 0, 0)
ISSUER = SimpleNamespace(id=2, role_label="issuer")
ISSUER2 = SimpleNamespace(id=5, role_label="issuer")
COMPLIANCE = SimpleNamespace(id=3, role_label="compliance")
ADMIN = SimpleNamespace(id=1, role_label="admin")
INVESTOR = SimpleNamespace(id=4, role_label="investor")


class DbCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        for u in (ADMIN, ISSUER, COMPLIANCE, INVESTOR, ISSUER2):
            self.db.add(User(id=u.id, username=f"u{u.id}", display_name=f"U{u.id}", role_label=u.role_label,
                             address="0x" + f"{u.id:02d}" * 20))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def dossier(self, **kw) -> AssetDossier:
        fields = dict(issuer_id=ISSUER.id, title="Căn hộ Lam Sơn 12A", subtype="apartment",
                      address="12 Lam Sơn, Q1, TP.HCM", area_m2=84.0, certificate_no="CS 01234",
                      certificate_sha256="ab" * 32, max_supply_tokens=3360)
        fields.update(kw)
        d = AssetDossier(**fields)
        self.db.add(d)
        self.db.commit()
        return d

    def complete(self, d: AssetDossier):
        self.db.add(Spv(dossier_id=d.id, name="Lam Son SPV LLC", enterprise_code="0312345678", status="registered"))
        d.legal_checklist = {k: {"passed": True, "note": ""} for k in wf.LEGAL_CHECKLIST}
        d.valuation_raw = str(168_000 * 10**6)
        d.valuation_valid_until = NOW + timedelta(days=90)
        self.db.commit()

    def move(self, entity, to, actor, **kw):
        return wf.transition(self.db, entity, to, actor, now=NOW, **kw)

    def to_approved(self, d):
        self.complete(d)
        self.move(d, "submitted", ISSUER)
        self.move(d, "legal_review", COMPLIANCE)
        self.move(d, "listing_review", COMPLIANCE)
        self.move(d, "approved", ADMIN)
        d.token_address = "0x" + "ab" * 20  # POST /workflow/dossiers/{id}/tokenize (OfferingAssetFactory)
        self.db.commit()

    def offering(self, d, **kw) -> Offering:
        terms = dict(soft_cap_tokens=1600, hard_cap_tokens=2688, min_purchase_tokens=2, tier1_max_tokens=200,
                     tier2_max_tokens=2000, opens_at=NOW + timedelta(days=16), closes_at=NOW + timedelta(days=30),
                     retained_tokens=672, retained_lockup_days=365, fee_bps=150)
        terms.update(kw)
        return wf.create_offering(self.db, d, ISSUER, now=NOW, **terms)


class AssetDossierMachine(DbCase):
    def test_happy_path_to_operating_is_fully_logged(self):
        d = self.dossier()
        self.to_approved(d)
        o = self.offering(d)
        self.assertEqual(o.price_raw, "50000000", "default price 50 mUSDC")
        self.move(o, "scheduled", ISSUER)
        self.move(d, "offering", ISSUER)
        self.move(o, "open", None)  # system: sale window reached
        self.move(o, "succeeded", None, tx_hash="0x" + "ee" * 32)
        self.db.refresh(d)
        self.assertEqual(d.state, "operating", "a successful offering moves the asset to operating")
        rows = wf.timeline(self.db, "asset", d.id)
        self.assertEqual([r.to_state for r in rows],
                         ["submitted", "legal_review", "listing_review", "approved", "offering", "operating"])
        self.assertEqual(rows[0].actor_id, ISSUER.id)
        self.assertEqual(rows[-1].actor_role, "system")
        self.assertEqual(rows[-1].tx_hash, "0x" + "ee" * 32)
        self.assertEqual(wf.verify_chain(self.db), (True, None))

    def test_undefined_edge_is_refused(self):
        d = self.dossier()
        with self.assertRaises(wf.TransitionError) as e:
            self.move(d, "approved", ADMIN)
        self.assertEqual(e.exception.code, "invalid_transition")
        self.assertEqual(d.state, "draft")
        self.assertEqual(self.db.query(StateTransition).count(), 0)

    def test_wrong_role_is_refused(self):
        d = self.dossier()
        self.complete(d)
        with self.assertRaises(wf.TransitionError) as e:
            self.move(d, "submitted", COMPLIANCE)
        self.assertEqual(e.exception.code, "forbidden_role")
        self.move(d, "submitted", ISSUER)
        for actor in (ISSUER, INVESTOR, ADMIN):
            with self.assertRaises(wf.TransitionError):
                self.move(d, "legal_review", actor)

    def test_other_issuer_cannot_move_a_dossier(self):
        d = self.dossier()
        self.complete(d)
        with self.assertRaises(wf.TransitionError) as e:
            self.move(d, "submitted", ISSUER2)
        self.assertEqual(e.exception.code, "not_owner")

    def test_submit_needs_a_complete_dossier(self):
        d = self.dossier(certificate_sha256="")
        with self.assertRaises(wf.TransitionError) as e:
            self.move(d, "submitted", ISSUER)
        self.assertEqual(e.exception.code, "guard_failed")
        self.assertIn("certificate_sha256", e.exception.missing)
        self.assertIn("spv", e.exception.missing)

    def test_needs_info_requires_a_reason_and_returns_to_issuer(self):
        d = self.dossier()
        self.complete(d)
        self.move(d, "submitted", ISSUER)
        self.move(d, "legal_review", COMPLIANCE)
        with self.assertRaises(wf.TransitionError) as e:
            self.move(d, "needs_info", COMPLIANCE)
        self.assertEqual(e.exception.code, "reason_required")
        self.move(d, "needs_info", COMPLIANCE, reason="Thiếu bản gốc GCN")
        self.move(d, "submitted", ISSUER)
        self.assertEqual(d.state, "submitted")

    def test_listing_review_needs_checklist_valuation_and_spv(self):
        d = self.dossier()
        self.complete(d)
        self.move(d, "submitted", ISSUER)
        self.move(d, "legal_review", COMPLIANCE)
        d.legal_checklist = {**d.legal_checklist, "no_dispute": {"passed": False, "note": "đang tranh chấp"}}
        d.valuation_valid_until = NOW - timedelta(days=1)
        d.spv.status = "pending"
        self.db.commit()
        with self.assertRaises(wf.TransitionError) as e:
            self.move(d, "listing_review", COMPLIANCE)
        self.assertEqual(set(e.exception.missing), {"legal_checklist.no_dispute", "valuation", "spv.registered"})

    def test_reject_needs_a_code_and_only_before_approval(self):
        d = self.dossier()
        self.complete(d)
        self.move(d, "submitted", ISSUER)
        with self.assertRaises(wf.TransitionError) as e:
            self.move(d, "rejected", COMPLIANCE, reason="Giả mạo GCN")
        self.assertEqual(e.exception.code, "reason_code_required")
        self.move(d, "rejected", COMPLIANCE, reason="Giả mạo GCN", reason_code="LEGAL_FORGED_DOC")
        self.assertEqual(wf.timeline(self.db, "asset", d.id)[-1].reason_code, "LEGAL_FORGED_DOC")
        d2 = self.dossier()
        self.to_approved(d2)
        with self.assertRaises(wf.TransitionError):
            self.move(d2, "rejected", COMPLIANCE, reason="x", reason_code="X")

    def test_issuer_cannot_go_to_offering_without_a_scheduled_offering(self):
        d = self.dossier()
        self.to_approved(d)
        with self.assertRaises(wf.TransitionError) as e:
            self.move(d, "offering", ISSUER)
        self.assertIn("offering.scheduled", e.exception.missing)

    def test_allowed_lists_next_steps_for_the_actor(self):
        d = self.dossier()
        self.assertEqual(wf.allowed(d, ISSUER), ["submitted"])
        self.assertEqual(wf.allowed(d, COMPLIANCE), ["rejected"])
        self.assertEqual(wf.allowed(d, ISSUER2), [])

    def test_liquidation_path(self):
        d = self.dossier()
        self.to_approved(d)
        o = self.offering(d)
        self.move(o, "scheduled", ISSUER)
        self.move(d, "offering", ISSUER)
        self.move(o, "open", None)
        self.move(o, "succeeded", None)
        self.db.refresh(d)
        self.move(d, "liquidating", ADMIN, reason="Biểu quyết bán tài sản", tx_hash="0x" + "aa" * 32)
        self.move(d, "closed", ADMIN, reason="Đã burn token, giải thể SPV")
        self.assertEqual(d.state, "closed")
        self.assertEqual(wf.allowed(d, ADMIN), [])


class OfferingMachine(DbCase):
    def setUp(self):
        super().setUp()
        self.d = self.dossier()
        self.to_approved(self.d)

    def test_terms_are_validated(self):
        with self.assertRaises(wf.TransitionError) as e:
            self.offering(self.d, soft_cap_tokens=3000, hard_cap_tokens=2000)
        self.assertEqual(e.exception.code, "invalid_terms")
        with self.assertRaises(wf.TransitionError):
            self.offering(self.d, hard_cap_tokens=3000)  # hard cap + retained > max supply
        with self.assertRaises(wf.TransitionError):
            self.offering(self.d, closes_at=NOW + timedelta(days=10))  # closes before opening
        with self.assertRaises(wf.TransitionError):
            self.offering(self.d, fee_bps=1500)

    def test_custom_price_and_nq05_toggle(self):
        o = self.offering(self.d, price_raw="75000000", foreign_only=True)
        self.assertEqual(o.price_raw, "75000000")
        self.assertTrue(o.foreign_only)
        self.assertFalse(self.offering(self.d).foreign_only, "NQ05 toggle is off by default")

    def test_only_one_active_offering_per_dossier(self):
        o = self.offering(self.d)
        self.move(o, "scheduled", ISSUER)
        with self.assertRaises(wf.TransitionError) as e:
            self.offering(self.d)
        self.assertEqual(e.exception.code, "offering_exists")

    def test_notice_period_is_enforced_when_scheduling(self):
        o = self.offering(self.d, opens_at=NOW + timedelta(days=3), closes_at=NOW + timedelta(days=20))
        with self.assertRaises(wf.TransitionError) as e:
            self.move(o, "scheduled", ISSUER, notice_days=15)
        self.assertIn("notice_period", e.exception.missing)
        self.assertEqual(wf.transition(self.db, o, "scheduled", ISSUER, now=NOW, notice_days=0).to_state, "scheduled")

    def test_scheduling_needs_the_token(self):
        self.d.token_address = None
        self.db.commit()
        o = self.offering(self.d)
        with self.assertRaises(wf.TransitionError) as e:
            wf.check(self.db, o, "scheduled", ISSUER, now=NOW)
        self.assertIn("dossier.tokenized", e.exception.missing)
        self.assertEqual(o.state, "draft", "check() is a dry run")

    def test_chain_cancellation_is_a_system_move(self):
        o = self.offering(self.d)
        self.move(o, "scheduled", ISSUER)
        self.move(self.d, "offering", ISSUER)
        self.move(o, "cancelled", None, reason="chain: OfferingCancelled")
        self.assertEqual((o.state, self.d.state), ("cancelled", "approved"))

    def test_pause_resume_by_compliance_and_system_only_outcomes(self):
        o = self.offering(self.d)
        self.move(o, "scheduled", ISSUER)
        self.move(self.d, "offering", ISSUER)
        self.move(o, "open", None)
        with self.assertRaises(wf.TransitionError):
            self.move(o, "succeeded", ADMIN)  # only the chain outcome (system) closes an offering
        self.move(o, "paused", COMPLIANCE, reason="Nghi vấn AML")
        self.move(o, "open", COMPLIANCE)
        self.move(o, "failed", None)
        self.db.refresh(self.d)
        self.assertEqual(self.d.state, "offering_failed")

    def test_cancelled_offering_returns_asset_to_approved(self):
        o = self.offering(self.d)
        self.move(o, "scheduled", ISSUER)
        self.move(self.d, "offering", ISSUER)
        self.move(o, "cancelled", ISSUER, reason="Đổi điều khoản")
        self.db.refresh(self.d)
        self.assertEqual(self.d.state, "approved")
        o2 = self.offering(self.d)
        self.assertEqual(o2.state, "draft")

    def test_settled_after_success(self):
        o = self.offering(self.d)
        self.move(o, "scheduled", ISSUER)
        self.move(self.d, "offering", ISSUER)
        self.move(o, "open", None)
        self.move(o, "succeeded", None)
        self.move(o, "settled", None)
        self.assertEqual(o.state, "settled")


class KycMachine(DbCase):
    def profile(self) -> InvestorProfile:
        return wf.investor_profile(self.db, INVESTOR.id)

    def test_approve_sets_tier_expiry_and_residency(self):
        p = self.profile()
        self.assertEqual((p.kyc_status, p.tier), ("none", 0))
        self.move(p, "pending", INVESTOR)
        self.move(p, "approved", COMPLIANCE, tier=1, residency_country=704)
        self.assertEqual((p.kyc_status, p.tier, p.residency_country), ("approved", 1, 704))
        self.assertEqual(p.kyc_expires_at, NOW + timedelta(days=365))

    def test_three_rejections_lock_for_30_days(self):
        p = self.profile()
        for i in range(3):
            self.move(p, "pending", INVESTOR)
            self.move(p, "rejected", COMPLIANCE, reason="Ảnh mờ", reason_code="DOC_UNREADABLE")
        self.assertEqual(p.rejection_count, 3)
        self.assertEqual(p.locked_until, NOW + timedelta(days=30))
        with self.assertRaises(wf.TransitionError) as e:
            self.move(p, "pending", INVESTOR)
        self.assertIn("locked", e.exception.missing)
        wf.transition(self.db, p, "pending", INVESTOR, now=NOW + timedelta(days=31))
        self.assertEqual(p.kyc_status, "pending")

    def test_expiry_revocation_and_tier_upgrade(self):
        p = self.profile()
        self.move(p, "pending", INVESTOR)
        self.move(p, "approved", COMPLIANCE, tier=1, residency_country=704)
        wf.change_tier(self.db, p, 2, COMPLIANCE, reason="Chứng từ nhà đầu tư chuyên nghiệp", now=NOW)
        self.assertEqual(p.tier, 2)
        row = wf.timeline(self.db, "kyc_tier", p.id)[-1]
        self.assertEqual((row.from_state, row.to_state), ("1", "2"))
        with self.assertRaises(wf.TransitionError):
            self.move(p, "expired", COMPLIANCE)  # expiry is the system's job
        self.move(p, "expired", None)
        self.assertEqual(p.kyc_status, "expired")
        self.move(p, "pending", INVESTOR)
        self.move(p, "approved", COMPLIANCE, tier=1, residency_country=410)
        self.move(p, "revoked", COMPLIANCE, reason="Đổi nơi cư trú", reason_code="RESIDENCY_CHANGED")
        self.assertEqual(p.kyc_status, "revoked")

    def test_approve_requires_a_tier(self):
        p = self.profile()
        self.move(p, "pending", INVESTOR)
        with self.assertRaises(wf.TransitionError) as e:
            self.move(p, "approved", COMPLIANCE)
        self.assertIn("tier", e.exception.missing)


class AuditChain(DbCase):
    def test_tampering_is_detected(self):
        d = self.dossier()
        self.complete(d)
        self.move(d, "submitted", ISSUER)
        self.move(d, "legal_review", COMPLIANCE)
        self.move(d, "needs_info", COMPLIANCE, reason="Thiếu sổ đỏ")
        self.assertEqual(wf.verify_chain(self.db), (True, None))
        rows = self.db.query(StateTransition).order_by(StateTransition.id).all()
        self.assertEqual(rows[0].prev_hash, "0" * 64)
        self.assertEqual(rows[1].prev_hash, rows[0].entry_hash)
        rows[1].reason = "đã sửa"
        self.db.commit()
        self.assertEqual(wf.verify_chain(self.db), (False, rows[1].id))

    def test_deleted_row_is_detected(self):
        d = self.dossier()
        self.complete(d)
        self.move(d, "submitted", ISSUER)
        self.move(d, "legal_review", COMPLIANCE)
        self.move(d, "listing_review", COMPLIANCE)
        rows = self.db.query(StateTransition).order_by(StateTransition.id).all()
        self.db.delete(rows[1])
        self.db.commit()
        self.assertEqual(wf.verify_chain(self.db), (False, rows[2].id))


class WorkflowApi(DbCase):
    def setUp(self):
        super().setUp()
        from app.main import app
        from app.services.auth import get_current_user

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
        super().tearDown()

    def test_dossier_lifecycle_over_http(self):
        r = self.client.post("/workflow/dossiers", json={
            "title": "Nhà phố Thảo Điền", "subtype": "building", "address": "5 Thảo Điền, TP Thủ Đức",
            "area_m2": 120, "certificate_no": "CT 9", "certificate_sha256": "cd" * 32, "max_supply_tokens": 4000})
        self.assertEqual(r.status_code, 201, r.text)
        did = r.json()["id"]
        self.assertEqual(r.json()["state"], "draft")
        r = self.client.post(f"/workflow/dossiers/{did}/transitions", json={"to": "submitted"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("spv", r.json()["detail"]["missing"])
        r = self.client.put(f"/workflow/dossiers/{did}/spv", json={"name": "TD SPV", "enterprise_code": "0399"})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.post(f"/workflow/dossiers/{did}/transitions", json={"to": "submitted"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "submitted")
        # locked for edits while under review
        r = self.client.patch(f"/workflow/dossiers/{did}", json={"title": "x"})
        self.assertEqual(r.status_code, 409)
        self.as_user = ISSUER2
        self.assertEqual(self.client.get(f"/workflow/dossiers/{did}").status_code, 404)
        self.as_user = COMPLIANCE
        r = self.client.post(f"/workflow/dossiers/{did}/transitions", json={"to": "legal_review"})
        self.assertEqual(r.status_code, 200, r.text)
        body = self.client.get(f"/workflow/dossiers/{did}").json()
        self.assertEqual(body["state"], "legal_review")
        self.assertIn("needs_info", body["allowed_transitions"])
        self.assertEqual([t["to_state"] for t in body["timeline"]], ["submitted", "legal_review"])
        r = self.client.get("/workflow/audit/verify")
        self.assertEqual(r.json(), {"ok": True, "first_bad_id": None, "entries": 2})

    def test_dossier_list_carries_the_latest_offering_for_the_next_action(self):
        # The issuer's asset list shows one next action per row; for an approved asset that depends on
        # whether an offering exists yet and in which state, so the list row carries a short summary.
        d = self.dossier()
        r = self.client.get("/workflow/dossiers")
        self.assertIsNone(r.json()[0]["offering"])
        self.to_approved(d)
        o = self.offering(d)
        row = self.client.get("/workflow/dossiers").json()[0]
        self.assertEqual(row["offering"], {"id": o.id, "state": "draft"})

    def _tokenized_dossier(self) -> tuple[AssetDossier, RealEstate]:
        re_row = RealEstate(title="Căn hộ Lam Sơn 12A", subtype="apartment", location="12 Lam Sơn", symbol="LS12",
                            issuer_id=ISSUER.id, token_address="0x" + "ab" * 20)
        self.db.add(re_row)
        self.db.commit()
        d = self.dossier(real_estate_id=re_row.id)
        self.to_approved(d)
        return d, re_row

    def test_legacy_primary_sale_refuses_assets_issued_through_a_dossier(self):
        # Offering assets sell only through OfferingEscrow (soft cap, refunds); the old direct sale would bypass it.
        _, re_row = self._tokenized_dossier()
        r = self.client.post("/sales", json={"asset_id": re_row.id, "amount": "1", "price_per_token": "50000000"})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()["detail"]["code"], "use_offering")

    def test_asset_detail_links_back_to_its_dossier_and_offering(self):
        from app.api.assets import dossier_link

        d, re_row = self._tokenized_dossier()
        self.assertEqual(dossier_link(self.db, re_row.id), {"dossier_id": d.id, "state": "approved", "offering_id": None})
        o = self.offering(d)
        self.assertEqual(dossier_link(self.db, re_row.id)["offering_id"], o.id)
        self.assertIsNone(dossier_link(self.db, re_row.id + 99))

    def test_investor_cannot_create_dossiers_or_read_audit(self):
        self.as_user = INVESTOR
        self.assertEqual(self.client.post("/workflow/dossiers", json={"title": "x"}).status_code, 403)
        self.assertEqual(self.client.get("/workflow/audit/verify").status_code, 403)

    def test_kyc_profile_over_http(self):
        self.as_user = INVESTOR
        r = self.client.post("/workflow/kyc/me/transitions", json={"to": "pending"})
        self.assertEqual(r.status_code, 200, r.text)
        self.as_user = COMPLIANCE
        r = self.client.post(f"/workflow/kyc/{INVESTOR.id}/transitions",
                             json={"to": "approved", "tier": 2, "residency_country": 704})
        self.assertEqual(r.status_code, 200, r.text)
        self.as_user = INVESTOR
        me = self.client.get("/workflow/kyc/me").json()
        self.assertEqual((me["kyc_status"], me["tier"]), ("approved", 2))


class Migration0013(unittest.TestCase):
    def test_upgrade_and_downgrade_on_a_scratch_db(self):
        import sqlalchemy as sa

        backend = Path(__file__).resolve().parents[1]
        tables = {"asset_dossiers", "spvs", "offerings", "investor_profiles", "state_transitions"}
        with tempfile.TemporaryDirectory() as d:
            url = f"sqlite:///{d}/m.db"
            env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(backend)}
            run = lambda *a: subprocess.run([sys.executable, "-m", "alembic", *a], cwd=backend, env=env, check=True, capture_output=True)  # noqa: E731
            run("upgrade", "head")
            self.assertTrue(tables <= set(sa.inspect(sa.create_engine(url)).get_table_names()))
            run("downgrade", "0012")
            self.assertFalse(tables & set(sa.inspect(sa.create_engine(url)).get_table_names()))


if __name__ == "__main__":
    unittest.main()
