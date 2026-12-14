"""P3-03: Periodic / extraordinary disclosures (TDD unit suite)."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import (
    Base,
    Disclosure,
    Notification,
    RealEstate,
    StateTransition,
    User,
    get_db,
)
from app.services import disclosures as disc
from app.services.auth import create_access_token


class DisclosuresUnitTest(unittest.TestCase):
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
            ("investor", "investor"),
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
            title="Can ho P3-03",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="P303",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "aa" * 20,
            valuation="100000000000",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        self.asset = asset
        self.asset_id = asset.id

    def headers(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[username]}"}

    # ------------------------------------------------------------------ schema

    def test_disclosures_table_exists(self):
        tables = set(sa_inspect(self.engine).get_table_names())
        self.assertIn("disclosures", tables)
        cols = {c["name"] for c in sa_inspect(self.engine).get_columns("disclosures")}
        for name in (
            "asset_id",
            "category",
            "kind",
            "title",
            "body",
            "period",
            "file_sha256",
            "file_uri",
            "halt_trading",
            "status",
            "published_at",
            "registry_tx",
            "created_by",
        ):
            self.assertIn(name, cols)

    def test_kind_sets_cover_periodic_and_extraordinary(self):
        self.assertEqual(
            disc.PERIODIC_KINDS,
            {
                "monthly_operations",
                "quarterly_finance",
                "annual_audited",
                "annual_valuation",
            },
        )
        self.assertEqual(
            disc.EXTRAORDINARY_KINDS,
            {
                "vacancy",
                "damage",
                "litigation",
                "valuation_change",
                "manager_change",
                "other",
            },
        )

    # ------------------------------------------------------------------ create draft

    def test_issuer_creates_periodic_draft(self):
        r = self.client.post(
            f"/disclosures/assets/{self.asset_id}",
            headers=self.headers("issuer"),
            json={
                "category": "periodic",
                "kind": "monthly_operations",
                "title": "Bao cao thang 6",
                "body": "Thu chi thang 6",
                "period": "2026-06",
                "file_sha256": "ab" * 32,
                "file_uri": "ipfs://bafyDisclosure1",
                "halt_trading": False,
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["status"], "draft")
        self.assertEqual(body["category"], "periodic")
        self.assertEqual(body["kind"], "monthly_operations")
        self.assertEqual(body["file_sha256"], "ab" * 32)
        self.assertIsNone(body["published_at"])
        self.assertIsNone(body["registry_tx"])

    def test_investor_cannot_create_draft(self):
        r = self.client.post(
            f"/disclosures/assets/{self.asset_id}",
            headers=self.headers("investor"),
            json={
                "category": "extraordinary",
                "kind": "vacancy",
                "title": "Trong phong",
                "body": "Ty le trong cao",
                "file_sha256": "cd" * 32,
            },
        )
        self.assertEqual(r.status_code, 403)

    def test_rejects_kind_category_mismatch(self):
        r = self.client.post(
            f"/disclosures/assets/{self.asset_id}",
            headers=self.headers("issuer"),
            json={
                "category": "periodic",
                "kind": "vacancy",
                "title": "Sai",
                "body": "Sai",
                "file_sha256": "ef" * 32,
            },
        )
        self.assertEqual(r.status_code, 400)

    # ------------------------------------------------------------------ publish + notify + halt

    def _draft(self, **overrides) -> dict:
        payload = {
            "category": "extraordinary",
            "kind": "damage",
            "title": "Hu hong mai",
            "body": "Can sua chua",
            "file_sha256": "11" * 32,
            "file_uri": "ipfs://bafyDamage",
            "halt_trading": True,
        }
        payload.update(overrides)
        r = self.client.post(
            f"/disclosures/assets/{self.asset_id}",
            headers=self.headers("issuer"),
            json=payload,
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_publish_anchors_notifies_and_halts(self):
        draft = self._draft()
        with (
            patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "22" * 32) as anchor,
            patch.object(disc, "halt_secondary_trading") as halt,
        ):
            r = self.client.post(
                f"/disclosures/{draft['id']}/publish",
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["status"], "published")
        self.assertEqual(body["registry_tx"], "0x" + "22" * 32)
        self.assertIsNotNone(body["published_at"])
        anchor.assert_called_once()
        halt.assert_called_once()

        notes = self.db.query(Notification).filter(Notification.user_id == self.users["investor"].id).all()
        self.assertGreaterEqual(len(notes), 1)
        self.assertIn("Hu hong mai", notes[0].title + notes[0].message)

        audits = (
            self.db.query(StateTransition)
            .filter(
                StateTransition.entity_type == "disclosure",
                StateTransition.entity_id == draft["id"],
                StateTransition.to_state == "published",
            )
            .all()
        )
        self.assertEqual(len(audits), 1)

    def test_publish_without_halt_skips_halt(self):
        draft = self._draft(halt_trading=False, kind="litigation", title="Kien tung")
        with (
            patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "33" * 32),
            patch.object(disc, "halt_secondary_trading") as halt,
        ):
            r = self.client.post(
                f"/disclosures/{draft['id']}/publish",
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 200, r.text)
        halt.assert_not_called()

    def test_publish_uses_issuer_attest_and_disclosure_doctype(self):
        draft = self._draft(halt_trading=False, category="periodic", kind="quarterly_finance", period="2026-Q2")
        row = self.db.get(Disclosure, draft["id"])
        typed = disc.build_anchor_typed_data(
            row,
            self.asset,
            self.users["issuer"],
            nonce=7,
            domain=disc.eip712.make_domain(31337, "0x" + "11" * 20),
        )
        self.assertEqual(typed["message"]["purpose"], disc.eip712.tag("ISSUER_ATTEST"))
        self.assertEqual(typed["message"]["docType"], disc.eip712.tag("DISCLOSURE_PERIODIC"))

        draft2 = self._draft(
            halt_trading=False,
            kind="manager_change",
            title="Doi QL",
            file_sha256="12" * 32,
        )
        row2 = self.db.get(Disclosure, draft2["id"])
        typed2 = disc.build_anchor_typed_data(
            row2,
            self.asset,
            self.users["issuer"],
            nonce=8,
            domain=disc.eip712.make_domain(31337, "0x" + "11" * 20),
        )
        self.assertEqual(typed2["message"]["docType"], disc.eip712.tag("DISCLOSURE_EXTRAORDINARY"))

    # ------------------------------------------------------------------ list / detail / verify / due

    def test_list_shows_published_to_investor(self):
        draft = self._draft(halt_trading=False, title="Trong phong bat thuong", kind="vacancy")
        with patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "44" * 32):
            self.assertEqual(
                self.client.post(
                    f"/disclosures/{draft['id']}/publish",
                    headers=self.headers("issuer"),
                ).status_code,
                200,
            )
        # second draft stays hidden from investors
        self._draft(halt_trading=False, title="Nhap", kind="other", file_sha256="45" * 32)

        r = self.client.get(
            f"/disclosures/assets/{self.asset_id}",
            headers=self.headers("investor"),
        )
        self.assertEqual(r.status_code, 200, r.text)
        items = r.json()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Trong phong bat thuong")
        self.assertEqual(items[0]["category"], "extraordinary")

        # issuer sees drafts too
        r_issuer = self.client.get(
            f"/disclosures/assets/{self.asset_id}",
            headers=self.headers("issuer"),
        )
        self.assertEqual(r_issuer.status_code, 200)
        self.assertEqual(len(r_issuer.json()), 2)

    def test_get_detail_and_verify(self):
        draft = self._draft(halt_trading=False)
        with patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "55" * 32):
            pub = self.client.post(
                f"/disclosures/{draft['id']}/publish",
                headers=self.headers("issuer"),
            ).json()

        detail = self.client.get(f"/disclosures/{pub['id']}", headers=self.headers("investor"))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["file_sha256"], "11" * 32)

        with patch.object(
            disc,
            "verify_onchain_hash",
            return_value={
                "matched": True,
                "file_sha256": "11" * 32,
                "onchain_signer": "0x" + "01" * 20,
                "onchain_doc_type": disc.eip712.tag("DISCLOSURE_EXTRAORDINARY"),
                "registry_tx": pub["registry_tx"],
            },
        ):
            v = self.client.get(f"/disclosures/{pub['id']}/verify", headers=self.headers("investor"))
        self.assertEqual(v.status_code, 200, v.text)
        self.assertTrue(v.json()["matched"])

    def test_due_reports_lists_missing_periodic(self):
        # Publish monthly for current month → should not appear as due for that kind/period
        now = datetime(2026, 12, 14, 10, 0, 0)
        draft = self._draft(
            halt_trading=False,
            category="periodic",
            kind="monthly_operations",
            period="2026-12",
            title="Thang 12",
        )
        with patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "66" * 32):
            self.assertEqual(
                self.client.post(
                    f"/disclosures/{draft['id']}/publish",
                    headers=self.headers("issuer"),
                ).status_code,
                200,
            )

        with patch.object(disc, "_now", return_value=now):
            r = self.client.get(
                f"/disclosures/assets/{self.asset_id}/due",
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 200, r.text)
        due = r.json()["due"]
        kinds = {(d["kind"], d["period"]) for d in due}
        self.assertNotIn(("monthly_operations", "2026-12"), kinds)
        self.assertIn(("quarterly_finance", "2026-Q4"), kinds)
        self.assertIn(("annual_audited", "2026"), kinds)
        self.assertIn(("annual_valuation", "2026"), kinds)

    def test_cannot_publish_twice(self):
        draft = self._draft(halt_trading=False)
        with patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "77" * 32):
            self.assertEqual(
                self.client.post(
                    f"/disclosures/{draft['id']}/publish",
                    headers=self.headers("issuer"),
                ).status_code,
                200,
            )
        r = self.client.post(
            f"/disclosures/{draft['id']}/publish",
            headers=self.headers("issuer"),
        )
        self.assertEqual(r.status_code, 409)

    # ------------------------------------------------------------------ review fixes

    def test_other_issuer_cannot_see_drafts(self):
        other = User(
            username="issuer2",
            display_name="issuer2",
            role_label="issuer",
            address="0x" + "99" * 20,
        )
        self.db.add(other)
        self.db.commit()
        self.db.refresh(other)
        other_tok = create_access_token(other, self.db)

        draft = self._draft(halt_trading=False, title="Bi mat", kind="litigation")
        with patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "88" * 32):
            pub = self.client.post(
                f"/disclosures/{draft['id']}/publish",
                headers=self.headers("issuer"),
            ).json()
        hidden = self._draft(halt_trading=False, title="Nhap bi mat", kind="other", file_sha256="aa" * 32)

        r = self.client.get(
            f"/disclosures/assets/{self.asset_id}",
            headers={"Authorization": f"Bearer {other_tok}"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        titles = {x["title"] for x in r.json()}
        self.assertIn("Bi mat", titles)
        self.assertNotIn("Nhap bi mat", titles)

        v = self.client.get(
            f"/disclosures/{hidden['id']}/verify",
            headers={"Authorization": f"Bearer {other_tok}"},
        )
        self.assertIn(v.status_code, (403, 404))

        # published detail readable by other issuer
        d = self.client.get(
            f"/disclosures/{pub['id']}",
            headers={"Authorization": f"Bearer {other_tok}"},
        )
        self.assertEqual(d.status_code, 200, d.text)

    def test_verify_offline_is_not_matched(self):
        draft = self._draft(halt_trading=False, file_sha256="bb" * 32)
        with patch.object(disc, "anchor_disclosure_hash", return_value=None):
            pub = self.client.post(
                f"/disclosures/{draft['id']}/publish",
                headers=self.headers("issuer"),
            ).json()
        row = self.db.get(Disclosure, pub["id"])
        with patch.object(disc, "_registry_available", return_value=False):
            out = disc.verify_onchain_hash(self.db, row)
        self.assertTrue(out["offline"])
        self.assertFalse(out["matched"])

    def test_verify_accepts_provided_file_sha256(self):
        draft = self._draft(halt_trading=False, file_sha256="cc" * 32)
        with patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "99" * 32):
            pub = self.client.post(
                f"/disclosures/{draft['id']}/publish",
                headers=self.headers("issuer"),
            ).json()
        with patch.object(
            disc,
            "verify_onchain_hash",
            return_value={
                "disclosure_id": pub["id"],
                "file_sha256": "cc" * 32,
                "registry_tx": pub["registry_tx"],
                "matched": True,
                "onchain_signer": "0x" + "01" * 20,
                "onchain_doc_type": disc.eip712.tag("DISCLOSURE_EXTRAORDINARY"),
                "offline": False,
            },
        ):
            ok = self.client.get(
                f"/disclosures/{pub['id']}/verify?file_sha256={'cc' * 32}",
                headers=self.headers("investor"),
            )
            bad = self.client.get(
                f"/disclosures/{pub['id']}/verify?file_sha256={'dd' * 32}",
                headers=self.headers("investor"),
            )
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertTrue(ok.json()["matched"])
        self.assertTrue(ok.json()["file_matches_provided"])
        self.assertEqual(bad.status_code, 200, bad.text)
        self.assertFalse(bad.json()["matched"])
        self.assertFalse(bad.json()["file_matches_provided"])

    def test_publish_halt_writes_trading_halt_row(self):
        from app.models.db import AssetTradingHalt

        draft = self._draft(halt_trading=True, title="Halt that", kind="damage", file_sha256="ee" * 32)
        with (
            patch.object(disc, "anchor_disclosure_hash", return_value="0x" + "ab" * 32),
            patch("app.services.orderbook.order_settlement_address", return_value=None),
        ):
            r = self.client.post(
                f"/disclosures/{draft['id']}/publish",
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 200, r.text)
        halt = (
            self.db.query(AssetTradingHalt)
            .filter(AssetTradingHalt.asset_id == self.asset_id)
            .one_or_none()
        )
        self.assertIsNotNone(halt)
        self.assertTrue(halt.halted)
        self.assertIn("Halt that", halt.reason or "")

    def test_rejects_duplicate_file_hash(self):
        self._draft(halt_trading=False, file_sha256="ff" * 32, title="Mot")
        r = self.client.post(
            f"/disclosures/assets/{self.asset_id}",
            headers=self.headers("issuer"),
            json={
                "category": "extraordinary",
                "kind": "other",
                "title": "Hai",
                "body": "trung hash",
                "file_sha256": "ff" * 32,
            },
        )
        self.assertEqual(r.status_code, 400, r.text)


if __name__ == "__main__":
    unittest.main()
