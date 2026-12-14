"""P3-04: Complaint tickets with SLA, TICKET state machine, investor / compliance queues (TDD)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import (
    Base,
    Notification,
    RealEstate,
    StateTransition,
    Ticket,
    User,
    get_db,
)
from app.services import workflow as wf
from app.services.auth import create_access_token

NOW = datetime(2026, 12, 14, 8, 0, 0)
COMPLIANCE = SimpleNamespace(id=3, role_label="compliance")
INVESTOR = SimpleNamespace(id=4, role_label="investor")
ADMIN = SimpleNamespace(id=1, role_label="admin")


class TicketsUnitTest(unittest.TestCase):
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
            ("investor", "investor"),
            ("investor2", "investor"),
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

        asset = RealEstate(
            title="Can ho P3-04",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="P304",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "bb" * 20,
            valuation="100000000000",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        self.asset = asset
        self.asset_id = asset.id

    def headers(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[username]}"}

    def _create(
        self,
        username: str = "investor",
        *,
        category: str = "transaction",
        subject: str = "Sai so giao dich",
        body: str = "Toi bi tru sai so luong token",
        asset_id: int | None = None,
        attachment_sha256: str = "",
        attachment_uri: str = "",
        priority: str = "normal",
    ) -> dict:
        payload: dict = {
            "category": category,
            "subject": subject,
            "body": body,
            "priority": priority,
        }
        if asset_id is not None:
            payload["asset_id"] = asset_id
        if attachment_sha256:
            payload["attachment_sha256"] = attachment_sha256
            payload["attachment_uri"] = attachment_uri
        r = self.client.post("/tickets", headers=self.headers(username), json=payload)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    # ------------------------------------------------------------------ schema

    def test_tickets_tables_exist(self):
        tables = set(sa_inspect(self.engine).get_table_names())
        self.assertIn("tickets", tables)
        self.assertIn("ticket_messages", tables)
        cols = {c["name"] for c in sa_inspect(self.engine).get_columns("tickets")}
        for name in (
            "id",
            "public_code",
            "user_id",
            "asset_id",
            "category",
            "subject",
            "body",
            "state",
            "priority",
            "sla_due_at",
            "first_response_at",
            "assignee_id",
            "created_at",
            "updated_at",
        ):
            self.assertIn(name, cols)
        msg_cols = {c["name"] for c in sa_inspect(self.engine).get_columns("ticket_messages")}
        for name in (
            "id",
            "ticket_id",
            "author_id",
            "body",
            "attachment_sha256",
            "attachment_uri",
            "internal",
            "created_at",
        ):
            self.assertIn(name, msg_cols)

    # ------------------------------------------------------------------ create + SLA

    def test_investor_creates_ticket_with_sla_48h(self):
        with patch("app.api.tickets._now", return_value=NOW):
            body = self._create(asset_id=self.asset_id, attachment_sha256="ab" * 32, attachment_uri="ipfs://ev1")
        self.assertEqual(body["state"], "new")
        self.assertTrue(body["public_code"].startswith("KN-2026-"))
        self.assertEqual(body["category"], "transaction")
        self.assertIsNone(body["first_response_at"])
        due = datetime.fromisoformat(body["sla_due_at"])
        self.assertEqual(due, NOW + timedelta(hours=48))
        row = self.db.get(Ticket, body["id"])
        self.assertEqual(row.user_id, self.users["investor"].id)
        self.assertEqual(row.asset_id, self.asset_id)

    def test_sla_hours_configurable(self):
        with (
            patch.dict(os.environ, {"TICKET_SLA_HOURS": "24"}),
            patch("app.api.tickets._now", return_value=NOW),
        ):
            body = self._create(subject="SLA 24h")
        due = datetime.fromisoformat(body["sla_due_at"])
        self.assertEqual(due, NOW + timedelta(hours=24))

    def test_rejects_invalid_category(self):
        r = self.client.post(
            "/tickets",
            headers=self.headers("investor"),
            json={"category": "spam", "subject": "x", "body": "y"},
        )
        self.assertEqual(r.status_code, 400)

    def test_compliance_cannot_create_as_investor_endpoint(self):
        r = self.client.post(
            "/tickets",
            headers=self.headers("compliance"),
            json={"category": "kyc", "subject": "x", "body": "y"},
        )
        self.assertEqual(r.status_code, 403)

    # ------------------------------------------------------------------ ownership / visibility

    def test_investor_lists_only_own_tickets(self):
        a = self._create("investor", subject="Cua A")
        self._create("investor2", subject="Cua B")
        mine = self.client.get("/tickets/mine", headers=self.headers("investor"))
        self.assertEqual(mine.status_code, 200, mine.text)
        ids = {row["id"] for row in mine.json()}
        self.assertEqual(ids, {a["id"]})

    def test_investor_cannot_read_others_ticket(self):
        other = self._create("investor2", subject="Bi mat")
        r = self.client.get(f"/tickets/{other['id']}", headers=self.headers("investor"))
        self.assertEqual(r.status_code, 404)

    def test_investor_never_sees_internal_notes(self):
        ticket = self._create()
        self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "in_progress"},
        )
        note = self.client.post(
            f"/tickets/{ticket['id']}/messages",
            headers=self.headers("compliance"),
            json={"body": "Ghi chu noi bo", "internal": True},
        )
        self.assertEqual(note.status_code, 200, note.text)
        pub = self.client.post(
            f"/tickets/{ticket['id']}/messages",
            headers=self.headers("compliance"),
            json={"body": "Xin chao NDT", "internal": False},
        )
        self.assertEqual(pub.status_code, 200, pub.text)

        inv = self.client.get(f"/tickets/{ticket['id']}", headers=self.headers("investor"))
        self.assertEqual(inv.status_code, 200, inv.text)
        bodies = [m["body"] for m in inv.json()["messages"]]
        self.assertIn("Xin chao NDT", bodies)
        self.assertNotIn("Ghi chu noi bo", bodies)
        self.assertTrue(all(not m["internal"] for m in inv.json()["messages"]))

        comp = self.client.get(f"/tickets/{ticket['id']}", headers=self.headers("compliance"))
        self.assertEqual(comp.status_code, 200, comp.text)
        c_bodies = [m["body"] for m in comp.json()["messages"]]
        self.assertIn("Ghi chu noi bo", c_bodies)

    def test_auditor_read_only_queue_and_cannot_transition(self):
        ticket = self._create()
        q = self.client.get("/tickets/queue", headers=self.headers("auditor"))
        self.assertEqual(q.status_code, 200, q.text)
        self.assertTrue(any(row["id"] == ticket["id"] for row in q.json()))

        bad = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("auditor"),
            json={"to": "in_progress"},
        )
        self.assertIn(bad.status_code, (403, 405))

        detail = self.client.get(f"/tickets/{ticket['id']}", headers=self.headers("auditor"))
        self.assertEqual(detail.status_code, 200, detail.text)

    def test_auditor_cannot_write_create_message_assign_reopen(self):
        ticket = self._create()
        create = self.client.post(
            "/tickets",
            headers=self.headers("auditor"),
            json={"category": "kyc", "subject": "x", "body": "y"},
        )
        self.assertEqual(create.status_code, 403)
        msg = self.client.post(
            f"/tickets/{ticket['id']}/messages",
            headers=self.headers("auditor"),
            json={"body": "nope"},
        )
        self.assertEqual(msg.status_code, 403)
        assign = self.client.post(
            f"/tickets/{ticket['id']}/assign",
            headers=self.headers("auditor"),
            json={"assignee_id": self.users["compliance"].id},
        )
        self.assertEqual(assign.status_code, 403)
        reopen = self.client.post(
            f"/tickets/{ticket['id']}/reopen",
            headers=self.headers("auditor"),
        )
        self.assertEqual(reopen.status_code, 403)

    def test_rejects_invalid_attachment_sha256(self):
        r = self.client.post(
            "/tickets",
            headers=self.headers("investor"),
            json={
                "category": "other",
                "subject": "bad hash",
                "body": "x",
                "attachment_sha256": "not-a-hash",
            },
        )
        self.assertEqual(r.status_code, 400, r.text)

    # ------------------------------------------------------------------ state machine

    def test_ticket_machine_happy_path_logged(self):
        ticket = self._create()
        r1 = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "in_progress"},
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertEqual(r1.json()["state"], "in_progress")
        self.assertIsNotNone(r1.json()["first_response_at"])

        r2 = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "waiting_other"},
        )
        self.assertEqual(r2.status_code, 200, r2.text)

        r3 = self.client.post(
            f"/tickets/{ticket['id']}/messages",
            headers=self.headers("investor"),
            json={"body": "Day la tra loi cua toi"},
        )
        self.assertEqual(r3.status_code, 200, r3.text)
        detail = self.client.get(f"/tickets/{ticket['id']}", headers=self.headers("investor"))
        self.assertEqual(detail.json()["state"], "in_progress")

        r4 = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "resolved", "reason": "Da boi thuong"},
        )
        self.assertEqual(r4.status_code, 200, r4.text)
        self.assertEqual(r4.json()["state"], "resolved")

        rows = (
            self.db.query(StateTransition)
            .filter(StateTransition.entity_type == "ticket", StateTransition.entity_id == ticket["id"])
            .order_by(StateTransition.id)
            .all()
        )
        self.assertGreaterEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(len(row.entry_hash), 64)
            self.assertEqual(len(row.prev_hash), 64)

    def test_resolved_and_escalated_require_reason(self):
        ticket = self._create()
        self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "in_progress"},
        )
        no_reason = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "resolved"},
        )
        self.assertEqual(no_reason.status_code, 400, no_reason.text)

        esc = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "escalated"},
        )
        self.assertEqual(esc.status_code, 400, esc.text)

        ok = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "escalated", "reason": "Chuyen UBCK"},
        )
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["state"], "escalated")

    def test_whitespace_reason_rejected_for_resolved(self):
        ticket = self._create()
        self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "in_progress"},
        )
        bad = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "resolved", "reason": "   "},
        )
        self.assertEqual(bad.status_code, 400, bad.text)

    def test_compliance_can_move_waiting_other_to_in_progress(self):
        ticket = self._create()
        self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "in_progress"},
        )
        self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "waiting_other"},
        )
        r = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("compliance"),
            json={"to": "in_progress"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "in_progress")

    def test_admin_can_transition_ticket(self):
        ticket = self._create()
        r = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("admin"),
            json={"to": "in_progress"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "in_progress")
        done = self.client.post(
            f"/tickets/{ticket['id']}/transition",
            headers=self.headers("admin"),
            json={"to": "resolved", "reason": "Admin closed"},
        )
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(done.json()["state"], "resolved")

    def test_reopen_within_7_days(self):
        ticket = self._create()
        with patch("app.api.tickets._now", return_value=NOW):
            self.client.post(
                f"/tickets/{ticket['id']}/transition",
                headers=self.headers("compliance"),
                json={"to": "in_progress"},
            )
            self.client.post(
                f"/tickets/{ticket['id']}/transition",
                headers=self.headers("compliance"),
                json={"to": "resolved", "reason": "Xong"},
            )
            ok = self.client.post(
                f"/tickets/{ticket['id']}/reopen",
                headers=self.headers("investor"),
            )
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["state"], "in_progress")

    def test_reopen_after_7_days_refused(self):
        ticket = self._create()
        with patch("app.api.tickets._now", return_value=NOW):
            self.client.post(
                f"/tickets/{ticket['id']}/transition",
                headers=self.headers("compliance"),
                json={"to": "in_progress"},
            )
            self.client.post(
                f"/tickets/{ticket['id']}/transition",
                headers=self.headers("compliance"),
                json={"to": "resolved", "reason": "Xong"},
            )
        late = NOW + timedelta(days=8)
        with patch("app.api.tickets._now", return_value=late):
            bad = self.client.post(
                f"/tickets/{ticket['id']}/reopen",
                headers=self.headers("investor"),
            )
        self.assertEqual(bad.status_code, 400, bad.text)

    def test_workflow_machine_edges_directly(self):
        t = Ticket(
            public_code="KN-2026-0099",
            user_id=INVESTOR.id,
            category="other",
            subject="direct",
            body="x",
            state="new",
            priority="normal",
            sla_due_at=NOW + timedelta(hours=48),
            created_at=NOW,
            updated_at=NOW,
        )
        self.db.add(t)
        self.db.commit()
        self.db.refresh(t)

        # Seed users for ownership checks (ids match SimpleNamespace actors).
        for u in (COMPLIANCE, INVESTOR, ADMIN):
            if self.db.get(User, u.id) is None:
                self.db.add(
                    User(
                        id=u.id,
                        username=f"wf{u.id}",
                        display_name=f"WF{u.id}",
                        role_label=u.role_label,
                        address="0x" + f"{u.id:02d}" * 20,
                    )
                )
        self.db.commit()

        wf.transition(self.db, t, "in_progress", COMPLIANCE, now=NOW)
        self.assertEqual(t.state, "in_progress")
        wf.transition(self.db, t, "waiting_other", ADMIN, now=NOW)
        self.assertEqual(t.state, "waiting_other")
        # owner=True must not block compliance/admin on this edge.
        wf.transition(self.db, t, "in_progress", COMPLIANCE, now=NOW)
        self.assertEqual(t.state, "in_progress")
        with self.assertRaises(wf.TransitionError) as ctx:
            wf.transition(self.db, t, "resolved", COMPLIANCE, now=NOW, reason="")
        self.assertEqual(ctx.exception.code, "reason_required")
        wf.transition(self.db, t, "resolved", ADMIN, now=NOW, reason="done")
        self.assertEqual(t.state, "resolved")

    # ------------------------------------------------------------------ queue / assign / overdue

    def test_queue_filters_state_and_overdue(self):
        created_at = NOW - timedelta(hours=50)
        with patch("app.api.tickets._now", return_value=created_at):
            overdue = self._create(subject="Qua han")
        with patch("app.api.tickets._now", return_value=NOW):
            fresh = self._create(subject="Moi")
            self.client.post(
                f"/tickets/{fresh['id']}/transition",
                headers=self.headers("compliance"),
                json={"to": "in_progress"},
            )

            all_q = self.client.get("/tickets/queue", headers=self.headers("compliance"))
            self.assertEqual(all_q.status_code, 200, all_q.text)
            ids = {row["id"] for row in all_q.json()}
            self.assertIn(overdue["id"], ids)
            self.assertIn(fresh["id"], ids)

            overdue_q = self.client.get("/tickets/queue?overdue=true", headers=self.headers("compliance"))
            self.assertEqual(overdue_q.status_code, 200, overdue_q.text)
            o_ids = {row["id"] for row in overdue_q.json()}
            self.assertIn(overdue["id"], o_ids)
            self.assertNotIn(fresh["id"], o_ids)
            self.assertTrue(all(row["overdue"] for row in overdue_q.json()))

            new_q = self.client.get("/tickets/queue?state=new", headers=self.headers("compliance"))
            n_ids = {row["id"] for row in new_q.json()}
            self.assertIn(overdue["id"], n_ids)
            self.assertNotIn(fresh["id"], n_ids)

    def test_assign_ticket(self):
        ticket = self._create()
        r = self.client.post(
            f"/tickets/{ticket['id']}/assign",
            headers=self.headers("compliance"),
            json={"assignee_id": self.users["compliance"].id},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["assignee_id"], self.users["compliance"].id)

    def test_investor_cannot_access_queue(self):
        r = self.client.get("/tickets/queue", headers=self.headers("investor"))
        self.assertEqual(r.status_code, 403)

    def test_create_notifies_compliance(self):
        before = self.db.query(Notification).count()
        self._create(subject="Can thong bao")
        after = self.db.query(Notification).filter(Notification.user_id == self.users["compliance"].id).count()
        self.assertGreater(after, 0)
        self.assertGreaterEqual(self.db.query(Notification).count(), before + 1)


class TestTicketsMigration(unittest.TestCase):
    def test_0025_upgrade_and_downgrade_on_scratch_db(self):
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
            eng_up = create_engine(url)
            try:
                insp = sa_inspect(eng_up)
                tables_up = set(insp.get_table_names())
                self.assertIn("tickets", tables_up)
                self.assertIn("ticket_messages", tables_up)
                cols = {c["name"] for c in insp.get_columns("tickets")}
                for col in (
                    "public_code",
                    "user_id",
                    "asset_id",
                    "category",
                    "subject",
                    "body",
                    "state",
                    "priority",
                    "sla_due_at",
                    "first_response_at",
                    "assignee_id",
                ):
                    self.assertIn(col, cols)
            finally:
                eng_up.dispose()

            run("downgrade", "0024")
            eng_down = create_engine(url)
            try:
                tables_down = set(sa_inspect(eng_down).get_table_names())
                self.assertNotIn("tickets", tables_down)
                self.assertNotIn("ticket_messages", tables_down)
            finally:
                eng_down.dispose()


if __name__ == "__main__":
    unittest.main()
