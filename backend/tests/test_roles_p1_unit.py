"""P1-08: Application roles (appraiser, property_manager, auditor read-only)."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import (
    AmlAlert,
    AssetDossier,
    AuditSign,
    Base,
    DividendDistribution,
    GovernanceAsset,
    GovernanceProposal,
    InvestorProfile,
    KycApplication,
    Notification,
    Offering,
    RealEstate,
    User,
    get_db,
)
from app.services import workflow as wf
from app.services.auth import create_access_token


class _RoleTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(
            f"sqlite:///{self.tmp.name}",
            connect_args={"check_same_thread": False},
        )
        self.addCleanup(self.engine.dispose)
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))

        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db = self.Session()
        self.addCleanup(self.db.close)

        prev_overrides = dict(app.dependency_overrides)
        self.addCleanup(
            lambda: app.dependency_overrides.clear() or app.dependency_overrides.update(prev_overrides)
        )

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)

        self.users: dict[str, User] = {}
        self.tokens: dict[str, str] = {}
        specs = [
            ("admin", "admin"),
            ("issuer", "issuer"),
            ("compliance", "compliance"),
            ("investorA", "investor"),
            ("investorB", "investor"),
            ("appraiser", "appraiser"),
            ("property_manager", "property_manager"),
            ("auditor", "auditor"),
        ]
        for i, (username, role) in enumerate(specs, start=1):
            u = User(
                username=username,
                display_name=username,
                role_label=role,
                address="0x" + f"{i:040x}",
            )
            self.db.add(u)
            self.db.commit()
            self.db.refresh(u)
            self.users[username] = u
            self.tokens[username] = create_access_token(u, self.db)

    def headers(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[username]}"}

    def _seed_domain(self) -> dict[str, int]:
        now = datetime.utcnow()
        asset = RealEstate(
            title="Can ho P1-08",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="P108",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "aa" * 20,
            valuation="50000000000",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)

        dossier = AssetDossier(
            issuer_id=self.users["issuer"].id,
            state="legal_review",
            title="Ho so P1-08",
            subtype="apartment",
            address="Q1, TP.HCM",
            area_m2=100.0,
            max_supply_tokens=1000,
            legal_checklist={},
            owner_legal={},
            appraisals_json=[],
            terms_draft={},
            real_estate_id=asset.id,
            token_address=asset.token_address,
        )
        self.db.add(dossier)
        self.db.commit()
        self.db.refresh(dossier)

        offering = Offering(
            dossier_id=dossier.id,
            state="draft",
            price_raw="50000000",
            soft_cap_tokens=100,
            hard_cap_tokens=1000,
            opens_at=now + timedelta(days=1),
            closes_at=now + timedelta(days=30),
        )
        self.db.add(offering)

        dist = DividendDistribution(
            real_estate_id=asset.id,
            token_address=asset.token_address,
            period_label="Q4-2026",
            total_amount="100000000",
            distributed_amount="100000000",
            snapshot_block=1,
            eligible_supply="1000000000000000000000",
            recipients_count=1,
            status="open",
            distributed_by=self.users["issuer"].id,
            mode="push",
        )
        self.db.add(dist)

        alert = AmlAlert(
            tx_hash="0x" + "12" * 32,
            log_index=0,
            kind="p2p_transfer",
            wallet=self.users["investorA"].address,
            counterparty=self.users["investorB"].address,
            real_estate_id=asset.id,
            token_address=asset.token_address,
            amount="100",
            cost="5000",
            risk_score=75.0,
            status="open",
        )
        self.db.add(alert)

        sign_row = AuditSign(
            user_id=self.users["admin"].id,
            role_label="admin",
            action="grant:issuer",
            contract="off-chain",
            tx_hash="",
            payload="{}",
        )
        self.db.add(sign_row)

        wf.append_audit(
            self.db,
            entity_type="asset",
            entity_id=dossier.id,
            from_state="draft",
            to_state="submitted",
            actor=self.users["issuer"],
            p={"now": now, "reason": "initial"},
        )

        kyc = KycApplication(
            user_id=self.users["investorA"].id,
            full_name="Nguyen Van A",
            id_number="••••••••1234",
            status="pending",
        )
        self.db.add(kyc)

        notif = Notification(
            user_id=self.users["auditor"].id,
            category="system",
            title="Test",
            message="Test message",
        )
        self.db.add(notif)
        self.db.commit()
        self.db.refresh(offering)
        self.db.refresh(dist)
        self.db.refresh(alert)
        self.db.refresh(kyc)
        self.db.refresh(notif)

        return {
            "asset_id": asset.id,
            "dossier_id": dossier.id,
            "offering_id": offering.id,
            "dist_id": dist.id,
            "alert_id": alert.id,
            "kyc_id": kyc.id,
            "notif_id": notif.id,
        }


class TestAdminAppRoleGrantRevoke(_RoleTestBase):
    @staticmethod
    def _stub_roles_of(admin_addr: str):
        def _fake(address: str) -> dict:
            is_adm = address.lower() == admin_addr.lower()
            return {"admin": is_adm, "compliance": False, "issuer": False}

        return _fake

    def test_admin_grants_and_revokes_three_app_roles(self):
        target = self.users["investorA"]
        fake_roles = self._stub_roles_of(self.users["admin"].address)

        with patch("app.api.admin._roles_of", side_effect=fake_roles):
            for role in ("appraiser", "property_manager", "auditor"):
                with self.subTest(grant_revoke_role=role):
                    res = self.client.post(
                        "/admin/roles/grant",
                        json={"user_id": target.id, "role": role},
                        headers=self.headers("admin"),
                    )
                    self.assertEqual(res.status_code, 200, res.text)
                    body = res.json()
                    self.assertEqual(body["role"], role)
                    self.assertTrue(body["granted"])
                    self.assertEqual(body["role_label"], role)
                    self.assertEqual(body["tx_hashes"], [])
                    self.assertEqual(set(body["roles"].keys()), {"admin", "compliance", "issuer"})

                    self.db.expire_all()
                    refreshed = self.db.get(User, target.id)
                    self.assertEqual(refreshed.role_label, role)
                    audit = (
                        self.db.query(AuditSign)
                        .filter(AuditSign.action == f"grant:{role}")
                        .order_by(AuditSign.id.desc())
                        .first()
                    )
                    self.assertIsNotNone(audit)
                    self.assertEqual(audit.contract, "off-chain")

                    # Revoke each role individually -> returns to investor
                    res_rev = self.client.post(
                        "/admin/roles/revoke",
                        json={"user_id": target.id, "role": role},
                        headers=self.headers("admin"),
                    )
                    self.assertEqual(res_rev.status_code, 200, res_rev.text)
                    self.assertFalse(res_rev.json()["granted"])
                    self.assertEqual(res_rev.json()["role_label"], "investor")
                    self.db.expire_all()
                    self.assertEqual(self.db.get(User, target.id).role_label, "investor")
                    rev_audit = (
                        self.db.query(AuditSign)
                        .filter(AuditSign.action == f"revoke:{role}")
                        .order_by(AuditSign.id.desc())
                        .first()
                    )
                    self.assertIsNotNone(rev_audit)

            # Idempotent second revoke
            res_rev2 = self.client.post(
                "/admin/roles/revoke",
                json={"user_id": target.id, "role": "auditor"},
                headers=self.headers("admin"),
            )
            self.assertEqual(res_rev2.status_code, 200, res_rev2.text)
            self.assertEqual(res_rev2.json()["role_label"], "investor")

    def test_sod_conflict_with_onchain_roles_and_fail_closed_on_rpc_error(self):
        # 1) DB role_label is issuer or compliance -> 400 on both grant and revoke
        for onchain_user in ("issuer", "compliance"):
            u = self.users[onchain_user]
            with patch(
                "app.api.admin._roles_of",
                return_value={"admin": False, "compliance": False, "issuer": False},
            ):
                for op in ("grant", "revoke"):
                    r = self.client.post(
                        f"/admin/roles/{op}",
                        json={"user_id": u.id, "role": "auditor"},
                        headers=self.headers("admin"),
                    )
                    self.assertEqual(r.status_code, 400, f"{onchain_user} {op}: {r.text}")

        # 2) On-chain role holds admin / issuer / compliance even if DB role_label is investor -> 400
        inv = self.users["investorA"]
        for chain_flags in (
            {"admin": True, "compliance": False, "issuer": False},
            {"admin": False, "compliance": False, "issuer": True},
            {"admin": False, "compliance": True, "issuer": False},
        ):
            with patch("app.api.admin._roles_of", return_value=chain_flags):
                for op in ("grant", "revoke"):
                    r = self.client.post(
                        f"/admin/roles/{op}",
                        json={"user_id": inv.id, "role": "appraiser"},
                        headers=self.headers("admin"),
                    )
                    self.assertEqual(r.status_code, 400, f"flags={chain_flags} {op}: {r.text}")

        # 3) Fail-closed: RPC failure returns 503 and does not mutate DB role_label
        with patch("app.api.admin._roles_of", side_effect=RuntimeError("rpc down")):
            for op in ("grant", "revoke"):
                r = self.client.post(
                    f"/admin/roles/{op}",
                    json={"user_id": inv.id, "role": "auditor"},
                    headers=self.headers("admin"),
                )
                self.assertEqual(r.status_code, 503, f"rpc down {op}: {r.text}")
        # 4) Bidirectional SoD: granting on-chain issuer/compliance onto app-role user -> 400
        for app_user in ("appraiser", "property_manager", "auditor"):
            u = self.users[app_user]
            with patch(
                "app.api.admin._roles_of",
                return_value={"admin": False, "compliance": False, "issuer": False},
            ):
                for onchain_role in ("issuer", "compliance"):
                    r = self.client.post(
                        "/admin/roles/grant",
                        json={"user_id": u.id, "role": onchain_role},
                        headers=self.headers("admin"),
                    )
                    self.assertEqual(r.status_code, 400, f"{app_user} <- {onchain_role}: {r.text}")

        self.db.expire_all()
        self.assertEqual(self.db.get(User, inv.id).role_label, "investor")

    def test_admin_cannot_receive_or_revoke_app_roles_and_non_admin_forbidden(self):
        fake_roles = self._stub_roles_of(self.users["admin"].address)
        with patch("app.api.admin._roles_of", side_effect=fake_roles):
            for op in ("grant", "revoke"):
                r = self.client.post(
                    f"/admin/roles/{op}",
                    json={"user_id": self.users["admin"].id, "role": "auditor"},
                    headers=self.headers("admin"),
                )
                self.assertEqual(r.status_code, 400, r.text)

            for caller in ("issuer", "compliance", "investorA", "appraiser", "property_manager", "auditor"):
                r = self.client.post(
                    "/admin/roles/grant",
                    json={"user_id": self.users["investorB"].id, "role": "appraiser"},
                    headers=self.headers(caller),
                )
                self.assertEqual(r.status_code, 403, f"caller={caller}: {r.text}")

            bad = self.client.post(
                "/admin/roles/grant",
                json={"user_id": self.users["investorB"].id, "role": "superadmin"},
                headers=self.headers("admin"),
            )
            self.assertEqual(bad.status_code, 422, bad.text)

    def test_list_roles_keeps_three_onchain_keys_and_allows_auditor(self):
        fake_roles = self._stub_roles_of(self.users["admin"].address)
        with patch("app.api.admin._roles_of", side_effect=fake_roles):
            for caller in ("admin", "auditor"):
                res = self.client.get("/admin/roles", headers=self.headers(caller))
                self.assertEqual(res.status_code, 200, res.text)
                rows = res.json()
                by_name = {r["username"]: r for r in rows}
                self.assertEqual(set(by_name["admin"]["roles"].keys()), {"admin", "compliance", "issuer"})
                self.assertTrue(by_name["admin"]["roles"]["admin"])
                self.assertEqual(by_name["appraiser"]["role_label"], "appraiser")
                self.assertEqual(by_name["property_manager"]["role_label"], "property_manager")
                self.assertEqual(by_name["auditor"]["role_label"], "auditor")


class TestAuditorReadOnly(_RoleTestBase):
    def test_auditor_can_read_audit_sync_dossiers_and_exports(self):
        ids = self._seed_domain()
        fake_roles = lambda addr: {  # noqa: E731
            "admin": addr.lower() == self.users["admin"].address.lower(),
            "compliance": False,
            "issuer": False,
        }
        fake_token = SimpleNamespace(
            functions=SimpleNamespace(isFrozen=lambda addr: SimpleNamespace(call=lambda: False))
        )
        fake_ms = SimpleNamespace(address="0x" + "cc" * 20)
        with (
            patch("app.api.admin._roles_of", side_effect=fake_roles),
            patch("app.api.admin.get_web3", side_effect=RuntimeError("offline")),
            patch(
                "app.services.audit_anchor.verify",
                return_value={"chain_ok": True, "entries": 1, "anchored": None, "history": []},
            ),
            patch("app.services.offerings.sync", return_value=[]),
            patch("app.api.dividends._try_sync", return_value=None),
            patch("app.api.rules._default_marketplace", return_value="0x" + "bb" * 20),
            patch(
                "app.api.rules._payload",
                side_effect=lambda row, escrow=None: {"asset_id": row.id, "title": row.title},
            ),
            patch("app.api.export.asset_token", return_value=fake_token),
            patch("app.api.export.get_web3", return_value=SimpleNamespace(eth=SimpleNamespace(block_number=10))),
            patch("app.api.export.holders_at", return_value={self.users["investorA"].address: 10**18}),
            patch("app.api.export.with_escrow_owners", side_effect=lambda b, *_a: b),
            patch("app.api.governance.gov.require_available", return_value=None),
            patch("app.api.governance.gov.multisig", return_value=fake_ms),
            patch("app.api.governance._sync", return_value=None),
        ):
            read_routes = [
                "/auth/me",
                "/admin/overview",
                "/admin/roles",
                "/system/audit",
                "/system/sync-status",
                "/system/network",
                "/workflow/audit",
                "/workflow/audit/verify",
                "/workflow/audit/anchor",
                "/workflow/dossiers",
                f"/workflow/dossiers/{ids['dossier_id']}",
                f"/workflow/dossiers/{ids['dossier_id']}/completeness",
                f"/workflow/dossiers/{ids['dossier_id']}/documents",
                f"/workflow/offerings/{ids['offering_id']}",
                f"/workflow/kyc/{self.users['investorA'].id}",
                "/export/audit.csv",
                "/export/assets.csv",
                "/export/sales.csv",
                "/export/listings.csv",
                "/export/aml-alerts.csv",
                f"/export/dividends/{ids['dist_id']}.csv",
                f"/export/holders/{ids['asset_id']}.csv",
                "/dividends",
                f"/dividends/{ids['dist_id']}",
                "/compliance/aml/alerts",
                f"/compliance/aml/alerts/{ids['alert_id']}",
                "/compliance/forced-transfers",
                "/rules",
                "/governance/multisig/transactions",
                "/valuation/model",
                "/valuation/assets",
            ]
            for path in read_routes:
                with self.subTest(get_path=path):
                    r = self.client.get(path, headers=self.headers("auditor"))
                    self.assertEqual(r.status_code, 200, f"GET {path} -> {r.status_code}: {r.text}")

    def test_auditor_get_endpoints_do_not_trigger_sync_or_db_writes(self):
        ids = self._seed_domain()
        # Mark offering as chain-backed so /offerings/{oid} & /offerings resolve it
        offering = self.db.get(Offering, ids["offering_id"])
        offering.chain_offering_id = 1
        offering.state = "open"
        self.db.commit()

        # Seed a merkle distribution and a governance proposal as well
        merkle_dist = DividendDistribution(
            real_estate_id=ids["asset_id"],
            token_address="0x" + "aa" * 20,
            period_label="Q1-2027-Merkle",
            total_amount="100000000",
            distributed_amount="100000000",
            snapshot_block=2,
            eligible_supply="1000000000000000000000",
            recipients_count=1,
            status="open",
            distributed_by=self.users["issuer"].id,
            mode="merkle",
        )
        ga = GovernanceAsset(
            real_estate_id=ids["asset_id"],
            token_address="0x" + "aa" * 20,
            governor_address="0x" + "dd" * 20,
            timelock_address="0x" + "ee" * 20,
            record_address="0x" + "ff" * 20,
            factory_address="0x" + "11" * 20,
        )
        self.db.add_all([merkle_dist, ga])
        self.db.commit()
        self.db.refresh(merkle_dist)

        prop = GovernanceProposal(
            real_estate_id=ids["asset_id"],
            governor_address=ga.governor_address,
            proposal_id="12345",
            proposer=self.users["issuer"].address,
            description="# Test proposal",
            targets_json="[]",
            values_json="[]",
            calldatas_json="[]",
            actions_json="[]",
            vote_start=1,
            vote_end=100,
        )
        existing_prof = InvestorProfile(
            user_id=self.users["investorA"].id,
            kyc_status="approved",
            tier=2,
            residency_country=704,
            rejection_count=0,
        )
        self.db.add_all([prop, existing_prof])
        self.db.commit()
        self.db.refresh(prop)

        fake_ms = SimpleNamespace(address="0x" + "cc" * 20)
        m_div_sync = MagicMock()
        m_wf_off_sync = MagicMock()
        m_off_sync = MagicMock()
        m_gov_sync = MagicMock()

        fake_token = SimpleNamespace(
            functions=SimpleNamespace(getVotes=lambda _addr: SimpleNamespace(call=lambda: 0))
        )
        with (
            patch("app.api.dividends._try_sync", m_div_sync),
            patch("app.api.workflow.offering_svc.sync", m_wf_off_sync),
            patch("app.api.offerings.svc.sync", m_off_sync),
            patch("app.api.offerings._view", return_value={"id": offering.id, "state": "open"}),
            patch("app.api.governance._sync", m_gov_sync),
            patch("app.api.governance.gov.require_available", return_value=None),
            patch("app.api.governance.gov.governance_available", return_value=False),
            patch("app.api.governance.gov.multisig", return_value=fake_ms),
            patch("app.api.governance.gov.token_supports_votes", return_value=True),
            patch(
                "app.api.governance.gov.asset_live",
                return_value={"treasury_musdc": "0", "votable_supply": "0"},
            ),
            patch("app.api.governance.asset_token", return_value=fake_token),
            patch("app.api.governance._proposal_out", return_value={"id": prop.id, "state": "Active"}),
        ):
            for path in (
                "/dividends",
                f"/dividends/{ids['dist_id']}",
                f"/dividends/{merkle_dist.id}",
                "/dividends/mine",
                f"/workflow/offerings/{ids['offering_id']}",
                "/offerings",
                f"/offerings/{ids['offering_id']}",
                "/governance/overview",
                "/governance/multisig/transactions",
                "/governance/assets",
                "/governance/proposals",
                f"/governance/proposals/{prop.id}",
            ):
                r = self.client.get(path, headers=self.headers("auditor"))
                self.assertEqual(r.status_code, 200, f"GET {path} -> {r.status_code}: {r.text}")

        m_div_sync.assert_not_called()
        m_wf_off_sync.assert_not_called()
        m_off_sync.assert_not_called()
        m_gov_sync.assert_not_called()

        # Verify GET /workflow/kyc/{uid} does not insert InvestorProfile and exposes no PII (both existing and missing)
        self.assertEqual(self.db.query(InvestorProfile).count(), 1)
        for uid in (self.users["investorA"].id, self.users["investorB"].id):
            kyc_r = self.client.get(f"/workflow/kyc/{uid}", headers=self.headers("auditor"))
            self.assertEqual(kyc_r.status_code, 200, kyc_r.text)
            kyc_body = kyc_r.json()
            self.assertEqual(kyc_body["allowed_transitions"], [])
            for pii_key in ("id_number", "cccd", "cccd_enc", "selfie_enc", "full_name", "email"):
                self.assertNotIn(pii_key, kyc_body)
        self.db.expire_all()
        self.assertEqual(self.db.query(InvestorProfile).count(), 1)

    def test_every_mutating_route_in_app_rejects_auditor_with_403(self):
        public_auth_writes = {
            ("POST", "/auth/login"),
            ("POST", "/auth/logout"),
            ("POST", "/auth/register"),
        }
        # P2-06 exception (document in PR): P1 required auditor 403 on all POST writes;
        # period-report countersign needs POST /operations/period-reports/{id}/sign.
        auditor_sign_allowlist = {
            ("POST", "/operations/period-reports/{report_id}/sign"),
        }

        def _fill_path(path: str) -> str:
            def _sub(match):
                name = match.group(1)
                if "address" in name or name in ("wallet",):
                    return "0x" + "11" * 20
                if name in ("cid", "public_id", "tx_hash"):
                    return "bafytest"
                return "1"

            return re.sub(r"\{([^}]+)\}", _sub, path)

        def _collect_mutating_routes() -> set[tuple[str, str]]:
            found: set[tuple[str, str]] = set()
            for r in app.routes:
                candidates = [r] if isinstance(r, APIRoute) else (r.effective_candidates() if hasattr(r, "effective_candidates") else [])
                for c in candidates:
                    if not isinstance(c, APIRoute):
                        continue
                    for m in (c.methods or set()) & {"POST", "PUT", "PATCH", "DELETE"}:
                        found.add((m, c.path))
            for route_path, ops in app.openapi().get("paths", {}).items():
                for method_name in ops:
                    m = method_name.upper()
                    if m in {"POST", "PUT", "PATCH", "DELETE"}:
                        found.add((m, route_path))
            return found - public_auth_writes - auditor_sign_allowlist

        mutating = sorted(_collect_mutating_routes())
        self.assertGreaterEqual(len(mutating), 70)
        for method, route_path in mutating:
            url = _fill_path(route_path)
            with self.subTest(method=method, route=route_path):
                res = self.client.request(method, url, headers=self.headers("auditor"))
                self.assertEqual(
                    res.status_code,
                    403,
                    f"{method} {route_path} ({url}) -> {res.status_code}: {res.text}",
                )

    def test_auditor_forbidden_on_sensitive_kyc_pii(self):
        ids = self._seed_domain()
        for path in (f"/kyc/{ids['kyc_id']}/identity", f"/kyc/{ids['kyc_id']}/selfie"):
            r = self.client.get(path, headers=self.headers("auditor"))
            self.assertEqual(r.status_code, 403, f"GET {path} -> {r.status_code}: {r.text}")

    def test_auditor_rejected_with_403_on_all_write_endpoints(self):
        ids = self._seed_domain()
        write_cases: list[tuple[str, str, dict | None]] = [
            ("POST", "/admin/roles/grant", {"user_id": self.users["investorA"].id, "role": "issuer"}),
            ("POST", "/admin/roles/revoke", {"user_id": self.users["investorA"].id, "role": "issuer"}),
            ("POST", f"/admin/assets/{ids['asset_id']}/pause", None),
            ("POST", f"/admin/assets/{ids['asset_id']}/unpause", None),
            ("POST", "/assets", {"title": "X", "subtype": "apartment", "location": "Q1", "symbol": "XXX"}),
            ("POST", "/assets/drafts", {"title": "X", "subtype": "apartment", "location": "Q1", "symbol": "XXX"}),
            ("PUT", f"/assets/drafts/{ids['asset_id']}", {"title": "X", "subtype": "apartment", "location": "Q1", "symbol": "XXX"}),
            ("DELETE", f"/assets/{ids['asset_id']}", None),
            ("POST", f"/assets/{ids['asset_id']}/valuation", {"valuation": "1000000"}),
            ("POST", f"/assets/{ids['asset_id']}/transfer", {"to": self.users["investorA"].address, "amount": "1"}),
            ("POST", f"/assets/{ids['asset_id']}/documents/deed", None),
            ("POST", "/workflow/dossiers", {"title": "New Dossier"}),
            ("PATCH", f"/workflow/dossiers/{ids['dossier_id']}", {"title": "Edited"}),
            ("PUT", f"/workflow/dossiers/{ids['dossier_id']}/spv", {"name": "SPV"}),
            ("PUT", f"/workflow/dossiers/{ids['dossier_id']}/legal-review", {"checklist": {}}),
            ("POST", f"/workflow/dossiers/{ids['dossier_id']}/transitions", {"to": "listing_review"}),
            ("POST", f"/workflow/dossiers/{ids['dossier_id']}/tokenize", {"symbol": "TKN"}),
            ("POST", f"/workflow/dossiers/{ids['dossier_id']}/offerings", {"soft_cap_tokens": 10, "hard_cap_tokens": 100}),
            ("POST", "/workflow/audit/anchor", None),
            ("POST", "/offerings/sync", None),
            ("POST", f"/offerings/{ids['offering_id']}/subscribe", {"amount": "10"}),
            ("POST", f"/offerings/{ids['offering_id']}/finalize", None),
            ("POST", f"/offerings/{ids['offering_id']}/settle", None),
            ("POST", f"/offerings/{ids['offering_id']}/resolve-held", {"investor": self.users["investorA"].address, "allocate": True}),
            ("POST", "/kyc/submit", {"full_name": "Test", "id_number": "123456789"}),
            ("POST", f"/kyc/{ids['kyc_id']}/approve", None),
            ("POST", f"/kyc/{ids['kyc_id']}/reject", None),
            ("POST", "/kyc/freeze", {"asset_id": ids["asset_id"], "user_id": self.users["investorA"].id, "frozen": True}),
            ("POST", "/kyc/nationality", {"user_id": self.users["investorA"].id, "foreign": False}),
            ("PUT", f"/rules/{ids['asset_id']}", {"foreign_cap_bps": 3000, "max_holders": 50, "lockup_seconds": 0}),
            ("PUT", f"/rules/{ids['asset_id']}/foreign-only", {"foreign_only": True}),
            ("PUT", f"/rules/{ids['asset_id']}/trusted-escrow", {"escrow": self.users["admin"].address, "trusted": True}),
            ("POST", "/compliance/forced-transfer", {"asset_id": ids["asset_id"], "from_address": self.users["investorA"].address, "to_address": self.users["investorB"].address, "amount": "1", "reason": "valid reason"}),
            ("POST", "/compliance/aml/index", None),
            ("POST", "/compliance/aml/score", None),
            ("POST", f"/compliance/aml/alerts/{ids['alert_id']}/dismiss", {"note": "x"}),
            ("POST", f"/compliance/aml/alerts/{ids['alert_id']}/escalate", {"note": "x"}),
            ("POST", f"/compliance/aml/alerts/{ids['alert_id']}/freeze", {"note": "x"}),
            ("POST", "/sales", {"asset_id": ids["asset_id"], "price_per_token": "50000000", "amount": "10"}),
            ("POST", f"/sales/{ids['asset_id']}/buy", {"amount": "1"}),
            ("POST", f"/sales/{ids['asset_id']}/close", None),
            ("POST", "/market/listings", {"asset_id": ids["asset_id"], "amount": "1", "price_per_token": "50000000"}),
            ("POST", "/market/listings/1/buy", {"amount": "1"}),
            ("POST", "/market/listings/1/cancel", None),
            ("PUT", "/market/fee", {"fee_bps": 50}),
            ("POST", "/dividends/distribute", {"asset_id": ids["asset_id"], "total_amount": "1000", "period_label": "Q1"}),
            ("POST", "/dividends/merkle", {"asset_id": ids["asset_id"], "total_amount": "1000", "period_label": "Q1"}),
            ("POST", f"/dividends/{ids['dist_id']}/claim", None),
            ("POST", f"/dividends/{ids['dist_id']}/reclaim", None),
            ("POST", "/dividends/sync", None),
            ("POST", f"/governance/assets/{ids['asset_id']}/enable", None),
            ("POST", "/governance/proposals", {"asset_id": ids["asset_id"], "description": "x", "actions": []}),
            ("POST", "/governance/proposals/1/vote", {"support": 1}),
            ("POST", "/governance/proposals/1/queue", None),
            ("POST", "/governance/proposals/1/execute", None),
            ("POST", "/governance/sync", None),
            ("POST", "/governance/lab/advance", {"blocks": 1}),
            ("POST", "/governance/multisig/transactions", {"action": "pause", "asset_id": ids["asset_id"]}),
            ("POST", "/governance/admin/handover", None),
            ("POST", "/valuation/estimate", {"asset_id": ids["asset_id"], "inputs": {}}),
            ("POST", "/valuation/appraisers", {"address": self.users["appraiser"].address, "license_id": "LIC-1"}),
            ("POST", "/valuation/appraisals/prepare", {"asset_id": ids["asset_id"], "ai_valuation_id": 1, "value_usdc": "1000000", "appraiser": self.users["appraiser"].address}),
            ("POST", "/valuation/appraisals/1/signature", {"signature": "0x" + "00" * 65}),
            ("POST", "/valuation/appraisals/sign", {"asset_id": ids["asset_id"], "ai_valuation_id": 1, "value_usdc": "1000000", "appraiser_index": 0}),
            ("POST", f"/valuation/assets/{ids['asset_id']}/relay", None),
            ("POST", f"/valuation/assets/{ids['asset_id']}/sync-token", None),
            ("POST", "/system/reconcile", None),
            ("POST", "/payments/otp", {"tx_type": "PRIMARY_BUY", "target_id": ids["asset_id"], "amount": "1"}),
            ("POST", "/usdc/faucet", {"amount": "1000000"}),
            ("PUT", "/auth/me", {"email": "auditor@example.com"}),
            ("POST", "/notifications/read-all", None),
            ("POST", f"/notifications/{ids['notif_id']}/read", None),
            ("POST", "/wallet/actions/abc/confirm", {"tx_hash": "0x" + "11" * 32}),
            ("POST", f"/assets/{ids['asset_id']}/documents/bafy/sign", {"purpose": "ISSUER_ATTEST"}),
            ("POST", f"/sales/{ids['asset_id']}/ack", {"amount": "1"}),
        ]
        for method, path, body in write_cases:
            with self.subTest(method=method, path=path):
                res = self.client.request(method, path, json=body, headers=self.headers("auditor"))
                self.assertEqual(res.status_code, 403, f"{method} {path} -> {res.status_code}: {res.text}")

    def test_auditor_can_logout(self):
        hdrs = self.headers("auditor")
        r = self.client.post("/auth/logout", headers=hdrs)
        self.assertEqual(r.status_code, 200, r.text)
        me = self.client.get("/auth/me", headers=hdrs)
        self.assertEqual(me.status_code, 401, me.text)


class TestAppraiserAndPropertyManager(_RoleTestBase):
    def test_appraiser_read_and_sign_permissions(self):
        ids = self._seed_domain()
        h = self.headers("appraiser")

        for path in ("/workflow/dossiers", f"/workflow/dossiers/{ids['dossier_id']}", "/valuation/model", "/valuation/assets"):
            r = self.client.get(path, headers=h)
            self.assertEqual(r.status_code, 200, f"GET {path} -> {r.status_code}: {r.text}")

        # Passes require_role("admin", "issuer", "compliance", "appraiser") and reaches validation (400, not 403)
        r_sign = self.client.post(
            "/valuation/appraisals/sign",
            json={"asset_id": ids["asset_id"], "ai_valuation_id": 1, "value_usdc": "1000000", "appraiser_index": 999},
            headers=h,
        )
        self.assertEqual(r_sign.status_code, 400, r_sign.text)

        # Valuation AI estimate + prepare + relay pass RBAC for appraiser
        r_est = self.client.post(
            "/valuation/estimate",
            json={
                "asset_id": ids["asset_id"],
                "inputs": {
                    "property_type": "apartment",
                    "province": "Hồ Chí Minh",
                    "district": "Quận 1",
                    "area_m2": 80,
                    "legal_status": "so_do_hong",
                },
            },
            headers=h,
        )
        self.assertEqual(r_est.status_code, 200, r_est.text)

        r_prep = self.client.post(
            "/valuation/appraisals/prepare",
            json={"asset_id": ids["asset_id"], "ai_valuation_id": r_est.json()["id"], "value_usdc": "1000000"},
            headers=h,
        )
        self.assertEqual(r_prep.status_code, 400, r_prep.text)

        with patch("app.api.valuation.O.oracle", return_value=SimpleNamespace(address="0x" + "dd" * 20)), patch(
            "app.api.valuation.O.head_timestamp", return_value=1_800_000_000
        ):
            r_relay = self.client.post(f"/valuation/assets/{ids['asset_id']}/relay", headers=h)
            self.assertEqual(r_relay.status_code, 409, r_relay.text)

        for method, path, body in [
            ("POST", "/admin/roles/grant", {"user_id": self.users["investorA"].id, "role": "issuer"}),
            ("POST", "/workflow/dossiers", {"title": "Blocked"}),
            ("PUT", f"/workflow/dossiers/{ids['dossier_id']}/appraisals", {"appraisals": []}),
            ("POST", "/valuation/appraisers", {"address": self.users["appraiser"].address, "license_id": "LIC-1"}),
            ("POST", f"/kyc/{ids['kyc_id']}/approve", None),
            ("POST", f"/valuation/assets/{ids['asset_id']}/sync-token", None),
            ("GET", "/system/audit", None),
        ]:
            r = self.client.request(method, path, json=body, headers=h)
            self.assertEqual(r.status_code, 403, f"{method} {path} -> {r.status_code}: {r.text}")

    def test_property_manager_placeholder_permissions(self):
        ids = self._seed_domain()
        h = self.headers("property_manager")

        for path in ("/auth/me", "/assets", "/system/network"):
            r = self.client.get(path, headers=h)
            self.assertEqual(r.status_code, 200, f"GET {path} -> {r.status_code}: {r.text}")

        for method, path, body in [
            ("GET", "/system/audit", None),
            ("POST", "/admin/roles/grant", {"user_id": self.users["investorA"].id, "role": "issuer"}),
            ("POST", "/workflow/dossiers", {"title": "Blocked"}),
            ("POST", "/kyc/freeze", {"asset_id": ids["asset_id"], "user_id": self.users["investorA"].id, "frozen": True}),
            ("POST", "/valuation/appraisals/sign", {"asset_id": ids["asset_id"], "ai_valuation_id": 1, "value_usdc": "1000000", "appraiser_index": 0}),
        ]:
            r = self.client.request(method, path, json=body, headers=h)
            self.assertEqual(r.status_code, 403, f"{method} {path} -> {r.status_code}: {r.text}")


if __name__ == "__main__":
    unittest.main()
