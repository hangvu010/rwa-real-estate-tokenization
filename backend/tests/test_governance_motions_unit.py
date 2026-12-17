"""P2-07: business governance motions — templates, second, discussion, cooldown (offline)."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import Base, GovernanceAsset, GovernanceProposal, RealEstate, StateTransition, User, get_db
from app.services import governance_motions as motions
from app.services.auth import create_access_token


class GovernanceMotionsUnitTest(unittest.TestCase):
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
            ("issuer", "issuer"),
            ("investor_a", "investor"),
            ("investor_b", "investor"),
            ("compliance", "compliance"),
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

        asset = RealEstate(
            title="Can ho P2-07",
            subtype="apartment",
            location="Q7",
            symbol="P207",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "aa" * 20,
            valuation="50000000000",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        self.asset_id = asset.id

        ga = GovernanceAsset(
            real_estate_id=asset.id,
            token_address=asset.token_address,
            governor_address="0x" + "bb" * 20,
            timelock_address="0x" + "cc" * 20,
            record_address="0x" + "dd" * 20,
            factory_address="0x" + "ee" * 20,
        )
        self.db.add(ga)
        self.db.commit()

        # Treat investor_a / investor_b as holders; issuer allowed by role.
        self.holder_patch = patch(
            "app.services.governance_motions.is_token_holder",
            side_effect=lambda ga, addr: (addr or "").lower()
            in {
                self.users["investor_a"].address.lower(),
                self.users["investor_b"].address.lower(),
            },
        )
        self.holder_patch.start()
        self.addCleanup(self.holder_patch.stop)

    def headers(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[username]}"}

    def test_tables_and_columns_exist(self):
        tables = set(sa_inspect(self.engine).get_table_names())
        self.assertIn("proposal_comments", tables)
        self.assertIn("proposal_seconds", tables)
        cols = {c["name"] for c in sa_inspect(self.engine).get_columns("governance_proposals")}
        for name in ("template", "stage", "second_deadline", "payload_json", "similarity_key"):
            self.assertIn(name, cols)

    def test_create_six_templates_as_draft(self):
        h = self.headers("investor_a")
        payloads = {
            "sell_asset": {"note": "sell"},
            "major_renovation": {"note": "reno", "budget_raw": "1000"},
            "change_manager": {"manager": "0x" + "11" * 20, "manager_name": "ABC"},
            "change_rent": {"new_rent_raw": "20000000"},
            "accept_buyback": {"buyback_price_raw": "1000000"},
            "new_issuance": {"additional_supply": "500"},
            "confirm_sale": {"note": "sold"},
        }
        for tmpl in motions.TEMPLATES:
            r = self.client.post(
                "/governance/motions",
                json={
                    "asset_id": self.asset_id,
                    "template": tmpl,
                    "title": f"De xuat {tmpl}",
                    "body": "Mo ta",
                    "payload": payloads[tmpl],
                },
                headers=h,
            )
            self.assertEqual(r.status_code, 200, r.text)
            body = r.json()
            self.assertEqual(body["template"], tmpl)
            self.assertEqual(body["stage"], "draft")
            self.assertIn("threshold", body)

    def test_change_manager_requires_manager_at_create(self):
        h = self.headers("investor_a")
        r = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "change_manager",
                "title": "Doi quan ly thieu vi",
                "payload": {},
            },
            headers=h,
        )
        self.assertEqual(r.status_code, 400, r.text)

    def test_non_holder_cannot_second(self):
        h_a = self.headers("investor_a")
        h_iss = self.headers("issuer")
        # Issuer is not a token holder under our patch
        created = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "sell_asset",
                "title": "Ban de second",
                "payload": {},
            },
            headers=h_a,
        )
        mid = created.json()["id"]
        self.client.post(f"/governance/motions/{mid}/submit", headers=h_a)
        denied = self.client.post(f"/governance/motions/{mid}/second", headers=h_iss)
        self.assertEqual(denied.status_code, 403, denied.text)

    def test_onchain_proposal_list_ignores_motion_placeholders(self):
        h = self.headers("investor_a")
        created = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "sell_asset",
                "title": "Draft khong duoc lot proposals",
                "payload": {},
            },
            headers=h,
        )
        self.assertEqual(created.status_code, 200, created.text)
        with patch("app.api.governance.gov.require_available"), patch(
            "app.api.governance._sync", return_value=None
        ), patch(
            "app.api.governance._proposal_out",
            side_effect=AssertionError("motion placeholder must not reach _proposal_out"),
        ):
            # Empty on-chain list is fine; must not crash / must not call _proposal_out for motion:
            listed = self.client.get("/governance/proposals", headers=h)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json(), [])

    def test_submit_second_discussion_comments_and_expire(self):
        h_a = self.headers("investor_a")
        h_b = self.headers("investor_b")
        h_iss = self.headers("issuer")

        created = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "major_renovation",
                "title": "Sua thang may",
                "payload": {"budget_raw": "1500000000", "quote_raw": "1500000000"},
            },
            headers=h_a,
        )
        self.assertEqual(created.status_code, 200, created.text)
        mid = created.json()["id"]

        bad_second = self.client.post(f"/governance/motions/{mid}/second", headers=h_b)
        self.assertEqual(bad_second.status_code, 409, bad_second.text)

        submitted = self.client.post(f"/governance/motions/{mid}/submit", headers=h_a)
        self.assertEqual(submitted.status_code, 200, submitted.text)
        self.assertEqual(submitted.json()["stage"], "awaiting_second")
        self.assertIsNotNone(submitted.json()["second_deadline"])

        self_second = self.client.post(f"/governance/motions/{mid}/second", headers=h_a)
        self.assertEqual(self_second.status_code, 403, self_second.text)

        seconded = self.client.post(f"/governance/motions/{mid}/second", headers=h_b)
        self.assertEqual(seconded.status_code, 200, seconded.text)
        self.assertEqual(seconded.json()["stage"], "discussion")
        self.assertIsNotNone(seconded.json()["discussion_ends_at"])

        comment = self.client.post(
            f"/governance/motions/{mid}/comments",
            json={"body": "Can xem bao gia chi tiet"},
            headers=h_b,
        )
        self.assertEqual(comment.status_code, 200, comment.text)
        issuer_reply = self.client.post(
            f"/governance/motions/{mid}/comments",
            json={"body": "Issuer se bo sung bao gia trong 24h"},
            headers=h_iss,
        )
        self.assertEqual(issuer_reply.status_code, 200, issuer_reply.text)
        listed = self.client.get(f"/governance/motions/{mid}/comments", headers=h_a)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 2)

        # Expire path: new motion awaiting second past deadline
        created2 = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "change_rent",
                "title": "Tang gia thue",
                "payload": {"new_rent_raw": "20000000"},
            },
            headers=h_a,
        )
        mid2 = created2.json()["id"]
        self.client.post(f"/governance/motions/{mid2}/submit", headers=h_a)
        row = self.db.get(GovernanceProposal, mid2)
        row.second_deadline = datetime.utcnow() - timedelta(hours=1)
        self.db.commit()
        got = self.client.get(f"/governance/motions/{mid2}", headers=h_a)
        self.assertEqual(got.status_code, 200, got.text)
        self.assertEqual(got.json()["stage"], "expired")

        audits = self.db.query(StateTransition).filter(StateTransition.entity_type == "governance_motion").all()
        self.assertGreaterEqual(len(audits), 3)

    def test_similar_proposal_cooldown_409(self):
        h = self.headers("investor_a")
        payload = {"manager": "0x" + "11" * 20, "manager_name": "ABC"}
        first = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "change_manager",
                "title": "Doi quan ly lan 1",
                "payload": payload,
            },
            headers=h,
        )
        self.assertEqual(first.status_code, 200, first.text)
        mid = first.json()["id"]
        self.client.post(f"/governance/motions/{mid}/submit", headers=h)
        row = self.db.get(GovernanceProposal, mid)
        row.stage = "rejected"
        row.updated_at = datetime.utcnow()
        self.db.commit()

        again = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "change_manager",
                "title": "Doi quan ly lan 2",
                "payload": payload,
            },
            headers=h,
        )
        self.assertEqual(again.status_code, 409, again.text)
        detail = again.json()["detail"]
        if isinstance(detail, dict):
            self.assertEqual(detail.get("code"), "similar_proposal_cooldown")
        else:
            self.assertIn("90", str(detail))

    def test_cooldown_after_lazy_expire_without_opening(self):
        """Awaiting-second past 7 days → expire on create of similar → 409 even if nobody GET the old one."""
        h = self.headers("investor_a")
        payload = {"new_rent_raw": "15000000"}
        first = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "change_rent",
                "title": "Tang gia thue A",
                "payload": payload,
            },
            headers=h,
        )
        mid = first.json()["id"]
        self.client.post(f"/governance/motions/{mid}/submit", headers=h)
        row = self.db.get(GovernanceProposal, mid)
        row.second_deadline = datetime.utcnow() - timedelta(days=1)
        # Keep stage awaiting_second — expire only when assert_no_similar_cooldown runs.
        self.db.commit()

        again = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "change_rent",
                "title": "Tang gia thue B",
                "payload": payload,
            },
            headers=h,
        )
        self.assertEqual(again.status_code, 409, again.text)
        self.db.refresh(row)
        self.assertEqual(row.stage, "expired")

    def test_cooldown_allows_recreate_after_91_days(self):
        """Rejected > 90 days ago must not be refreshed by sync; recreate is allowed."""
        h = self.headers("investor_a")
        payload = {"manager": "0x" + "22" * 20, "manager_name": "XYZ"}
        first = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "change_manager",
                "title": "Doi quan ly cu",
                "payload": payload,
            },
            headers=h,
        )
        mid = first.json()["id"]
        row = self.db.get(GovernanceProposal, mid)
        row.stage = "rejected"
        row.proposal_id = "999001"  # looks on-chain
        row.updated_at = datetime.utcnow() - timedelta(days=91)
        frozen = row.updated_at
        self.db.commit()

        # Listing/get must not bump updated_at on terminal rejected.
        listed = self.client.get("/governance/motions", headers=h)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.db.refresh(row)
        self.assertEqual(row.updated_at, frozen)

        again = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "change_manager",
                "title": "Doi quan ly moi sau 91 ngay",
                "payload": payload,
            },
            headers=h,
        )
        self.assertEqual(again.status_code, 200, again.text)

    def test_actions_for_templates(self):
        sell = motions.actions_for_template("sell_asset", {}, "Ban")
        self.assertEqual(sell[0]["type"], "set_status")
        self.assertEqual(sell[0]["status"], "ForSale")

        reno = motions.actions_for_template(
            "major_renovation",
            {"recipient": "0x" + "12" * 20, "budget_raw": "1000", "document_hash": "ab" * 32},
            "Sua",
        )
        self.assertEqual(reno[0]["type"], "treasury_payout")
        self.assertTrue(any(a["type"] == "set_status" for a in reno))

        issuance = motions.actions_for_template("new_issuance", {"additional_supply": "1000"}, "Phat hanh")
        self.assertEqual(issuance[0]["type"], "record_decision")
        self.assertIn("ghi nhận nghị quyết", issuance[0]["note"])

    def test_open_voting_after_discussion_mocked(self):
        h_a = self.headers("investor_a")
        h_b = self.headers("investor_b")
        created = self.client.post(
            "/governance/motions",
            json={
                "asset_id": self.asset_id,
                "template": "sell_asset",
                "title": "Ban can ho",
                "payload": {"note": "rao ban"},
            },
            headers=h_a,
        )
        mid = created.json()["id"]
        self.client.post(f"/governance/motions/{mid}/submit", headers=h_a)
        self.client.post(f"/governance/motions/{mid}/second", headers=h_b)

        # Still in discussion window → 409
        early = self.client.post(f"/governance/motions/{mid}/open-voting", headers=h_a)
        self.assertEqual(early.status_code, 409, early.text)

        row = self.db.get(GovernanceProposal, mid)
        row.discussion_ends_at = datetime.utcnow() - timedelta(minutes=1)
        self.db.commit()

        fake_gov = MagicMock()
        fake_gov.functions.hashProposal.return_value.call.return_value = 4242
        fake_gov.functions.proposeTyped.return_value = "fn"

        with (
            patch("app.services.governance_motions.gov.governor_of", return_value=fake_gov),
            patch(
                "app.services.governance_motions.gov.build_actions",
                return_value=(["0x" + "dd" * 20], [0], [b"\x12\x34"], [{"type": "set_status", "status": "ForSale"}]),
            ),
            patch("app.api.governance.send_address_tx", return_value="0x" + "ab" * 32),
            patch("app.api.governance._apply_governor_receipt", return_value=[]),
        ):
            opened = self.client.post(f"/governance/motions/{mid}/open-voting", headers=h_a)
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertEqual(body["id"], mid)  # same row id — no delete/recreate
        self.assertEqual(body["stage"], "voting")
        self.assertEqual(body["proposal_id"], "4242")
        self.assertEqual(body["threshold"]["rule"], "supermajority_2_3")
        self.assertTrue(body.get("tx_hash"))

        # Non-author cannot open voting
        row = self.db.get(GovernanceProposal, mid)
        row.stage = "discussion"
        row.discussion_ends_at = datetime.utcnow() - timedelta(minutes=1)
        row.proposal_id = f"motion:{mid}"
        self.db.commit()
        denied = self.client.post(f"/governance/motions/{mid}/open-voting", headers=h_b)
        self.assertEqual(denied.status_code, 403, denied.text)

    def test_incident_link_points_to_renovation_wizard(self):
        from app.services.operations import proposal_link_for_incident

        link = proposal_link_for_incident(7, 3)
        self.assertIn("template=major_renovation", link)
        self.assertIn("asset_id=7", link)
        self.assertIn("incident_id=3", link)

    def test_now_uses_anvil_chain_clock_when_lab_mode(self):
        import time
        from app.services import governance_motions as gm

        future_ts = int(time.time()) + 50 * 3600
        fake_w3 = MagicMock()
        fake_w3.eth.get_block.return_value = {"timestamp": future_ts}
        fake_settings = MagicMock(lab_mode=True, chain="anvil")

        with (
            patch("app.services.governance_motions.get_settings", return_value=fake_settings),
            patch("app.services.governance_motions.get_web3", return_value=fake_w3),
        ):
            now = gm._now()

        self.assertGreaterEqual(int(now.timestamp()), future_ts - 86400)
        self.assertEqual(now, datetime.fromtimestamp(future_ts, tz=timezone.utc).replace(tzinfo=None))


if __name__ == "__main__":
    unittest.main()
