"""P3-05: enforcement reason codes + auditor read-only portal (TDD)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import (
    AuditSign,
    Base,
    EnforcementAction,
    MarketListing,
    Order,
    RealEstate,
    StateTransition,
    User,
    get_db,
)
from app.services.auth import create_access_token

NOW = datetime(2026, 12, 14, 10, 0, 0)
SHA = "ab" * 32
TOKEN = 10**18


class EnforcementAuditUnitTest(unittest.TestCase):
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
            ("compliance", "compliance"),
            ("issuer", "issuer"),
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
            title="Can ho P3-05",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="P305",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "cc" * 20,
            valuation="100000000000",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        self.asset = asset
        self.asset_id = asset.id
        claims = patch("app.api.forced.onchainid.available", return_value=False)
        claims.start()
        self.addCleanup(claims.stop)

    def headers(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[username]}"}

    def _fake_token(self, *, balance: int = 10 * TOKEN, frozen: bool = False):
        token = MagicMock()
        token.functions.balanceOf.return_value.call.return_value = balance
        token.functions.isFrozen.return_value.call.return_value = frozen
        token.functions.setFrozen.return_value = MagicMock()
        token.functions.forcedTransfer.return_value = MagicMock()
        return token

    # ------------------------------------------------------------------ reason codes / freeze

    def test_freeze_requires_reason_code_and_basis(self):
        with patch("app.api.kyc.asset_token", return_value=self._fake_token()), patch(
            "app.api.kyc.send_role_tx", return_value="0x" + "11" * 32
        ):
            missing = self.client.post(
                "/kyc/freeze",
                headers=self.headers("compliance"),
                json={"asset_id": self.asset_id, "user_id": self.users["investor"].id, "frozen": True},
            )
            self.assertEqual(missing.status_code, 400, missing.text)

            no_basis = self.client.post(
                "/kyc/freeze",
                headers=self.headers("compliance"),
                json={
                    "asset_id": self.asset_id,
                    "user_id": self.users["investor"].id,
                    "frozen": True,
                    "reason_code": "COURT_ORDER",
                    "reason_text": "Lenh toa an so 01",
                },
            )
            self.assertEqual(no_basis.status_code, 400, no_basis.text)

            ok = self.client.post(
                "/kyc/freeze",
                headers=self.headers("compliance"),
                json={
                    "asset_id": self.asset_id,
                    "user_id": self.users["investor"].id,
                    "frozen": True,
                    "reason_code": "COURT_ORDER",
                    "reason_text": "Lenh toa an so 01/2026",
                    "basis_doc_sha256": SHA,
                    "basis_doc_uri": "ipfs://court-order",
                },
            )
        self.assertEqual(ok.status_code, 200, ok.text)
        row = self.db.query(EnforcementAction).filter(EnforcementAction.kind == "freeze").one()
        self.assertEqual(row.reason_code, "COURT_ORDER")
        self.assertEqual(row.basis_doc_sha256, SHA)
        audit = (
            self.db.query(StateTransition)
            .filter(StateTransition.entity_type == "enforcement", StateTransition.to_state == "freeze")
            .one()
        )
        self.assertEqual(audit.reason_code, "COURT_ORDER")
        self.assertEqual(audit.attachment_sha256, SHA)

    def test_unfreeze_and_exempt_codes_skip_basis(self):
        with patch("app.api.kyc.asset_token", return_value=self._fake_token(frozen=True)), patch(
            "app.api.kyc.send_role_tx", return_value="0x" + "22" * 32
        ):
            r = self.client.post(
                "/kyc/freeze",
                headers=self.headers("compliance"),
                json={
                    "asset_id": self.asset_id,
                    "user_id": self.users["investor"].id,
                    "frozen": False,
                    "reason_code": "KYC_EXPIRED",
                    "reason_text": "KYC het han, mo bang de bo sung",
                },
            )
        self.assertEqual(r.status_code, 200, r.text)
        row = self.db.query(EnforcementAction).filter(EnforcementAction.kind == "unfreeze").one()
        self.assertEqual(row.reason_code, "KYC_EXPIRED")
        self.assertEqual(row.basis_doc_sha256, "")

    def test_other_requires_long_description(self):
        with patch("app.api.kyc.asset_token", return_value=self._fake_token()), patch(
            "app.api.kyc.send_role_tx", return_value="0x" + "33" * 32
        ):
            short = self.client.post(
                "/kyc/freeze",
                headers=self.headers("compliance"),
                json={
                    "asset_id": self.asset_id,
                    "user_id": self.users["investor"].id,
                    "frozen": True,
                    "reason_code": "OTHER",
                    "reason_text": "qua ngan",
                    "basis_doc_sha256": SHA,
                },
            )
        self.assertEqual(short.status_code, 400, short.text)

    # ------------------------------------------------------------------ forced transfer

    def test_forced_legacy_reason_maps_to_other(self):
        token = self._fake_token(balance=10 * TOKEN)
        with patch("app.api.forced.asset_token", return_value=token), patch(
            "app.api.forced._on_chain_verified", return_value=True
        ), patch("app.api.forced.send_role_tx", return_value="0x" + "44" * 32) as send:
            res = self.client.post(
                "/compliance/forced-transfer",
                headers=self.headers("compliance"),
                json={
                    "asset_id": self.asset_id,
                    "from_user_id": self.users["investor"].id,
                    "to_user_id": self.users["investor2"].id,
                    "amount": str(2 * TOKEN),
                    "reason": "  Mat khoa vi, da xac minh  ",
                },
            )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["reason"], "Mat khoa vi, da xac minh")
        note = __import__("json").loads(send.call_args.kwargs["note"])
        self.assertEqual(note["reason"], "Mat khoa vi, da xac minh")
        row = self.db.query(EnforcementAction).filter(EnforcementAction.kind == "forced_transfer").one()
        self.assertEqual(row.reason_code, "OTHER")
        self.assertEqual(row.reason_text, "Mat khoa vi, da xac minh")

    def test_forced_with_reason_code_requires_basis_unless_exempt(self):
        token = self._fake_token(balance=10 * TOKEN)
        with patch("app.api.forced.asset_token", return_value=token), patch(
            "app.api.forced._on_chain_verified", return_value=True
        ), patch("app.api.forced.send_role_tx", return_value="0x" + "55" * 32):
            bad = self.client.post(
                "/compliance/forced-transfer",
                headers=self.headers("compliance"),
                json={
                    "asset_id": self.asset_id,
                    "from_user_id": self.users["investor"].id,
                    "to_user_id": self.users["investor2"].id,
                    "amount": str(1 * TOKEN),
                    "reason_code": "AUTHORITY_DECISION",
                    "reason_text": "Quyet dinh UBCK",
                },
            )
            self.assertEqual(bad.status_code, 400, bad.text)

            ok = self.client.post(
                "/compliance/forced-transfer",
                headers=self.headers("compliance"),
                json={
                    "asset_id": self.asset_id,
                    "from_user_id": self.users["investor"].id,
                    "to_user_id": self.users["investor2"].id,
                    "amount": str(1 * TOKEN),
                    "reason_code": "ERROR_CORRECTION",
                    "reason_text": "Sua sai phan bo token do loi he thong",
                },
            )
        self.assertEqual(ok.status_code, 200, ok.text)
        row = (
            self.db.query(EnforcementAction)
            .filter(EnforcementAction.reason_code == "ERROR_CORRECTION")
            .one()
        )
        self.assertEqual(row.kind, "forced_transfer")

    # ------------------------------------------------------------------ auditor portal

    def test_auditor_router_is_get_only(self):
        from app.api import auditor as auditor_mod

        flat: set[str] = set()
        for r in auditor_mod.router.routes:
            flat |= set(getattr(r, "methods", None) or [])
        self.assertTrue(flat)
        self.assertTrue(flat <= {"GET", "HEAD", "OPTIONS"})
        self.assertNotIn("POST", flat)
        self.assertNotIn("PUT", flat)
        self.assertNotIn("PATCH", flat)
        self.assertNotIn("DELETE", flat)

    def test_auditor_forbidden_on_write_endpoints(self):
        """Auditor is blocked on every authenticated write route (auth._enforce_read_only).

        Exceptions: /auth/* (login/logout), docs/openapi, and P2-06 period-report sign.
        """
        import re

        from fastapi.routing import APIRoute

        def _api_routes():
            out: list[APIRoute] = []
            for route in app.routes:
                if isinstance(route, APIRoute):
                    out.append(route)
                elif type(route).__name__ == "_IncludedRouter":
                    for sub in route.original_router.routes:
                        if isinstance(sub, APIRoute):
                            out.append(sub)
            return out

        period_sign = re.compile(r"^/operations/period-reports/[^/]+/sign$")
        skip_prefixes = ("/auth/", "/docs", "/openapi", "/redoc", "/health")
        write_methods = {"POST", "PUT", "PATCH", "DELETE"}
        checked = 0
        for route in _api_routes():
            methods = set(route.methods or [])
            path = route.path
            if not (methods & write_methods):
                continue
            if any(path.startswith(p) for p in skip_prefixes):
                continue
            if period_sign.match(path.rstrip("/")):
                continue  # P2-06: auditor may countersign period reports
            for method in methods & write_methods:
                concrete = path
                while "{" in concrete and "}" in concrete:
                    start = concrete.index("{")
                    end = concrete.index("}", start)
                    concrete = concrete[:start] + "1" + concrete[end + 1 :]
                with self.subTest(method=method, path=concrete):
                    r = self.client.request(
                        method,
                        concrete,
                        headers=self.headers("auditor"),
                        json={} if method in ("POST", "PUT", "PATCH") else None,
                    )
                    self.assertEqual(
                        r.status_code,
                        403,
                        f"{method} {concrete} -> {r.status_code}: {r.text[:200]}",
                    )
                    checked += 1
        self.assertGreater(checked, 20)

    def test_auditor_audit_log_merges_sources_and_verify(self):
        self.db.add(
            EnforcementAction(
                kind="freeze",
                asset_id=self.asset_id,
                target_user_id=self.users["investor"].id,
                reason_code="AML_SUSPICION",
                reason_text="Giao dich bat thuong",
                basis_doc_sha256=SHA,
                basis_doc_uri="ipfs://aml",
                tx_hash="0x" + "66" * 32,
                actor_id=self.users["compliance"].id,
                created_at=NOW,
            )
        )
        self.db.add(
            AuditSign(
                user_id=self.users["compliance"].id,
                role_label="compliance",
                action="freeze",
                contract="AssetToken",
                tx_hash="0x" + "66" * 32,
                payload="note",
                created_at=NOW,
            )
        )
        self.db.commit()
        with patch("app.api.auditor.wf.verify_chain", return_value=(True, None)), patch(
            "app.api.auditor.audit_anchor.verify",
            return_value={"chain_ok": True, "entries": 0, "anchored": None, "matches": None, "ok": True},
        ):
            r = self.client.get("/auditor/audit-log", headers=self.headers("auditor"))
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertIn("items", body)
        self.assertIn("verify", body)
        self.assertTrue(body["verify"]["chain_ok"])
        kinds = {i.get("source") for i in body["items"]}
        self.assertIn("enforcement", kinds)
        self.assertIn("audit_sign", kinds)

        denied = self.client.get("/auditor/audit-log", headers=self.headers("investor"))
        self.assertEqual(denied.status_code, 403, denied.text)

    def test_reconcile_holders_escrow_orders(self):
        listing = MarketListing(
            chain_id=7,
            seller_address=self.users["investor"].address,
            real_estate_id=self.asset_id,
            token_address=self.asset.token_address,
            amount=str(5 * TOKEN),
            remaining=str(3 * TOKEN),
            price_per_token="50000000",
            active=True,
        )
        self.db.add(listing)
        order = Order(
            asset_id=self.asset_id,
            user_id=self.users["investor"].id,
            maker=self.users["investor"].address,
            asset_token=self.asset.token_address,
            side="sell",
            amount_raw=str(4 * TOKEN),
            filled_raw=str(1 * TOKEN),
            price_raw="50000000",
            expiry=2_000_000_000,
            nonce=1,
            salt="1",
            order_hash="0x" + "77" * 32,
            signature="0x" + "88" * 65,
            status="partially_filled",
        )
        self.db.add(order)
        self.db.commit()

        inv = self.users["investor"].address
        with patch("app.api.auditor.holders_at", return_value={inv: 7 * TOKEN}), patch(
            "app.api.auditor.with_escrow_owners", side_effect=lambda b, *_a, **_k: b
        ), patch("app.api.auditor.asset_token", return_value=self._fake_token()), patch(
            "app.api.auditor.get_web3"
        ) as w3, patch("app.api.auditor.marketplace_escrow", return_value={inv: 3 * TOKEN}), patch(
            "app.api.auditor.load_deployments",
            return_value={"Marketplace": "0x" + "aa" * 20, "OfferingEscrow": "0x" + "bb" * 20, "MockUSDC": "0x" + "dd" * 20},
        ), patch("app.api.auditor.contract") as c_factory, patch(
            "app.api.auditor.orderbook_svc.settlement_contract"
        ) as settle:
            w3.return_value.eth.block_number = 100
            market = MagicMock()
            usdc = MagicMock()
            usdc.functions.balanceOf.return_value.call.return_value = 0
            escrow = MagicMock()

            def _contract(name, **_kw):
                if name == "Marketplace":
                    return market
                if name == "MockUSDC":
                    return usdc
                if name == "OfferingEscrow":
                    return escrow
                return MagicMock()

            c_factory.side_effect = _contract
            settle_c = MagicMock()
            settle_c.functions.filled.return_value.call.return_value = 1 * TOKEN
            settle.return_value = settle_c

            h = self.client.get(
                f"/auditor/reconcile/holders/{self.asset_id}",
                headers=self.headers("auditor"),
            )
            e = self.client.get("/auditor/reconcile/escrow", headers=self.headers("admin"))
            o = self.client.get("/auditor/reconcile/orders", headers=self.headers("auditor"))

        self.assertEqual(h.status_code, 200, h.text)
        self.assertIn("rows", h.json())
        self.assertEqual(e.status_code, 200, e.text)
        self.assertIn("marketplace", e.json())
        self.assertTrue(e.json()["offering_escrow"][0]["match"])
        self.assertEqual(o.status_code, 200, o.text)
        rows = o.json()["rows"]
        self.assertTrue(any(r.get("match") for r in rows))
        self.assertIn("total_orders", o.json())

    def test_offering_escrow_flags_stuck_musdc_when_no_open_offerings(self):
        with patch("app.api.auditor.load_deployments", return_value={
            "OfferingEscrow": "0x" + "bb" * 20,
            "MockUSDC": "0x" + "dd" * 20,
        }), patch("app.api.auditor.contract") as c_factory:
            usdc = MagicMock()
            usdc.functions.balanceOf.return_value.call.return_value = 50_000_000
            c_factory.return_value = usdc
            r = self.client.get("/auditor/reconcile/escrow", headers=self.headers("auditor"))
        self.assertEqual(r.status_code, 200, r.text)
        row = r.json()["offering_escrow"][0]
        self.assertFalse(row["match"])
        self.assertEqual(row["severity"], "bad")
        self.assertEqual(row["db_open_offerings"], 0)

    def test_marketplace_detects_orphan_escrow_without_active_listings(self):
        inv = self.users["investor"].address
        with patch("app.api.auditor.load_deployments", return_value={"Marketplace": "0x" + "aa" * 20}), patch(
            "app.api.auditor.marketplace_escrow", return_value={inv: 2 * TOKEN}
        ), patch("app.api.auditor.get_web3") as w3, patch("app.api.auditor.contract", return_value=MagicMock()):
            w3.return_value.eth.block_number = 42
            r = self.client.get("/auditor/reconcile/escrow", headers=self.headers("auditor"))
        self.assertEqual(r.status_code, 200, r.text)
        rows = r.json()["marketplace"]
        self.assertTrue(any(not x.get("match") and int(x.get("db_listings_remaining") or 0) == 0 for x in rows))

    def test_audit_log_asset_filter_exact_json(self):
        self.db.add(
            AuditSign(
                user_id=self.users["compliance"].id,
                role_label="compliance",
                action="freeze",
                contract="AssetToken",
                tx_hash="0x" + "11" * 32,
                payload='args | {"asset_id": 10, "reason": "x"}',
                created_at=NOW,
            )
        )
        self.db.add(
            AuditSign(
                user_id=self.users["compliance"].id,
                role_label="compliance",
                action="freeze",
                contract="AssetToken",
                tx_hash="0x" + "22" * 32,
                payload=f'args | {{"asset_id": {self.asset_id}, "reason": "y"}}',
                created_at=NOW,
            )
        )
        self.db.commit()
        with patch("app.api.auditor.wf.verify_chain", return_value=(True, None)), patch(
            "app.api.auditor.audit_anchor.verify",
            return_value={"chain_ok": True, "entries": 0, "anchored": None, "matches": None, "ok": True},
        ):
            r = self.client.get(
                f"/auditor/audit-log?asset_id={self.asset_id}&entity_type=audit_sign",
                headers=self.headers("auditor"),
            )
        self.assertEqual(r.status_code, 200, r.text)
        items = r.json()["items"]
        self.assertEqual(len(items), 1)
        self.assertIn(f'"asset_id": {self.asset_id}', items[0]["payload"])

    def test_auditor_csv_exports(self):
        self.db.add(
            EnforcementAction(
                kind="freeze",
                asset_id=self.asset_id,
                target_user_id=self.users["investor"].id,
                reason_code="COURT_ORDER",
                reason_text="Toa an",
                basis_doc_sha256=SHA,
                actor_id=self.users["compliance"].id,
                created_at=NOW,
            )
        )
        self.db.commit()
        with patch("app.api.auditor.wf.verify_chain", return_value=(True, None)), patch(
            "app.api.auditor.audit_anchor.verify",
            return_value={"chain_ok": True, "entries": 0, "anchored": None, "matches": None, "ok": True},
        ), patch("app.api.auditor.holders_at", return_value={}), patch(
            "app.api.auditor.with_escrow_owners", side_effect=lambda b, *_a, **_k: b
        ), patch("app.api.auditor.asset_token", return_value=self._fake_token()), patch(
            "app.api.auditor.get_web3"
        ) as w3:
            w3.return_value.eth.block_number = 1
            for name in ("audit-log", "holders", "enforcement", "reconcile"):
                with self.subTest(report=name):
                    path = f"/auditor/export/{name}.csv"
                    if name == "holders":
                        path = f"/auditor/export/holders.csv?asset_id={self.asset_id}"
                    r = self.client.get(path, headers=self.headers("auditor"))
                    self.assertEqual(r.status_code, 200, r.text)
                    self.assertIn("text/csv", r.headers.get("content-type", ""))
                    self.assertTrue(r.content.startswith(b"\xef\xbb\xbf") or b"," in r.content)


class TestEnforcementMigration(unittest.TestCase):
    def test_0026_upgrade_and_downgrade_on_scratch_db(self):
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
                self.assertIn("enforcement_actions", set(insp.get_table_names()))
                cols = {c["name"] for c in insp.get_columns("enforcement_actions")}
                for col in (
                    "id",
                    "kind",
                    "asset_id",
                    "target_user_id",
                    "reason_code",
                    "reason_text",
                    "basis_doc_sha256",
                    "basis_doc_uri",
                    "tx_hash",
                    "actor_id",
                    "created_at",
                ):
                    self.assertIn(col, cols)
            finally:
                eng_up.dispose()

            run("downgrade", "0025")
            eng_down = create_engine(url)
            try:
                self.assertNotIn("enforcement_actions", set(sa_inspect(eng_down).get_table_names()))
            finally:
                eng_down.dispose()


if __name__ == "__main__":
    unittest.main()
