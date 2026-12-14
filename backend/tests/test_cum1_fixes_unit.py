"""TDD unit tests for Cụm 1 fixes (wizard 7-step, offerings, NQ05 scheduling, asset overview)."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import (
    AssetDossier,
    Base,
    DossierDocument,
    InvestorProfile,
    Offering,
    PropertyDocument,
    RealEstate,
    Spv,
    User,
    get_db,
)
from app.services import offerings as offering_svc
from app.services import workflow as wf
from app.services.auth import get_current_user

NOW = datetime(2026, 12, 8, 3, 0, 0)
SHA = "ab" * 32


class _Cum1Db(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        for uid, role, addr in (
            (1, "admin", "0x" + "11" * 20),
            (2, "issuer", "0x" + "22" * 20),
            (3, "compliance", "0x" + "33" * 20),
            (4, "investor", "0x" + "44" * 20),
            (5, "auditor", "0x" + "55" * 20),
            (6, "appraiser", "0x" + "66" * 20),
            (7, "property_manager", "0x" + "77" * 20),
        ):
            self.db.add(User(id=uid, username=f"u{uid}", display_name=f"U{uid}", role_label=role, address=addr))
        self.db.commit()

        from app.main import app

        self.app = app
        self.as_user = self.db.get(User, 2)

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

    def _create_dossier(self, **extra) -> int:
        self._as(2)
        body = {
            "title": "Căn hộ Test Cụm 1",
            "subtype": "apartment",
            "address": "123 Lê Lợi, Q1",
            "area_m2": 85,
            "certificate_no": "CS 98765432",
            "certificate_sha256": SHA,
            "max_supply_tokens": 1000,
            **extra,
        }
        r = self.client.post("/workflow/dossiers", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]


class WizardAndWorkflowFixesTest(_Cum1Db):
    def test_zero_land_or_floor_area_allowed_in_create_and_patch(self):
        did = self._create_dossier(land_area_m2=0, floor_area_m2=0)
        r = self.client.patch(f"/workflow/dossiers/{did}", json={"land_area_m2": 0, "floor_area_m2": 0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["land_area_m2"], 0)
        self.assertEqual(r.json()["floor_area_m2"], 0)

    def test_spv_accepts_empty_wallet_address_as_none(self):
        did = self._create_dossier()
        r = self.client.put(
            f"/workflow/dossiers/{did}/spv",
            json={
                "name": "SPV Test",
                "enterprise_code": "0101234567",
                "registered_address": "HN",
                "wallet_address": "",
                "charter_sha256": SHA,
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(r.json()["spv"]["wallet_address"])

    def test_delete_dossier_document_permissions_and_state_gate(self):
        did = self._create_dossier()
        doc = DossierDocument(
            dossier_id=did,
            kind="photo",
            filename="room.png",
            cid="QmPhoto1",
            sha256="cc" * 32,
            content_type="image/png",
            size_bytes=120,
        )
        self.db.add(doc)
        self.db.commit()
        doc_id = doc.id

        # Non-issuer cannot delete
        self._as(3)
        r = self.client.delete(f"/workflow/dossiers/{did}/documents/{doc_id}")
        self.assertEqual(r.status_code, 403)

        # Cannot delete when dossier is not editable
        self._as(2)
        d = self.db.get(AssetDossier, did)
        d.state = "submitted"
        self.db.commit()
        r = self.client.delete(f"/workflow/dossiers/{did}/documents/{doc_id}")
        self.assertEqual(r.status_code, 409)

        # Editable dossier owner can delete
        d.state = "draft"
        self.db.commit()
        r = self.client.delete(f"/workflow/dossiers/{did}/documents/{doc_id}")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["deleted"], doc_id)
        self.assertEqual(self.client.get(f"/workflow/dossiers/{did}/documents").json(), [])

        # Missing doc returns 404
        r = self.client.delete(f"/workflow/dossiers/{did}/documents/{doc_id}")
        self.assertEqual(r.status_code, 404)

    def test_legal_review_rejects_zero_valuation(self):
        d = AssetDossier(
            issuer_id=2,
            state="legal_review",
            title="Zero Val",
            subtype="apartment",
            address="HN",
            area_m2=60,
            certificate_no="CS 111",
            certificate_sha256=SHA,
            max_supply_tokens=100,
            valuation_raw="0",
            valuation_valid_until=NOW + timedelta(days=30),
            legal_checklist={k: {"passed": True, "note": ""} for k in wf.LEGAL_CHECKLIST},
        )
        self.db.add(d)
        self.db.flush()
        self.db.add(Spv(dossier_id=d.id, name="SPV", status="registered"))
        self.db.commit()

        comp = self.db.get(User, 3)
        with self.assertRaises(wf.TransitionError) as ctx:
            wf.transition(self.db, d, "listing_review", comp, now=NOW)
        self.assertEqual(ctx.exception.code, "guard_failed")
        self.assertIn("valuation", ctx.exception.missing)


class OfferingFixesTest(_Cum1Db):
    def _seed_offering(self, *, foreign_only=False, soft=10, hard=100, min_buy=5, sold=0):
        d = AssetDossier(
            issuer_id=2,
            state="approved",
            title="Căn hộ Offering",
            subtype="apartment",
            address="Q1",
            area_m2=80,
            certificate_no="CS 99991234",
            certificate_sha256=SHA,
            max_supply_tokens=hard,
            token_address="0x" + "aa" * 20,
            real_estate_id=1,
        )
        re_row = RealEstate(
            id=1,
            title="Căn hộ Offering",
            subtype="apartment",
            location="Q1",
            symbol="OFT",
            issuer_id=2,
            status="tokenized",
            token_address="0x" + "aa" * 20,
        )
        self.db.add(re_row)
        self.db.add(d)
        self.db.flush()
        self.db.add(Spv(dossier_id=d.id, name="SPV", wallet_address="0x" + "22" * 20, status="registered"))
        o = Offering(
            dossier_id=d.id,
            state="open" if sold or not foreign_only else "draft",
            price_raw="50000000",
            soft_cap_tokens=soft,
            hard_cap_tokens=hard,
            min_purchase_tokens=min_buy,
            tier1_max_tokens=200,
            tier2_max_tokens=500,
            opens_at=datetime.utcnow() - timedelta(hours=1),
            closes_at=datetime.utcnow() + timedelta(days=10),
            foreign_only=foreign_only,
            chain_offering_id=None if foreign_only else 1,
        )
        self.db.add(o)
        self.db.commit()
        return d, o

    def test_schedule_nq05_sets_full_foreign_cap_and_foreign_only_on_token(self):
        d, o = self._seed_offering(foreign_only=True)
        o.opens_at = datetime.utcnow() + timedelta(days=1)
        o.closes_at = datetime.utcnow() + timedelta(days=15)
        self.db.commit()

        tok = MagicMock()
        tok.functions.foreignCapBps.return_value.call.return_value = 3000
        tok.functions.maxHolders.return_value.call.return_value = 50
        tok.functions.lockupPeriod.return_value.call.return_value = 86400
        tok.functions.foreignOnly.return_value.call.return_value = False
        esc = MagicMock()
        esc.events.OfferingCreated.return_value.process_receipt.return_value = [{"args": {"id": 7}}]
        w3 = MagicMock()
        w3.eth.get_transaction_receipt.return_value = {}
        issuer = self.db.get(User, 2)

        with (
            patch("app.services.offerings.wf.check"),
            patch("app.services.offerings.wf.transition"),
            patch("app.services.offerings.asset_token", return_value=tok),
            patch("app.services.offerings.escrow", return_value=esc),
            patch("app.services.offerings.get_web3", return_value=w3),
            patch("app.services.offerings.send_role_tx", return_value="0x" + "12" * 32) as send_mock,
        ):
            offering_svc.schedule(self.db, o, issuer)

        actions = [c.args[2] for c in send_mock.call_args_list]
        self.assertEqual(actions, ["setComplianceRules", "setForeignOnly", "createOffering"])
        tok.functions.setComplianceRules.assert_called_once_with(10000, 50, 86400)
        tok.functions.setForeignOnly.assert_called_once_with(True)

        # Verify against real compiled AssetToken ABI so non-existent methods cannot slip through
        from app.services.chain import load_abi

        fn_names = {item["name"] for item in load_abi("AssetToken") if item.get("type") == "function"}
        self.assertIn("setComplianceRules", fn_names)
        self.assertNotIn("setForeignCapBps", fn_names)

    def test_get_offering_masks_certificate_no_for_investor_only(self):
        _, o = self._seed_offering()
        self._as(4)  # investor
        with (
            patch("app.api.offerings.svc.sync", return_value=[]),
            patch("app.api.offerings.svc.chain_view", return_value={"status": "Active", "sold_tokens": 0, "investor_count": 0, "settled": False}),
            patch("app.api.offerings.svc.eligibility", return_value={"eligible": True, "reasons": [], "tier": 1, "foreign": False, "limit_tokens": 200}),
            patch("app.api.offerings.svc.position", return_value=None),
            patch("app.api.offerings.svc.identity_subscribed", return_value=0),
            patch("app.api.offerings._user_identity_and_wallets", return_value=(None, [], [], {})),
        ):
            inv_res = self.client.get(f"/offerings/{o.id}")
        self.assertEqual(inv_res.status_code, 200, inv_res.text)
        self.assertNotIn("9999", inv_res.json()["certificate_no"])
        self.assertTrue(inv_res.json()["certificate_no"].endswith("1234"))

        self._as(2)  # issuer
        with (
            patch("app.api.offerings.svc.sync", return_value=[]),
            patch("app.api.offerings.svc.chain_view", return_value={"status": "Active", "sold_tokens": 0, "investor_count": 0, "settled": False}),
        ):
            iss_res = self.client.get(f"/offerings/{o.id}")
        self.assertEqual(iss_res.status_code, 200)
        self.assertEqual(iss_res.json()["certificate_no"], "CS 99991234")

    def test_subscribe_rejects_over_left_before_allowance_or_otp_and_allows_exact_remainder(self):
        _, o = self._seed_offering(hard=100, min_buy=5)
        self._as(4)
        usdc = MagicMock()
        usdc.functions.balanceOf.return_value.call.return_value = 10_000 * 10**6

        with (
            patch("app.api.offerings.svc.sync", return_value=[]),
            patch("app.api.offerings.svc.chain_view", return_value={"status": "Active", "sold_tokens": 97, "investor_count": 1, "settled": False}),
            patch("app.api.offerings.svc.eligibility", return_value={"eligible": True, "reasons": [], "tier": 1, "foreign": False, "limit_tokens": 200}),
            patch("app.api.offerings.svc.identity_subscribed", return_value=0),
            patch("app.api.offerings._resolve_acting_wallet", return_value=("0x" + "44" * 20, None, ["0x" + "44" * 20])),
            patch("app.api.offerings.contract", return_value=usdc),
            patch("app.api.offerings.ensure_allowance") as allowance_mock,
            patch("app.api.offerings.check_otp") as otp_mock,
        ):
            # Requesting 5 when only 3 remain must fail cleanly BEFORE ensure_allowance / check_otp
            r = self.client.post(f"/offerings/{o.id}/subscribe", json={"amount": "5"})
            self.assertEqual(r.status_code, 400, r.text)
            self.assertIn("3", r.json()["detail"])
            allowance_mock.assert_not_called()
            otp_mock.assert_not_called()

            # Requesting exact remainder (3 < min_buy=5) is allowed
            with (
                patch("app.api.offerings.svc.escrow", return_value=MagicMock(address="0x" + "ee" * 20)),
                patch("app.api.offerings.send_address_tx", return_value="0x" + "ab" * 32),
                patch("app.api.offerings._view", return_value={"id": o.id}),
            ):
                r2 = self.client.post(f"/offerings/{o.id}/subscribe", json={"amount": "3"})
                self.assertEqual(r2.status_code, 200, r2.text)


class AssetOverviewFixesTest(_Cum1Db):
    def _seed_asset(self, *, announced=True, cid="QmRealPhotoCid"):
        re_row = RealEstate(
            title="Tài sản Overview",
            subtype="apartment",
            location="Q1",
            symbol="OVW",
            issuer_id=2,
            status="tokenized",
            token_address="0x" + "aa" * 20,
            metadata_uri="ipfs://meta",
            metadata_cid="QmMeta",
            metadata_sha256="0x" + "de" * 32,
        )
        self.db.add(re_row)
        self.db.flush()
        d = AssetDossier(
            issuer_id=2,
            state="offering" if announced else "approved",
            title="Tài sản Overview",
            subtype="apartment",
            address="Q1",
            area_m2=80,
            certificate_no="CS 12345678",
            certificate_sha256=SHA,
            max_supply_tokens=100,
            token_address=re_row.token_address,
            real_estate_id=re_row.id,
        )
        self.db.add(d)
        self.db.flush()
        self.db.add(
            DossierDocument(
                dossier_id=d.id,
                kind="photo",
                filename="photo.png",
                cid=cid,
                sha256="12" * 32,
                content_type="image/png",
                size_bytes=50,
            )
        )
        self.db.add(
            PropertyDocument(
                real_estate_id=re_row.id,
                filename="deed.docx",
                cid="QmDeed",
                sha256="34" * 32,
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                size_bytes=100,
                doc_type="legal_deed",
            )
        )
        o = Offering(
            dossier_id=d.id,
            state="open" if announced else "draft",
            price_raw="50000000",
            soft_cap_tokens=10,
            hard_cap_tokens=100,
            min_purchase_tokens=1,
            tier1_max_tokens=50,
            tier2_max_tokens=100,
            opens_at=NOW - timedelta(hours=1),
            closes_at=NOW + timedelta(days=5),
            chain_offering_id=1 if announced else None,
        )
        self.db.add(o)
        self.db.commit()
        return re_row, d, o

    def test_overview_and_public_endpoints_sync_offerings(self):
        re_row, _, _ = self._seed_asset()
        with (
            patch("app.api.asset_overview.load_deployments", return_value={"OfferingEscrow": "0x" + "ee" * 20}),
            patch("app.api.asset_overview.offering_svc.sync", return_value=[]) as sync_mock,
            patch("app.api.asset_overview._safe_chain_reads", return_value={
                "offering_chain": {"status": "Active", "sold_tokens": 0, "investor_count": 0, "settled": False},
                "rules": None,
                "verification": {"status": "unavailable", "documents": []},
                "oracle_latest": None,
                "oracle_history": [],
                "total_supply_raw": None,
                "token_valuation_raw": "",
            }),
        ):
            self._as(4)
            self.assertEqual(self.client.get(f"/assets/{re_row.id}/overview").status_code, 200)
            self.assertEqual(self.client.get("/public/assets").status_code, 200)
            self.assertEqual(self.client.get(f"/public/assets/{re_row.id}").status_code, 200)
            self.assertEqual(sync_mock.call_count, 3)

    def test_document_status_not_falsely_verified_when_missing_from_chain_verif(self):
        re_row, _, _ = self._seed_asset()
        self._as(4)
        with (
            patch("app.api.asset_overview.load_deployments", return_value={}),
            patch("app.api.asset_overview._safe_chain_reads", return_value={
                "offering_chain": {"status": "Active", "sold_tokens": 0, "investor_count": 0, "settled": False},
                "rules": None,
                "verification": {"status": "mismatch", "documents": []},
                "oracle_latest": None,
                "oracle_history": [],
                "total_supply_raw": None,
                "token_valuation_raw": "",
            }),
        ):
            res = self.client.get(f"/assets/{re_row.id}/overview")
        self.assertEqual(res.status_code, 200, res.text)
        prop_item = next(x for x in res.json()["documents"]["items"] if x["source"] == "property_document")
        self.assertNotEqual(prop_item["onchain_status"], "verified")
        self.assertEqual(prop_item["onchain_status"], "hash_recorded")

    def test_investor_can_subscribe_false_when_limit_exhausted_or_sold_out(self):
        re_row, _, o = self._seed_asset()
        self.db.add(InvestorProfile(user_id=4, kyc_status="approved", tier=1, residency_country=704,
                                    kyc_expires_at=datetime.utcnow() + timedelta(days=30)))
        self.db.commit()
        self._as(4)

        # Case 1: Tier limit exhausted (50/50)
        with (
            patch("app.api.asset_overview.load_deployments", return_value={}),
            patch("app.api.asset_overview.onchainid.available", return_value=False),
            patch("app.api.asset_overview.offering_svc.chain_view", return_value={"status": "Active", "sold_tokens": 50, "investor_count": 1, "settled": False}),
            patch("app.api.asset_overview.offering_api._user_identity_and_wallets", return_value=(None, [], ["0x" + "44" * 20], {})),
            patch("app.api.asset_overview.offering_svc.position", return_value=None),
            patch("app.api.asset_overview.offering_svc.identity_subscribed", return_value=50),
        ):
            r = self.client.get(f"/assets/{re_row.id}/overview")
        self.assertEqual(r.status_code, 200, r.text)
        inv = r.json()["investor"]
        self.assertFalse(inv["can_subscribe"])
        self.assertEqual(inv["remaining_tokens"], 0)
        self.assertTrue(any(w["code"] == "kyc_limit_reached" for w in inv["warnings"]))

        # Case 2: Sold out (100/100) even though investor has remaining limit
        with (
            patch("app.api.asset_overview.load_deployments", return_value={}),
            patch("app.api.asset_overview.onchainid.available", return_value=False),
            patch("app.api.asset_overview.offering_svc.chain_view", return_value={"status": "Active", "sold_tokens": 100, "investor_count": 2, "settled": False}),
            patch("app.api.asset_overview.offering_api._user_identity_and_wallets", return_value=(None, [], ["0x" + "44" * 20], {})),
            patch("app.api.asset_overview.offering_svc.position", return_value=None),
            patch("app.api.asset_overview.offering_svc.identity_subscribed", return_value=0),
        ):
            r2 = self.client.get(f"/assets/{re_row.id}/overview")
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertFalse(r2.json()["investor"]["can_subscribe"])

    def test_staff_roles_and_authenticated_media_for_unannounced_asset(self):
        re_row, _, _ = self._seed_asset(announced=False, cid="QmUnannouncedPhoto")
        with patch("app.api.asset_overview.load_deployments", return_value={}):
            for uid in (5, 6, 7):  # auditor, appraiser, property_manager
                self._as(uid)
                r = self.client.get(f"/assets/{re_row.id}/overview")
                self.assertEqual(r.status_code, 200, f"role uid={uid}: {r.text}")

        # Public media returns 404 for unannounced asset, authenticated media returns 200
        pub = self.client.get(f"/public/assets/{re_row.id}/media/QmUnannouncedPhoto")
        self.assertEqual(pub.status_code, 404)

        self._as(2)  # owner issuer
        with patch("app.api.asset_overview.ipfs.cat", return_value=b"\x89PNG\r\n\x1a\n"):
            authed = self.client.get(f"/assets/{re_row.id}/media/QmUnannouncedPhoto")
        self.assertEqual(authed.status_code, 200, authed.text)
        self.assertEqual(authed.headers["content-type"], "image/png")
