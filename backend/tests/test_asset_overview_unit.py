"""P1-07: Investor asset overview and unauthenticated public asset list/detail tests.

Tests run completely offline against a temporary SQLite database without a live RPC node.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import (
    AiValuation,
    Appraisal,
    AssetDossier,
    Base,
    DocumentSignature,
    DossierDocument,
    GovernanceAsset,
    GovernanceProposal,
    InvestorProfile,
    LinkedWallet,
    Offering,
    PropertyDocument,
    RealEstate,
    Spv,
    User,
    get_db,
)
from app.services.auth import get_current_user

NOW = datetime(2026, 12, 8, 12, 0, 0)
SHA_CERT = "11" * 32
SHA_DEED = "22" * 32
SHA_CHARTER = "33" * 32
SHA_TRANSFER = "44" * 32
SHA_SPV_CERT = "55" * 32
SHA_PHOTO_1 = "66" * 32
SHA_PHOTO_2 = "77" * 32
SHA_LEGAL = "88" * 32
SHA_REPORT_1 = "99" * 32
SHA_REPORT_2 = "aa" * 32


class AssetOverviewTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()

        self.issuer = User(
            id=2,
            username="issuer1",
            display_name="Issuer One",
            role_label="issuer",
            address="0x" + "22" * 20,
        )
        self.compliance = User(
            id=3,
            username="compliance1",
            display_name="Compliance One",
            role_label="compliance",
            address="0x" + "33" * 20,
        )
        self.investor_unverified = User(
            id=5,
            username="inv_unverified",
            display_name="Unverified Investor",
            role_label="investor",
            address="0x" + "55" * 20,
        )
        self.investor_tier1_vn = User(
            id=6,
            username="inv_tier1_vn",
            display_name="VN Tier1 Investor",
            role_label="investor",
            address="0x" + "66" * 20,
        )
        self.investor_no_residency = User(
            id=7,
            username="inv_no_res",
            display_name="No Residency Investor",
            role_label="investor",
            address="0x" + "77" * 20,
        )
        self.investor_foreign = User(
            id=8,
            username="inv_foreign",
            display_name="Foreign Investor",
            role_label="investor",
            address="0x" + "88" * 20,
        )
        self.db.add_all(
            [
                self.issuer,
                self.compliance,
                self.investor_unverified,
                self.investor_tier1_vn,
                self.investor_no_residency,
                self.investor_foreign,
            ]
        )
        self.db.commit()

        # Investor KYC profiles
        self.db.add_all(
            [
                InvestorProfile(user_id=5, kyc_status="none", tier=0, residency_country=None),
                InvestorProfile(
                    user_id=6,
                    kyc_status="approved",
                    tier=1,
                    residency_country=704,
                    kyc_expires_at=NOW + timedelta(days=180),
                    onchain_identity="0x" + "a6" * 20,
                ),
                InvestorProfile(
                    user_id=7,
                    kyc_status="approved",
                    tier=2,
                    residency_country=None,
                    kyc_expires_at=NOW + timedelta(days=180),
                    onchain_identity="0x" + "a7" * 20,
                ),
                InvestorProfile(
                    user_id=8,
                    kyc_status="approved",
                    tier=1,
                    residency_country=840,
                    kyc_expires_at=NOW + timedelta(days=180),
                    onchain_identity="0x" + "a8" * 20,
                ),
            ]
        )
        self.db.commit()

        self._seed_assets()

        from app.main import app

        self.app = app

        def _db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def _as_user(self, user_obj: User | SimpleNamespace | None):
        if user_obj is None:
            self.app.dependency_overrides.pop(get_current_user, None)
        else:
            self.app.dependency_overrides[get_current_user] = lambda: user_obj

    def _seed_assets(self):
        # 1) Unannounced draft RealEstate
        self.draft_re = RealEstate(
            id=1,
            title="Draft Building",
            subtype="apartment",
            location="Hidden Street",
            symbol="DRFT",
            issuer_id=self.issuer.id,
            status="draft",
            token_address=None,
        )
        # 2) Tokenized asset still in legal_review (not announced)
        self.review_re = RealEstate(
            id=2,
            title="In Review Villa",
            subtype="townhouse",
            location="District 2",
            symbol="REVW",
            issuer_id=self.issuer.id,
            status="tokenized",
            token_address="0x" + "b2" * 20,
        )
        self.review_dossier = AssetDossier(
            id=2,
            issuer_id=self.issuer.id,
            state="legal_review",
            title="In Review Villa",
            subtype="townhouse",
            address="District 2, HCMC",
            certificate_no="CS 99998888",
            real_estate_id=2,
            token_address="0x" + "b2" * 20,
        )
        # 3) Approved asset with NO scheduled/live offering (not announced)
        self.approved_re = RealEstate(
            id=3,
            title="Approved No Offering",
            subtype="office",
            location="District 3",
            symbol="APPR",
            issuer_id=self.issuer.id,
            status="tokenized",
            token_address="0x" + "b3" * 20,
        )
        self.approved_dossier = AssetDossier(
            id=3,
            issuer_id=self.issuer.id,
            state="approved",
            title="Approved No Offering",
            subtype="office",
            address="District 3, HCMC",
            certificate_no="CS 77776666",
            real_estate_id=3,
            token_address="0x" + "b3" * 20,
        )

        # 4) Announced asset #1 (offering open, NQ05 foreign_only=True)
        self.announced_re = RealEstate(
            id=4,
            title="Lam Son Residence",
            subtype="apartment",
            location="12 Lam Son, Ben Nghe, District 1, HCMC",
            description="Grade A apartment block",
            area_m2=84.0,
            legal_status="GCN CS 01234567",
            metadata_uri="ipfs://QmMeta1",
            metadata_cid="QmMeta1",
            metadata_sha256="0x" + "cc" * 32,
            token_address="0x" + "b4" * 20,
            symbol="LSR1",
            issuer_id=self.issuer.id,
            status="tokenized",
            valuation=str(180_000 * 10**6),
        )
        self.announced_dossier = AssetDossier(
            id=4,
            issuer_id=self.issuer.id,
            state="offering",
            title="Lam Son Residence",
            subtype="apartment",
            address="12 Lam Son, Ben Nghe, District 1, HCMC",
            area_m2=84.0,
            description="Grade A apartment block",
            province="TP. Ho Chi Minh",
            commune="Phuong Ben Nghe",
            land_area_m2=52.0,
            floor_area_m2=84.0,
            year_built=2020,
            floors=18,
            condition="Occupied / leased",
            certificate_no="CS 01234567",
            certificate_sha256=SHA_CERT,
            certificate_issue_no="CT 99887766",
            parcel_no="Thua 12",
            map_sheet="To 05",
            land_purpose="Dat o tai do thi",
            land_term="Lau dai",
            ownership_form="So huu rieng",
            owner_name="Nguyen Van Private",
            owner_legal={"id_card": True, "co_owner_consent": True, "no_dispute": True},
            legal_checklist={
                "original_certificate": {"passed": True, "note": "Verified original"},
                "owner_matches": {"passed": True, "note": ""},
                "land_use_plan": {"passed": True, "note": ""},
                "no_dispute": {"passed": True, "note": ""},
                "no_mortgage": {"passed": True, "note": ""},
                "tax_obligations": {"passed": True, "note": ""},
            },
            valuation_raw=str(180_000 * 10**6),
            valuation_valid_until=NOW + timedelta(days=120),
            appraisals_json=[
                {
                    "appraiser": "0x" + "aa" * 20,
                    "value_raw": str(180_000 * 10**6),
                    "report_sha256": SHA_REPORT_1,
                    "valid_until": (NOW + timedelta(days=120)).isoformat() + "Z",
                    "signature": "0x" + "12" * 65,
                },
                {
                    "appraiser": "0x" + "bb" * 20,
                    "value_raw": str(178_000 * 10**6),
                    "report_sha256": SHA_REPORT_2,
                    "valid_until": (NOW + timedelta(days=120)).isoformat() + "Z",
                    "signature": "0x" + "34" * 65,
                },
            ],
            ai_valuation_raw=str(175_000 * 10**6),
            max_supply_tokens=3600,
            expected_yield_bps=850,
            terms_draft={
                "price_raw": "50000000",
                "soft_cap_tokens": 500,
                "hard_cap_tokens": 1000,
                "min_purchase_tokens": 2,
                "tier1_max_tokens": 100,
                "tier2_max_tokens": 500,
                "foreign_only": True,
                "fee_bps": 150,
                "retained_tokens": 600,
                "retained_lockup_days": 365,
            },
            real_estate_id=4,
            token_address="0x" + "b4" * 20,
        )
        self.announced_spv = Spv(
            dossier_id=4,
            name="Lam Son SPV JSC",
            enterprise_code="0312345678",
            registered_address="12 Lam Son, District 1, HCMC",
            charter_sha256=SHA_CHARTER,
            wallet_address="0x" + "91" * 20,
            status="registered",
            charter_capital_raw=str(5_000_000_000),
            representative_name="Tran Thi Rep Private",
            transfer_contract_sha256=SHA_TRANSFER,
            spv_certificate_sha256=SHA_SPV_CERT,
        )
        self.announced_offering = Offering(
            id=1,
            dossier_id=4,
            state="open",
            chain_offering_id=1,
            price_raw="50000000",
            soft_cap_tokens=500,
            hard_cap_tokens=1000,
            min_purchase_tokens=2,
            tier1_max_tokens=100,
            tier2_max_tokens=500,
            opens_at=NOW - timedelta(days=1),
            closes_at=NOW + timedelta(days=20),
            announced_at=NOW - timedelta(days=2),
            foreign_only=True,
            fee_bps=150,
            retained_tokens=600,
            retained_lockup_days=365,
        )

        # 5) Announced asset #2 (operating / trading, NQ05 foreign_only=False)
        self.trading_re = RealEstate(
            id=5,
            title="Thu Thiem Commercial",
            subtype="office",
            location="Thu Thiem, Thu Duc, HCMC",
            token_address="0x" + "b5" * 20,
            symbol="TTC1",
            issuer_id=self.issuer.id,
            status="tokenized",
            valuation=str(250_000 * 10**6),
        )
        self.trading_dossier = AssetDossier(
            id=5,
            issuer_id=self.issuer.id,
            state="operating",
            title="Thu Thiem Commercial",
            subtype="office",
            address="Thu Thiem, Thu Duc, HCMC",
            province="TP. Ho Chi Minh",
            commune="Phuong An Khanh",
            certificate_no="CS 55554444",
            max_supply_tokens=5000,
            expected_yield_bps=720,
            valuation_raw=str(250_000 * 10**6),
            real_estate_id=5,
            token_address="0x" + "b5" * 20,
        )
        self.trading_offering = Offering(
            id=2,
            dossier_id=5,
            state="settled",
            chain_offering_id=2,
            price_raw="50000000",
            soft_cap_tokens=2000,
            hard_cap_tokens=4000,
            min_purchase_tokens=1,
            tier1_max_tokens=0,
            tier2_max_tokens=1000,
            opens_at=NOW - timedelta(days=40),
            closes_at=NOW - timedelta(days=10),
            announced_at=NOW - timedelta(days=42),
            foreign_only=False,
            fee_bps=100,
            retained_tokens=1000,
            retained_lockup_days=180,
        )

        self.db.add_all(
            [
                self.draft_re,
                self.review_re,
                self.review_dossier,
                self.approved_re,
                self.approved_dossier,
                self.announced_re,
                self.announced_dossier,
                self.announced_spv,
                self.announced_offering,
                self.trading_re,
                self.trading_dossier,
                self.trading_offering,
            ]
        )
        self.db.flush()

        # Dossier photos & legal document for asset #4
        self.db.add_all(
            [
                DossierDocument(
                    dossier_id=4,
                    kind="photo",
                    filename="facade.jpg",
                    cid="QmPhoto1",
                    sha256=SHA_PHOTO_1,
                    content_type="image/jpeg",
                    size_bytes=120_000,
                ),
                DossierDocument(
                    dossier_id=4,
                    kind="photo",
                    filename="lobby.png",
                    cid="QmPhoto2",
                    sha256=SHA_PHOTO_2,
                    content_type="image/png",
                    size_bytes=95_000,
                ),
                DossierDocument(
                    dossier_id=4,
                    kind="legal",
                    filename="secret-title-scan.pdf",
                    cid="QmLegal1",
                    sha256=SHA_LEGAL,
                    content_type="application/pdf",
                    size_bytes=210_000,
                ),
            ]
        )

        # PropertyDocument + EIP-712 DocumentSignatures for asset #4
        deed = PropertyDocument(
            id=1,
            real_estate_id=4,
            filename="Ban_cao_bach_LSR1.docx",
            cid="QmDeed1",
            sha256=SHA_DEED,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            size_bytes=45_000,
            doc_type="legal_deed",
        )
        self.db.add(deed)
        self.db.flush()
        self.db.add_all(
            [
                DocumentSignature(
                    real_estate_id=4,
                    document_id=deed.id,
                    signer_user_id=self.issuer.id,
                    signer_address=self.issuer.address,
                    purpose="issuer_attest",
                    document_hash="0x" + SHA_DEED,
                    cid="QmDeed1",
                    digest="0x" + "d1" * 32,
                    signature="0x" + "e1" * 65,
                    typed_data_json="{}",
                    nonce=0,
                    deadline=1893456000,
                    signed_via="server",
                    status="onchain",
                    tx_hash="0x" + "f1" * 32,
                ),
                DocumentSignature(
                    real_estate_id=4,
                    document_id=deed.id,
                    signer_user_id=self.compliance.id,
                    signer_address=self.compliance.address,
                    purpose="compliance_review",
                    document_hash="0x" + SHA_DEED,
                    cid="QmDeed1",
                    digest="0x" + "d2" * 32,
                    signature="0x" + "e2" * 65,
                    typed_data_json="{}",
                    nonce=0,
                    deadline=1893456000,
                    signed_via="server",
                    status="onchain",
                    tx_hash="0x" + "f2" * 32,
                ),
            ]
        )

        # AI valuation + Appraisal row for asset #4
        ai = AiValuation(
            id=1,
            real_estate_id=4,
            requested_by=self.issuer.id,
            inputs_json=json.dumps({"province": "TP. Ho Chi Minh", "district": "Quan 1", "area_m2": 84}),
            estimate_vnd="4375000000",
            low_vnd="3900000000",
            high_vnd="4900000000",
            estimate_usdc=str(175_000 * 10**6),
            low_usdc=str(156_000 * 10**6),
            high_usdc=str(196_000 * 10**6),
            vnd_per_usdc=25000,
            contributions_json=json.dumps([{"label": "Location", "impact_pct": 12.5}]),
            model_version="ridge-v1",
            model_hash="0x" + "m1" * 31 + "ab",
        )
        self.db.add(ai)
        self.db.flush()
        self.db.add(
            Appraisal(
                real_estate_id=4,
                ai_valuation_id=ai.id,
                oracle_address="0x" + "0a" * 20,
                asset_address=self.announced_re.token_address,
                appraiser="0x" + "aa" * 20,
                value_usdc=str(180_000 * 10**6),
                ai_estimate_usdc=str(175_000 * 10**6),
                ai_low_usdc=str(156_000 * 10**6),
                ai_high_usdc=str(196_000 * 10**6),
                model_hash=ai.model_hash,
                report_hash="0x" + SHA_REPORT_1,
                report_cid="QmReport1",
                issued_at=1796000000,
                valid_until=1827536000,
                nonce="1",
                signature="0x" + "12" * 65,
                status="recorded",
                relay_tx="0x" + "aa" * 32,
            )
        )

        # GovernanceAsset + open & executed proposals for asset #4
        self.db.add(
            GovernanceAsset(
                real_estate_id=4,
                token_address=self.announced_re.token_address,
                governor_address="0x" + "g1" * 20,
                timelock_address="0x" + "g2" * 20,
                record_address="0x" + "g3" * 20,
                factory_address="0x" + "g4" * 20,
            )
        )
        self.db.add_all(
            [
                GovernanceProposal(
                    real_estate_id=4,
                    governor_address="0x" + "g1" * 20,
                    proposal_id="1001",
                    proposer=self.issuer.address,
                    description="Approve lobby renovation reserve budget",
                    targets_json="[]",
                    values_json="[]",
                    calldatas_json="[]",
                    actions_json=json.dumps([{"label": "Chi quỹ bảo trì sảnh 2.000 mUSDC"}]),
                    vote_start=100,
                    vote_end=500,
                    state="Active",
                    for_votes=str(600 * 10**18),
                    against_votes=str(50 * 10**18),
                    abstain_votes="0",
                ),
                GovernanceProposal(
                    real_estate_id=4,
                    governor_address="0x" + "g1" * 20,
                    proposal_id="1000",
                    proposer=self.issuer.address,
                    description="Appoint Savills as building manager",
                    targets_json="[]",
                    values_json="[]",
                    calldatas_json="[]",
                    actions_json=json.dumps([{"label": "Chỉ định đơn vị quản lý vận hành"}]),
                    vote_start=10,
                    vote_end=90,
                    state="Executed",
                    for_votes=str(900 * 10**18),
                    against_votes="0",
                    abstain_votes="0",
                    execute_tx="0x" + "ee" * 32,
                ),
            ]
        )
        self.db.commit()


class PublicEndpointsTests(AssetOverviewTestBase):
    def test_public_list_returns_only_announced_assets_without_sensitive_data(self):
        self._as_user(None)
        res = self.client.get("/public/assets")
        self.assertEqual(res.status_code, 200, res.text)
        items = res.json()
        self.assertEqual({x["id"] for x in items}, {4, 5})

        by_id = {x["id"]: x for x in items}
        lsr = by_id[4]
        self.assertEqual(lsr["title"], "Lam Son Residence")
        self.assertEqual(lsr["location"], "12 Lam Son, Ben Nghe, District 1, HCMC")
        self.assertEqual(lsr["price_raw"], "50000000")
        self.assertEqual(lsr["expected_yield_bps"], 850)
        self.assertEqual(lsr["display_status"], "offering")
        self.assertTrue(lsr["foreign_only"])
        self.assertEqual(lsr["cover_photo"]["cid"], "QmPhoto1")
        self.assertIn("progress_pct", lsr)

        ttc = by_id[5]
        self.assertEqual(ttc["display_status"], "trading")
        self.assertFalse(ttc["foreign_only"])

        raw_text = res.text
        for secret in ("CS 01234567", "CT 99887766", "Nguyen Van Private", "Tran Thi Rep Private", "issuer_id"):
            self.assertNotIn(secret, raw_text)

        # Status filter
        filtered = self.client.get("/public/assets?status=offering")
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual([x["id"] for x in filtered.json()], [4])

    def test_public_detail_masks_certificate_and_hides_private_fields(self):
        self._as_user(None)
        res = self.client.get("/public/assets/4")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        for key in (
            "header",
            "action",
            "investment",
            "financials",
            "legal",
            "valuation",
            "documents",
            "market",
            "governance",
            "risks",
        ):
            self.assertIn(key, body)
        self.assertIsNone(body.get("investor"))
        self.assertTrue(body["foreign_only"])

        cert = body["legal"]["certificate"]
        self.assertTrue(cert["number_masked"].endswith("4567"))
        self.assertIn("•", cert["number_masked"])
        self.assertTrue(cert["issue_no_masked"].endswith("7766"))
        self.assertIsNone(body["legal"]["spv"].get("representative_name"))
        self.assertIsNone(body["legal"]["spv"].get("wallet_address"))

        raw_text = res.text
        for secret in (
            "CS 01234567",
            "CT 99887766",
            "Nguyen Van Private",
            "Tran Thi Rep Private",
            "QmLegal1",
            "secret-title-scan.pdf",
            "Issuer One",
            "Compliance One",
            "Verified original",
        ):
            self.assertNotIn(secret, raw_text)
        self.assertEqual(cert["legal_status_summary"], "")

        # Unannounced assets return 404 on public detail
        for hidden_id in (1, 2, 3, 9999):
            self.assertEqual(self.client.get(f"/public/assets/{hidden_id}").status_code, 404)

    def test_public_media_rejects_unannounced_and_non_photo_documents(self):
        from unittest.mock import patch

        self.db.add(
            DossierDocument(
                dossier_id=4,
                kind="photo",
                filename="xss.svg",
                cid="QmSvgXss",
                sha256="ab" * 32,
                content_type="image/svg+xml",
                size_bytes=512,
            )
        )
        self.db.commit()

        self._as_user(None)
        self.assertEqual(self.client.get("/public/assets/2/media/QmPhoto1").status_code, 404)
        self.assertEqual(self.client.get("/public/assets/4/media/QmLegal1").status_code, 404)
        self.assertEqual(self.client.get("/public/assets/4/media/QmDeed1").status_code, 404)
        self.assertEqual(self.client.get("/public/assets/4/media/QmSvgXss").status_code, 404)
        with patch("app.services.ipfs.cat", return_value=b"\xff\xd8\xff\xe0jpegdata"):
            ok = self.client.get("/public/assets/4/media/QmPhoto1")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.content, b"\xff\xd8\xff\xe0jpegdata")
        self.assertEqual(ok.headers.get("x-content-type-options"), "nosniff")
        self.assertIn("sandbox", ok.headers.get("content-security-policy", ""))

    def test_nq05_flag_uses_logical_or_between_offering_and_token(self):
        from unittest.mock import patch

        class _StubToken:
            def __init__(self, foreign_only: bool):
                self._flag = foreign_only
                self.functions = self

            def foreignOnly(self):  # noqa: N802
                return SimpleNamespace(call=lambda: self._flag)

        self._as_user(None)
        with (
            patch("app.api.asset_overview.load_deployments", return_value={"AssetToken": "0x" + "11" * 20}),
            patch(
                "app.api.asset_overview.asset_token",
                side_effect=lambda addr: _StubToken(addr.lower() == self.trading_re.token_address.lower()),
            ),
            patch(
                "app.api.asset_overview.rule_state",
                side_effect=lambda tok, _addr=None: {"foreign_only": tok._flag},
            ),
        ):
            list_res = self.client.get("/public/assets")
            self.assertEqual(list_res.status_code, 200, list_res.text)
            by_id = {x["id"]: x for x in list_res.json()}
            # Asset #4 has offering.foreign_only=True, token.foreignOnly()=False -> OR => True
            self.assertTrue(by_id[4]["foreign_only"])
            # Asset #5 has offering.foreign_only=False, token.foreignOnly()=True -> OR => True
            self.assertTrue(by_id[5]["foreign_only"])

            pub_detail = self.client.get("/public/assets/4")
            self.assertEqual(pub_detail.status_code, 200)
            self.assertTrue(pub_detail.json()["foreign_only"])

            self._as_user(self.investor_tier1_vn)
            inv_res = self.client.get("/assets/4/overview")
            self.assertEqual(inv_res.status_code, 200)
            inv_body = inv_res.json()
            self.assertTrue(inv_body["foreign_only"])
            self.assertIn("nq05_foreign_only", {w["code"] for w in inv_body["investor"]["warnings"]})

    def test_public_list_reflects_onchain_nq05_toggle(self):
        from unittest.mock import patch

        class _StubToken:
            def __init__(self, foreign_only: bool):
                self._flag = foreign_only
                self.functions = self

            def foreignOnly(self):  # noqa: N802
                return SimpleNamespace(call=lambda: self._flag)

        self._as_user(None)
        with (
            patch("app.api.asset_overview.load_deployments", return_value={"AssetToken": "0x" + "11" * 20}),
            patch(
                "app.api.asset_overview.asset_token",
                side_effect=lambda addr: _StubToken(
                    addr.lower() in {self.announced_re.token_address.lower(), self.trading_re.token_address.lower()}
                ),
            ),
        ):
            res = self.client.get("/public/assets")
        self.assertEqual(res.status_code, 200, res.text)
        by_id = {x["id"]: x for x in res.json()}
        self.assertTrue(by_id[5]["foreign_only"])


class InvestorOverviewTests(AssetOverviewTestBase):
    def test_overview_requires_auth_and_returns_all_p1_blocks(self):
        self._as_user(None)
        unauth = self.client.get("/assets/4/overview")
        self.assertEqual(unauth.status_code, 401)

        self._as_user(self.investor_foreign)
        res = self.client.get("/assets/4/overview")
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()

        # Header + gallery + NQ05
        self.assertEqual(data["header"]["title"], "Lam Son Residence")
        self.assertEqual(data["header"]["display_status"], "offering")
        self.assertTrue(data["foreign_only"])
        self.assertEqual(len(data["header"]["photos"]), 2)

        # Action block
        self.assertEqual(data["action"]["price_raw"], "50000000")
        self.assertEqual(data["action"]["min_purchase_tokens"], 2)
        self.assertEqual(data["action"]["soft_cap_tokens"], 500)
        self.assertEqual(data["action"]["hard_cap_tokens"], 1000)

        # Investment overview
        self.assertEqual(data["investment"]["expected_yield_bps"], 850)
        self.assertEqual(data["investment"]["retained_tokens"], 600)
        self.assertEqual(data["investment"]["retained_lockup_days"], 365)

        # Planned financials (P1 only, no actual ledger yet)
        self.assertFalse(data["financials"]["actual_ledger_available"])
        self.assertTrue(int(data["financials"]["annual_rent_raw"]) > 0)
        self.assertTrue(int(data["financials"]["net_cashflow_raw"]) > 0)

        # Legal (masked certificate even for logged-in investor, checklist, EIP-712 sigs)
        self.assertNotIn("CS 01234567", res.text)
        self.assertTrue(data["legal"]["certificate"]["number_masked"].endswith("4567"))
        self.assertEqual(len(data["legal"]["checklist"]), 6)
        self.assertTrue(data["legal"]["signatures"]["complete"])
        self.assertIsNotNone(data["legal"]["signatures"]["issuer"])
        self.assertIsNotNone(data["legal"]["signatures"]["compliance"])

        # Valuation vs AI
        self.assertEqual(data["valuation"]["ai"]["estimate_usdc"], str(175_000 * 10**6))
        self.assertEqual(len(data["valuation"]["reports"]), 2)

        # Documents with hashes
        self.assertTrue(any(d["sha256"] == SHA_DEED for d in data["documents"]["items"]))
        self.assertTrue(any(d["sha256"] == SHA_CHARTER for d in data["documents"]["items"]))

        # Market: asset 4 is still in offering, so the order book is not open yet
        self.assertFalse(data["market"]["orderbook_enabled"])
        self.assertEqual(data["market"]["phase"], "unavailable")
        self.assertNotIn("P2", data["market"]["message"])

        # Governance proposals
        self.assertTrue(data["governance"]["enabled"])
        self.assertEqual(len(data["governance"]["open_proposals"]), 1)
        self.assertEqual(len(data["governance"]["executed_decisions"]), 1)

        # Risks + SPV notice
        self.assertTrue(data["risks"]["spv_interest_notice"])
        self.assertGreaterEqual(len(data["risks"]["items"]), 3)

    def test_kyc_tier_and_nq05_residency_warnings(self):
        # 1) Unverified investor on NQ05 open offering
        self._as_user(self.investor_unverified)
        r1 = self.client.get("/assets/4/overview").json()
        self.assertFalse(r1["investor"]["can_subscribe"])
        codes1 = {w["code"] for w in r1["investor"]["warnings"]}
        self.assertIn("kyc_not_verified", codes1)

        # 2) Verified tier-1 investor on asset #5 (or offering with tier1_max_tokens=0)
        # Update offering 1 temporarily or test against offering with tier1_max_tokens=0:
        o1 = self.db.get(Offering, 1)
        o1.tier1_max_tokens = 0
        self.db.commit()

        self._as_user(self.investor_tier1_vn)
        r2 = self.client.get("/assets/4/overview").json()
        self.assertFalse(r2["investor"]["can_subscribe"])
        codes2 = {w["code"] for w in r2["investor"]["warnings"]}
        self.assertIn("kyc_tier_insufficient", codes2)
        self.assertIn("nq05_foreign_only", codes2)

        # Restore tier1_max_tokens=100 for remaining checks
        o1.tier1_max_tokens = 100
        self.db.commit()

        # 3) Verified investor missing residency claim when NQ05 is on
        self._as_user(self.investor_no_residency)
        r3 = self.client.get("/assets/4/overview").json()
        self.assertFalse(r3["investor"]["can_subscribe"])
        codes3 = {w["code"] for w in r3["investor"]["warnings"]}
        self.assertIn("residency_claim_missing", codes3)

        # 4) Verified domestic (704) investor when NQ05 is on
        self._as_user(self.investor_tier1_vn)
        r4 = self.client.get("/assets/4/overview").json()
        self.assertFalse(r4["investor"]["can_subscribe"])
        codes4 = {w["code"] for w in r4["investor"]["warnings"]}
        self.assertEqual(codes4, {"nq05_foreign_only"})

        # 5) Verified foreign investor (840, tier 1, limit 100) when NQ05 is on
        self._as_user(self.investor_foreign)
        r5 = self.client.get("/assets/4/overview").json()
        self.assertTrue(r5["investor"]["can_subscribe"])
        self.assertEqual(r5["investor"]["warnings"], [])

    def test_overview_aggregates_linked_wallet_subscriptions(self):
        from unittest.mock import patch

        linked_addr = "0x" + "89" * 20
        self.db.add(
            LinkedWallet(
                user_id=self.investor_foreign.id,
                address=linked_addr,
                address_lower=linked_addr.lower(),
                identity="0x" + "a8" * 20,
                status="approved",
                message="Link wallet",
                signature="0x" + "11" * 65,
                label="Secondary Wallet",
            )
        )
        self.db.commit()

        captured_wallets: list[str] = []

        def _fake_identity_subscribed(offering, wallet, *, identity=None, wallets=None):
            captured_wallets.extend(wallets or [])
            return 40

        self._as_user(self.investor_foreign)
        with (
            patch("app.api.asset_overview.offering_svc.position", return_value={"amount_tokens": 10, "paid_raw": "500000000", "state": "Escrowed"}),
            patch("app.api.asset_overview.offering_svc.identity_subscribed", side_effect=_fake_identity_subscribed),
        ):
            res = self.client.get("/assets/4/overview")

        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertIn(linked_addr.lower(), {w.lower() for w in captured_wallets})
        self.assertIn(self.investor_foreign.address.lower(), {w.lower() for w in captured_wallets})
        self.assertEqual(data["investor"]["subscribed_tokens"], 40)
        self.assertEqual(data["investor"]["remaining_tokens"], 60)

    def test_access_control_blocks_investor_from_unannounced_and_hides_private_spv_and_legal_cid(self):
        self._as_user(self.investor_foreign)
        for hidden_id in (1, 2, 3):
            self.assertEqual(self.client.get(f"/assets/{hidden_id}/overview").status_code, 404)

        inv_res = self.client.get("/assets/4/overview")
        self.assertEqual(inv_res.status_code, 200, inv_res.text)
        inv_body = inv_res.json()
        self.assertIsNone(inv_body["legal"]["spv"].get("representative_name"))
        self.assertIsNone(inv_body["legal"]["spv"].get("wallet_address"))
        for secret in ("Tran Thi Rep Private", "QmLegal1", "secret-title-scan.pdf"):
            self.assertNotIn(secret, inv_res.text)

        # Staff (compliance/admin) can view drafts and unannounced assets, plus internal SPV/legal fields
        self._as_user(self.compliance)
        self.assertEqual(self.client.get("/assets/1/overview").status_code, 200)
        self.assertEqual(self.client.get("/assets/2/overview").status_code, 200)
        comp_res = self.client.get("/assets/4/overview")
        self.assertEqual(comp_res.status_code, 200)
        self.assertEqual(comp_res.json()["legal"]["spv"]["representative_name"], "Tran Thi Rep Private")

    def test_residency_zero_onchain_missing_claim_and_tier_zero_handling(self):
        from unittest.mock import patch

        # Case A: DB residency_country == 0 treated as missing residency claim
        prof6 = self.db.query(InvestorProfile).filter(InvestorProfile.user_id == self.investor_tier1_vn.id).one()
        orig_country = prof6.residency_country
        prof6.residency_country = 0
        self.db.commit()
        try:
            self._as_user(self.investor_tier1_vn)
            res_a = self.client.get("/assets/4/overview")
            self.assertEqual(res_a.status_code, 200)
            inv_a = res_a.json()["investor"]
            self.assertIsNone(inv_a["residency_country"])
            self.assertIsNone(inv_a["foreign"])
            self.assertFalse(inv_a["can_subscribe"])
            self.assertEqual(
                {w["code"]: w["severity"] for w in inv_a["warnings"]}.get("residency_claim_missing"),
                "error",
            )
        finally:
            prof6.residency_country = orig_country
            self.db.commit()

        # Case B: onchainid returns tier=0, country=None -> overrides DB tier=1, country=840
        self._as_user(self.investor_foreign)
        with (
            patch("app.api.asset_overview.onchainid.available", return_value=True),
            patch(
                "app.api.asset_overview.onchainid.status",
                return_value={"identity": "0x" + "a8" * 20, "verified": True, "tier": 0, "country": None, "foreign": False},
            ),
        ):
            res_b = self.client.get("/assets/4/overview")
        self.assertEqual(res_b.status_code, 200)
        inv_b = res_b.json()["investor"]
        self.assertEqual(inv_b["tier"], 0)
        self.assertIsNone(inv_b["residency_country"])
        self.assertIsNone(inv_b["foreign"])
        self.assertFalse(inv_b["can_subscribe"])
        codes_b = {w["code"] for w in inv_b["warnings"]}
        self.assertIn("kyc_not_verified", codes_b)
        self.assertIn("residency_claim_missing", codes_b)

        # Case C: onchainid returns country=0 -> treated as missing residency claim
        with (
            patch("app.api.asset_overview.onchainid.available", return_value=True),
            patch(
                "app.api.asset_overview.onchainid.status",
                return_value={"identity": "0x" + "a8" * 20, "verified": True, "tier": 2, "country": 0, "foreign": False},
            ),
        ):
            res_c = self.client.get("/assets/4/overview")
        self.assertEqual(res_c.status_code, 200)
        inv_c = res_c.json()["investor"]
        self.assertEqual(inv_c["tier"], 2)
        self.assertIsNone(inv_c["residency_country"])
        self.assertIsNone(inv_c["foreign"])
        self.assertFalse(inv_c["can_subscribe"])
        self.assertEqual(
            {w["code"]: w["severity"] for w in inv_c["warnings"]}.get("residency_claim_missing"),
            "error",
        )

        # Case D: missing residency claim when NQ05 is OFF -> non-blocking warning
        o1 = self.db.get(Offering, 1)
        o1.foreign_only = False
        self.db.commit()
        try:
            self._as_user(self.investor_no_residency)
            res_d = self.client.get("/assets/4/overview")
            self.assertEqual(res_d.status_code, 200)
            inv_d = res_d.json()["investor"]
            self.assertTrue(inv_d["can_subscribe"])
            self.assertEqual(
                {w["code"]: w["severity"] for w in inv_d["warnings"]}.get("residency_claim_missing"),
                "warning",
            )
        finally:
            o1.foreign_only = True
            self.db.commit()

    def test_empty_appraisal_value_and_tz_aware_datetime_do_not_crash(self):
        self.db.add(
            Appraisal(
                real_estate_id=4,
                oracle_address="0x" + "0a" * 20,
                asset_address=self.announced_re.token_address,
                appraiser="0x" + "cc" * 20,
                value_usdc="",
                ai_estimate_usdc=str(175_000 * 10**6),
                ai_low_usdc=str(156_000 * 10**6),
                ai_high_usdc=str(196_000 * 10**6),
                model_hash="0x" + "m1" * 31 + "ab",
                report_hash="0x" + "bb" * 32,
                report_cid="QmReportEmpty",
                issued_at=1796000000,
                valid_until=1827536000,
                nonce="2",
                signature="",
                status="pending",
            )
        )
        prof8 = self.db.query(InvestorProfile).filter(InvestorProfile.user_id == self.investor_foreign.id).one()
        prof8.kyc_expires_at = datetime.now(timezone.utc) + timedelta(days=10)
        self.db.commit()

        self._as_user(self.investor_foreign)
        res = self.client.get("/assets/4/overview")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()["investor"]["verified"])


if __name__ == "__main__":
    unittest.main()


class MarketSummaryTests(InvestorOverviewTests):
    """Review fix: market.orderbook_enabled reflects whether the EIP-712 order book is open."""

    def test_orderbook_enabled_for_operating_asset_when_settlement_deployed(self):
        from unittest.mock import patch

        deployments = {"AssetToken": "0x" + "11" * 20, "OrderSettlement": "0x" + "22" * 20}
        with patch("app.api.asset_overview.load_deployments", return_value=deployments):
            self._as_user(self.investor_foreign)
            data = self.client.get("/assets/5/overview").json()
            self.assertTrue(data["market"]["orderbook_enabled"], data["market"])
            self.assertEqual(data["market"]["phase"], "live")
            self.assertIn("open_orders", data["market"])
            self.assertIn("last_trade_price_raw", data["market"])
            self._as_user(None)
            pub = self.client.get("/public/assets/5")
            if pub.status_code == 200 and "market" in pub.json():
                self.assertTrue(pub.json()["market"]["orderbook_enabled"])

    def test_orderbook_disabled_when_settlement_not_deployed(self):
        from unittest.mock import patch

        with patch("app.api.asset_overview.load_deployments", return_value={"AssetToken": "0x" + "11" * 20}), \
                patch("app.api.asset_overview.get_settings") as gs:
            gs.return_value.order_settlement_address = ""
            self._as_user(self.investor_foreign)
            data = self.client.get("/assets/5/overview").json()
            self.assertFalse(data["market"]["orderbook_enabled"])
