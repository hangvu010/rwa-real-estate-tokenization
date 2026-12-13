"""P2-05: Asset operations — leases, ledger, reserves, incidents (TDD unit suite)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import Base, RealEstate, StateTransition, User, get_db
from app.services import workflow as wf
from app.services.auth import create_access_token


class OperationsUnitTest(unittest.TestCase):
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
            ("property_manager", "property_manager"),
            ("auditor", "auditor"),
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
            title="Can ho P2-05",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="P205",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "aa" * 20,
            valuation="50000000000",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        self.asset_id = asset.id

    def headers(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[username]}"}

    # ------------------------------------------------------------------ schema

    def test_tables_exist(self):
        tables = set(sa_inspect(self.engine).get_table_names())
        for name in ("leases", "ledger_entries", "reserve_policies", "incidents"):
            self.assertIn(name, tables)

    # ------------------------------------------------------------------ leases

    def test_pm_creates_and_updates_lease(self):
        h = self.headers("property_manager")
        body = {
            "tenant_name": "Cong ty ABC",
            "tenant_tax_code": "0312345678",
            "rent_raw": "10000000",
            "deposit_raw": "20000000",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "payment_period": "month",
            "escalation_json": '{"annual_pct":5}',
            "file_sha256": "a" * 64,
            "file_uri": "ipfs://lease1",
            "status": "active",
        }
        r = self.client.post(f"/operations/assets/{self.asset_id}/leases", json=body, headers=h)
        self.assertEqual(r.status_code, 200, r.text)
        lease = r.json()
        self.assertEqual(lease["tenant_name"], "Cong ty ABC")
        self.assertEqual(lease["rent_raw"], "10000000")
        self.assertEqual(lease["status"], "active")
        lease_id = lease["id"]

        listed = self.client.get(f"/operations/assets/{self.asset_id}/leases", headers=h)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)

        upd = self.client.put(
            f"/operations/leases/{lease_id}",
            json={"rent_raw": "11000000", "status": "active"},
            headers=h,
        )
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(upd.json()["rent_raw"], "11000000")

        # Hash-chained audit for lease writes
        audits = self.db.query(StateTransition).filter(StateTransition.entity_type == "lease").all()
        self.assertGreaterEqual(len(audits), 2)

    def test_issuer_auditor_admin_read_leases_investor_forbidden(self):
        h_pm = self.headers("property_manager")
        create = self.client.post(
            f"/operations/assets/{self.asset_id}/leases",
            json={
                "tenant_name": "Tenant",
                "rent_raw": "1000",
                "deposit_raw": "0",
                "start_date": "2026-01-01",
                "end_date": "2026-06-30",
                "payment_period": "quarter",
                "file_sha256": "b" * 64,
                "status": "draft",
            },
            headers=h_pm,
        )
        self.assertEqual(create.status_code, 200, create.text)

        for role in ("issuer", "auditor", "admin"):
            r = self.client.get(f"/operations/assets/{self.asset_id}/leases", headers=self.headers(role))
            self.assertEqual(r.status_code, 200, f"{role}: {r.text}")

        r_inv = self.client.get(f"/operations/assets/{self.asset_id}/leases", headers=self.headers("investor"))
        self.assertEqual(r_inv.status_code, 403)

        r_write = self.client.post(
            f"/operations/assets/{self.asset_id}/leases",
            json={
                "tenant_name": "X",
                "rent_raw": "1",
                "deposit_raw": "0",
                "start_date": "2026-01-01",
                "end_date": "2026-02-01",
                "payment_period": "month",
                "file_sha256": "c" * 64,
                "status": "draft",
            },
            headers=self.headers("issuer"),
        )
        self.assertEqual(r_write.status_code, 403)

    # ------------------------------------------------------------------ ledger + void

    def test_ledger_entry_with_doc_hash_and_void(self):
        h = self.headers("property_manager")
        # Need a lease for optional link
        lease = self.client.post(
            f"/operations/assets/{self.asset_id}/leases",
            json={
                "tenant_name": "Tenant",
                "rent_raw": "5000000",
                "deposit_raw": "0",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "payment_period": "month",
                "file_sha256": "d" * 64,
                "status": "active",
            },
            headers=h,
        ).json()

        entry_body = {
            "lease_id": lease["id"],
            "period": "2026-03",
            "kind": "income",
            "category": "rent",
            "amount_raw": "5000000",
            "currency_note": "VND 125000000 @ 25000",
            "doc_sha256": "e" * 64,
            "doc_uri": "ipfs://receipt1",
            "note": "Thang 3",
        }
        r = self.client.post(f"/operations/assets/{self.asset_id}/ledger", json=entry_body, headers=h)
        self.assertEqual(r.status_code, 200, r.text)
        entry = r.json()
        self.assertEqual(entry["doc_sha256"], "e" * 64)
        self.assertFalse(entry["voided"])
        entry_id = entry["id"]

        listed = self.client.get(
            f"/operations/assets/{self.asset_id}/ledger?period=2026-03",
            headers=h,
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)

        voided = self.client.post(
            f"/operations/ledger/{entry_id}/void",
            json={"reason": "Sai so tien"},
            headers=h,
        )
        self.assertEqual(voided.status_code, 200, voided.text)
        self.assertTrue(voided.json()["voided"])
        self.assertEqual(voided.json()["void_reason"], "Sai so tien")

        # No hard delete endpoint
        r_del = self.client.delete(f"/operations/ledger/{entry_id}", headers=h)
        self.assertIn(r_del.status_code, (404, 405))

        audits = self.db.query(StateTransition).filter(StateTransition.entity_type == "ledger").all()
        self.assertGreaterEqual(len(audits), 2)

    # ------------------------------------------------------------------ reserves + period summary

    def test_reserve_policy_bps_bounds(self):
        h = self.headers("property_manager")
        ok = self.client.put(
            f"/operations/assets/{self.asset_id}/reserves",
            json={"vacancy_bps": 400, "maintenance_bps": 200},
            headers=h,
        )
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["vacancy_bps"], 400)
        self.assertEqual(ok.json()["maintenance_bps"], 200)

        for body in (
            {"vacancy_bps": 299, "maintenance_bps": 200},
            {"vacancy_bps": 501, "maintenance_bps": 200},
            {"vacancy_bps": 400, "maintenance_bps": 99},
            {"vacancy_bps": 400, "maintenance_bps": 301},
        ):
            bad = self.client.put(
                f"/operations/assets/{self.asset_id}/reserves",
                json=body,
                headers=h,
            )
            self.assertEqual(bad.status_code, 400, f"{body}: {bad.text}")

        got = self.client.get(f"/operations/assets/{self.asset_id}/reserves", headers=h)
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()["vacancy_bps"], 400)

    def test_period_summary_distributable_and_vacant(self):
        h = self.headers("property_manager")
        self.client.put(
            f"/operations/assets/{self.asset_id}/reserves",
            json={"vacancy_bps": 500, "maintenance_bps": 200},
            headers=h,
        )

        # Income 10_000_000, expense 1_000_000
        self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-04",
                "kind": "income",
                "category": "rent",
                "amount_raw": "10000000",
                "doc_sha256": "f" * 64,
            },
            headers=h,
        )
        self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-04",
                "kind": "expense",
                "category": "management_fee",
                "amount_raw": "1000000",
                "doc_sha256": "1" * 64,
            },
            headers=h,
        )
        # Voided expense must not count
        exp2 = self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-04",
                "kind": "expense",
                "category": "other",
                "amount_raw": "999999",
                "doc_sha256": "2" * 64,
            },
            headers=h,
        ).json()
        self.client.post(
            f"/operations/ledger/{exp2['id']}/void",
            json={"reason": "nhap nham"},
            headers=h,
        )

        summary = self.client.get(
            f"/operations/assets/{self.asset_id}/periods/2026-04/summary",
            headers=h,
        )
        self.assertEqual(summary.status_code, 200, summary.text)
        s = summary.json()
        self.assertEqual(s["income_raw"], "10000000")
        self.assertEqual(s["expense_raw"], "1000000")
        # vacancy 5% of income = 500000; maintenance 2% = 200000
        self.assertEqual(s["vacancy_reserve_raw"], "500000")
        self.assertEqual(s["maintenance_reserve_raw"], "200000")
        # distributable = 10_000_000 - 1_000_000 - 500_000 - 200_000 = 8_300_000
        self.assertEqual(s["distributable_raw"], "8300000")
        self.assertFalse(s["vacant"])
        self.assertIn("by_category", s)

        empty = self.client.get(
            f"/operations/assets/{self.asset_id}/periods/2026-05/summary",
            headers=h,
        )
        self.assertEqual(empty.status_code, 200, empty.text)
        e = empty.json()
        self.assertEqual(e["income_raw"], "0")
        self.assertTrue(e["vacant"])
        self.assertEqual(e["distributable_raw"], "0")

    # ------------------------------------------------------------------ incidents

    def test_incidents_crud_and_proposal_placeholder(self):
        h = self.headers("property_manager")
        r = self.client.post(
            f"/operations/assets/{self.asset_id}/incidents",
            json={
                "title": "Roi nuoc",
                "description": "Tran 12A",
                "photo_sha256_json": '["' + ("a" * 64) + '"]',
                "quote_raw": "2500000",
                "status": "open",
            },
            headers=h,
        )
        self.assertEqual(r.status_code, 200, r.text)
        inc = r.json()
        self.assertEqual(inc["title"], "Roi nuoc")
        self.assertIsNone(inc.get("proposal_ref"))
        self.assertIn("proposal_placeholder", inc)
        self.assertIn("/dashboard/governance/new", inc["proposal_placeholder"])
        self.assertIn("template=major_renovation", inc["proposal_placeholder"])
        self.assertIn(f"asset_id={self.asset_id}", inc["proposal_placeholder"])

        upd = self.client.put(
            f"/operations/incidents/{inc['id']}",
            json={"status": "in_progress", "quote_raw": "3000000"},
            headers=h,
        )
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(upd.json()["status"], "in_progress")
        self.assertEqual(upd.json()["quote_raw"], "3000000")

        listed = self.client.get(f"/operations/assets/{self.asset_id}/incidents", headers=h)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)

        # Auditor can read, investor cannot write
        self.assertEqual(
            self.client.get(
                f"/operations/assets/{self.asset_id}/incidents",
                headers=self.headers("auditor"),
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/operations/assets/{self.asset_id}/incidents",
                json={"title": "X", "description": "Y", "status": "open"},
                headers=self.headers("investor"),
            ).status_code,
            403,
        )

        audits = self.db.query(StateTransition).filter(StateTransition.entity_type == "incident").all()
        self.assertGreaterEqual(len(audits), 2)
        ok, bad = wf.verify_chain(self.db)
        self.assertTrue(ok, f"audit chain broken at {bad}")

    def test_write_endpoints_forbid_non_pm_roles(self):
        h_pm = self.headers("property_manager")
        lease = self.client.post(
            f"/operations/assets/{self.asset_id}/leases",
            json={
                "tenant_name": "T",
                "rent_raw": "1000",
                "deposit_raw": "0",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "payment_period": "month",
                "file_sha256": "a" * 64,
                "status": "active",
            },
            headers=h_pm,
        ).json()
        entry = self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-06",
                "kind": "income",
                "category": "rent",
                "amount_raw": "1000",
                "doc_sha256": "b" * 64,
            },
            headers=h_pm,
        ).json()
        incident = self.client.post(
            f"/operations/assets/{self.asset_id}/incidents",
            json={"title": "I", "description": "d", "status": "open"},
            headers=h_pm,
        ).json()

        writers = ("issuer", "auditor", "admin", "compliance", "investor")
        for role in writers:
            h = self.headers(role)
            self.assertEqual(
                self.client.put(
                    f"/operations/leases/{lease['id']}",
                    json={"rent_raw": "2000"},
                    headers=h,
                ).status_code,
                403,
                role,
            )
            self.assertEqual(
                self.client.post(
                    f"/operations/assets/{self.asset_id}/ledger",
                    json={
                        "period": "2026-06",
                        "kind": "expense",
                        "category": "other",
                        "amount_raw": "1",
                        "doc_sha256": "c" * 64,
                    },
                    headers=h,
                ).status_code,
                403,
                role,
            )
            self.assertEqual(
                self.client.post(
                    f"/operations/ledger/{entry['id']}/void",
                    json={"reason": "x"},
                    headers=h,
                ).status_code,
                403,
                role,
            )
            self.assertEqual(
                self.client.put(
                    f"/operations/assets/{self.asset_id}/reserves",
                    json={"vacancy_bps": 300, "maintenance_bps": 100},
                    headers=h,
                ).status_code,
                403,
                role,
            )
            self.assertEqual(
                self.client.put(
                    f"/operations/incidents/{incident['id']}",
                    json={"status": "resolved"},
                    headers=h,
                ).status_code,
                403,
                role,
            )

    def test_negative_distributable_when_expense_exceeds_income(self):
        h = self.headers("property_manager")
        self.client.put(
            f"/operations/assets/{self.asset_id}/reserves",
            json={"vacancy_bps": 300, "maintenance_bps": 100},
            headers=h,
        )
        self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-07",
                "kind": "expense",
                "category": "maintenance",
                "amount_raw": "5000000",
                "doc_sha256": "d" * 64,
            },
            headers=h,
        )
        s = self.client.get(
            f"/operations/assets/{self.asset_id}/periods/2026-07/summary",
            headers=h,
        ).json()
        self.assertTrue(s["vacant"])
        self.assertEqual(s["income_raw"], "0")
        self.assertEqual(s["expense_raw"], "5000000")
        self.assertEqual(s["distributable_raw"], "-5000000")

        self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-08",
                "kind": "income",
                "category": "rent",
                "amount_raw": "1000000",
                "doc_sha256": "e" * 64,
            },
            headers=h,
        )
        self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-08",
                "kind": "expense",
                "category": "land_tax",
                "amount_raw": "2000000",
                "doc_sha256": "f" * 64,
            },
            headers=h,
        )
        s2 = self.client.get(
            f"/operations/assets/{self.asset_id}/periods/2026-08/summary",
            headers=h,
        ).json()
        # income 1e6, expense 2e6, vacancy 3% = 30000, maint 1% = 10000 → -1040000
        self.assertEqual(s2["distributable_raw"], "-1040000")
        self.assertFalse(s2["vacant"])

    def test_rejects_unsafe_uri_and_invalid_raw(self):
        h = self.headers("property_manager")
        bad_uri = self.client.post(
            f"/operations/assets/{self.asset_id}/leases",
            json={
                "tenant_name": "T",
                "rent_raw": "1000",
                "deposit_raw": "0",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "payment_period": "month",
                "file_sha256": "a" * 64,
                "file_uri": "javascript:alert(1)",
                "status": "draft",
            },
            headers=h,
        )
        self.assertEqual(bad_uri.status_code, 400, bad_uri.text)

        bad_raw = self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-09",
                "kind": "income",
                "category": "rent",
                "amount_raw": "²",
                "doc_sha256": "b" * 64,
            },
            headers=h,
        )
        self.assertEqual(bad_raw.status_code, 400, bad_raw.text)

        zero_amt = self.client.post(
            f"/operations/assets/{self.asset_id}/ledger",
            json={
                "period": "2026-09",
                "kind": "income",
                "category": "rent",
                "amount_raw": "0",
                "doc_sha256": "c" * 64,
            },
            headers=h,
        )
        self.assertEqual(zero_amt.status_code, 400, zero_amt.text)

        bad_photos = self.client.post(
            f"/operations/assets/{self.asset_id}/incidents",
            json={
                "title": "X",
                "photo_sha256_json": '["not-a-hash"]',
                "status": "open",
            },
            headers=h,
        )
        self.assertEqual(bad_photos.status_code, 400, bad_photos.text)

        ok = self.client.post(
            f"/operations/assets/{self.asset_id}/leases",
            json={
                "tenant_name": "T",
                "rent_raw": "1000",
                "deposit_raw": "0",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "payment_period": "month",
                "file_sha256": "d" * 64,
                "file_uri": "ipfs://bafytest",
                "escalation_json": '{"annual_pct":5}',
                "status": "draft",
            },
            headers=h,
        )
        self.assertEqual(ok.status_code, 200, ok.text)

    def test_reserve_audit_and_chain(self):
        h = self.headers("property_manager")
        r = self.client.put(
            f"/operations/assets/{self.asset_id}/reserves",
            json={"vacancy_bps": 350, "maintenance_bps": 150},
            headers=h,
        )
        self.assertEqual(r.status_code, 200, r.text)
        audits = self.db.query(StateTransition).filter(StateTransition.entity_type == "reserve").all()
        self.assertGreaterEqual(len(audits), 1)
        ok, bad = wf.verify_chain(self.db)
        self.assertTrue(ok, f"audit chain broken at {bad}")


class TestOperationsMigration(unittest.TestCase):
    def test_0019_upgrade_and_downgrade_on_scratch_db(self):
        import sqlalchemy as sa

        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            url = f"sqlite:///{d}/m.db"
            env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(backend)}

            def run(*a: str) -> None:
                subprocess.run(
                    [sys.executable, "-m", "alembic", *a],
                    cwd=backend,
                    env=env,
                    check=True,
                    capture_output=True,
                )

            run("upgrade", "head")
            eng_up = sa.create_engine(url)
            try:
                insp = sa_inspect(eng_up)
                tables_up = set(insp.get_table_names())
                for tbl in ("leases", "ledger_entries", "reserve_policies", "incidents"):
                    self.assertIn(tbl, tables_up)
                lease_cols = {c["name"] for c in insp.get_columns("leases")}
                for col in ("id", "asset_id", "tenant_name", "rent_raw", "file_sha256", "status"):
                    self.assertIn(col, lease_cols)
                ledger_cols = {c["name"] for c in insp.get_columns("ledger_entries")}
                for col in ("period", "kind", "category", "amount_raw", "doc_sha256", "voided", "void_reason"):
                    self.assertIn(col, ledger_cols)
            finally:
                eng_up.dispose()

            run("downgrade", "0018")
            eng_down = sa.create_engine(url)
            try:
                tables_down = set(sa_inspect(eng_down).get_table_names())
                for tbl in ("leases", "ledger_entries", "reserve_policies", "incidents"):
                    self.assertNotIn(tbl, tables_down)
            finally:
                eng_down.dispose()


if __name__ == "__main__":
    unittest.main()
