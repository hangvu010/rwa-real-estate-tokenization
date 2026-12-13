"""P2-06: Period reports (EIP-712 Issuer+Auditor) + Merkle distribution with withholding tax."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.main import app
from app.models.db import (
    AssetDossier,
    Base,
    DividendDistribution,
    DividendPayout,
    LedgerEntry,
    PeriodReport,
    RealEstate,
    ReservePolicy,
    User,
    get_db,
)
from app.services import eip712
from app.services.auth import create_access_token
from app.services import period_reports as pr_svc
from app.services.period_reports import PERIOD_REPORT_TYPE, apply_tax, period_report_typed_data


class PeriodReportUnitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(
            f"sqlite:///{self.tmp.name}",
            connect_args={"check_same_thread": False},
        )
        self.addCleanup(self.engine.dispose)
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))

        self.reports_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.reports_dir.cleanup)
        self._reports_dir_patch = mock.patch.object(pr_svc, "REPORTS_DIR", Path(self.reports_dir.name))
        self._reports_dir_patch.start()
        self.addCleanup(self._reports_dir_patch.stop)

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

        self.issuer_acct = Account.create()
        self.auditor_acct = Account.create()
        self.investor_acct = Account.create()

        self.users: dict[str, User] = {}
        self.tokens: dict[str, str] = {}
        specs = [
            ("admin", "admin", Account.create()),
            ("issuer", "issuer", self.issuer_acct),
            ("investor", "investor", self.investor_acct),
            ("property_manager", "property_manager", Account.create()),
            ("auditor", "auditor", self.auditor_acct),
            ("compliance", "compliance", Account.create()),
        ]
        for i, (username, role, acct) in enumerate(specs, start=1):
            u = User(
                username=username,
                display_name=username,
                role_label=role,
                address=acct.address,
            )
            self.db.add(u)
            self.db.commit()
            self.db.refresh(u)
            self.users[username] = u
            self.tokens[username] = create_access_token(u, self.db)
            setattr(self, f"{username}_key", "0x" + acct.key.hex())

        asset = RealEstate(
            title="Can ho P2-06",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="P206",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "bb" * 20,
            valuation="50000000000",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        self.asset_id = asset.id

        # Dossier-backed asset (requires approved period report for Merkle).
        dossier = AssetDossier(
            issuer_id=self.users["issuer"].id,
            state="operating",
            title="Can ho P2-06",
            subtype="apartment",
            address="Q1",
            real_estate_id=asset.id,
            token_address=asset.token_address,
        )
        self.db.add(dossier)
        self.db.commit()

        # Legacy asset without dossier.
        legacy = RealEstate(
            title="Legacy lab asset",
            subtype="apartment",
            location="Lab",
            symbol="LEG",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "cc" * 20,
            valuation="1000000000",
        )
        self.db.add(legacy)
        self.db.commit()
        self.db.refresh(legacy)
        self.legacy_id = legacy.id

        self.db.add(
            ReservePolicy(
                asset_id=self.asset_id,
                vacancy_bps=300,
                maintenance_bps=200,
                updated_by=self.users["property_manager"].id,
            )
        )
        self.db.add(
            LedgerEntry(
                asset_id=self.asset_id,
                period="2026-03",
                kind="income",
                category="rent",
                amount_raw="10000000",
                doc_sha256="a" * 64,
                created_by=self.users["property_manager"].id,
            )
        )
        self.db.add(
            LedgerEntry(
                asset_id=self.asset_id,
                period="2026-03",
                kind="expense",
                category="management_fee",
                amount_raw="1000000",
                doc_sha256="b" * 64,
                created_by=self.users["property_manager"].id,
            )
        )
        self.db.commit()

    def headers(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[username]}"}

    def _create_report(self, period: str = "2026-03", as_user: str = "issuer") -> dict:
        r = self.client.post(
            f"/operations/assets/{self.asset_id}/period-reports",
            json={"period": period},
            headers=self.headers(as_user),
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _sign(self, report_id: int, username: str) -> dict:
        td = self.client.get(
            f"/operations/period-reports/{report_id}/typed-data",
            headers=self.headers(username),
        )
        self.assertEqual(td.status_code, 200, td.text)
        typed = td.json()["typed_data"]
        # Restore uint types for eth_account (API may stringify).
        msg = typed["message"]
        if isinstance(msg.get("distributable"), str):
            msg["distributable"] = int(msg["distributable"])
        key = getattr(self, f"{username}_key")
        sig = eip712.sign(typed, key)
        r = self.client.post(
            f"/operations/period-reports/{report_id}/sign",
            json={"signature": sig},
            headers=self.headers(username),
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    # ------------------------------------------------------------------ schema

    def test_period_reports_table_and_dividend_columns(self):
        tables = set(sa_inspect(self.engine).get_table_names())
        self.assertIn("period_reports", tables)
        cols = {c["name"] for c in sa_inspect(self.engine).get_columns("dividend_distributions")}
        self.assertIn("period_report_id", cols)
        self.assertIn("tax_bps", cols)
        payout_cols = {c["name"] for c in sa_inspect(self.engine).get_columns("dividend_payouts")}
        self.assertTrue({"gross_raw", "tax_raw", "net_raw"} <= payout_cols)

    def test_migration_upgrade_downgrade(self):
        import subprocess
        import sys
        from pathlib import Path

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
            eng = sa.create_engine(url)
            try:
                insp = sa_inspect(eng)
                self.assertIn("period_reports", insp.get_table_names())
                cols = {c["name"] for c in insp.get_columns("dividend_distributions")}
                self.assertIn("period_report_id", cols)
                self.assertIn("tax_bps", cols)
            finally:
                eng.dispose()
            run("downgrade", "0019")
            eng2 = sa.create_engine(url)
            try:
                self.assertNotIn("period_reports", sa_inspect(eng2).get_table_names())
            finally:
                eng2.dispose()
            run("upgrade", "head")

    # ------------------------------------------------------------------ create from ledger

    def test_create_report_from_p205_summary_no_manual_totals(self):
        body = self._create_report()
        # income 10_000_000 - expense 1_000_000 - reserves 3%+2% of income
        # vacancy=300000, maintenance=200000 → distributable=8_500_000
        self.assertEqual(body["period"], "2026-03")
        self.assertEqual(body["income_raw"], "10000000")
        self.assertEqual(body["expense_raw"], "1000000")
        self.assertEqual(body["distributable_raw"], "8500000")
        self.assertEqual(body["status"], "pending_signatures")
        self.assertTrue(body["report_sha256"])
        self.assertEqual(len(body["report_sha256"]), 64)
        self.assertEqual(body["report_uri"], f"/operations/period-reports/{body['id']}/file")
        self.assertFalse(body["report_uri"].startswith("file:"))

    def test_loss_period_clamps_distributable_for_eip712(self):
        """expense > income → distributable_raw stored as 0; typed data uint256 still works."""
        self.db.add(
            LedgerEntry(
                asset_id=self.asset_id,
                period="2026-05",
                kind="income",
                category="rent",
                amount_raw="1000000",
                doc_sha256="c" * 64,
                created_by=self.users["property_manager"].id,
            )
        )
        self.db.add(
            LedgerEntry(
                asset_id=self.asset_id,
                period="2026-05",
                kind="expense",
                category="maintenance",
                amount_raw="5000000",
                doc_sha256="d" * 64,
                created_by=self.users["property_manager"].id,
            )
        )
        self.db.commit()
        body = self._create_report(period="2026-05")
        self.assertEqual(body["distributable_raw"], "0")
        self.assertIn("lỗ", (body.get("zero_reason") or "").lower())
        signed = int(body["summary"]["signed_distributable_raw"])
        self.assertLess(signed, 0)

        td = self.client.get(
            f"/operations/period-reports/{body['id']}/typed-data",
            headers=self.headers("issuer"),
        )
        self.assertEqual(td.status_code, 200, td.text)
        msg = td.json()["typed_data"]["message"]
        self.assertEqual(int(msg["distributable"]), 0)

        with mock.patch("app.services.period_reports.anchor_report_hash", return_value="0xloss"):
            self._sign(body["id"], "issuer")
            approved = self._sign(body["id"], "auditor")
        self.assertEqual(approved["status"], "approved")

    def test_investor_cannot_create_report(self):
        r = self.client.post(
            f"/operations/assets/{self.asset_id}/period-reports",
            json={"period": "2026-03"},
            headers=self.headers("investor"),
        )
        self.assertEqual(r.status_code, 403)

    # ------------------------------------------------------------------ EIP-712 dual sign

    def test_both_issuer_and_auditor_required_for_approved(self):
        report = self._create_report()
        rid = report["id"]

        after_issuer = self._sign(rid, "issuer")
        self.assertEqual(after_issuer["status"], "pending_signatures")
        self.assertTrue(after_issuer["issuer_signature"])
        self.assertFalse(after_issuer["auditor_signature"])

        with mock.patch("app.services.period_reports.anchor_report_hash", return_value="0xabc"):
            after_auditor = self._sign(rid, "auditor")
        self.assertEqual(after_auditor["status"], "approved")
        self.assertTrue(after_auditor["auditor_signature"])
        self.assertEqual(after_auditor["registry_tx"], "0xabc")

    def test_anchor_failure_blocks_approval(self):
        report = self._create_report()
        rid = report["id"]
        self._sign(rid, "issuer")
        with mock.patch(
            "app.services.period_reports.anchor_report_hash",
            side_effect=pr_svc.PeriodReportError("Neo DocumentRegistry thất bại", status=502),
        ):
            td = self.client.get(
                f"/operations/period-reports/{rid}/typed-data",
                headers=self.headers("auditor"),
            ).json()["typed_data"]
            msg = td["message"]
            if isinstance(msg.get("distributable"), str):
                msg["distributable"] = int(msg["distributable"])
            sig = eip712.sign(td, self.auditor_key)
            r = self.client.post(
                f"/operations/period-reports/{rid}/sign",
                json={"signature": sig},
                headers=self.headers("auditor"),
            )
        self.assertEqual(r.status_code, 502, r.text)
        got = self.client.get(
            f"/operations/period-reports/{rid}",
            headers=self.headers("issuer"),
        ).json()
        self.assertEqual(got["status"], "pending_signatures")
        self.assertTrue(got["issuer_signature"])
        self.assertFalse(got["auditor_signature"])

    def test_anchor_report_hash_offline_skips_chain(self):
        report = self._create_report()
        row = self.db.get(PeriodReport, report["id"])
        with mock.patch.object(pr_svc, "_registry_available", return_value=False):
            self.assertIsNone(pr_svc.anchor_report_hash(self.db, row, self.users["issuer"]))

    def _mock_anchor_chain_deps(self):
        """Patch typed-data / key / registry so tests reach send_address_tx."""
        fake_td = {
            "types": {"EIP712Domain": [], "DocumentAttestation": []},
            "primaryType": "DocumentAttestation",
            "domain": {},
            "message": {},
        }
        return mock.patch.multiple(
            pr_svc,
            _registry_available=mock.Mock(return_value=True),
            build_anchor_typed_data=mock.Mock(return_value=fake_td),
            _issuer_key=mock.Mock(return_value=self.issuer_key),
        )

    def test_anchor_report_hash_chain_failure_raises(self):
        report = self._create_report()
        row = self.db.get(PeriodReport, report["id"])
        with self._mock_anchor_chain_deps():
            with mock.patch.object(eip712, "sign", return_value="0x" + "ab" * 65):
                with mock.patch.object(eip712, "tx_args_attestation", return_value=()):
                    with mock.patch.object(eip712, "registry_contract") as reg:
                        reg.return_value.functions.attest.return_value = object()
                        with mock.patch(
                            "app.services.chain.send_address_tx",
                            side_effect=RuntimeError("revert"),
                        ) as send:
                            with self.assertRaises(pr_svc.PeriodReportError) as ctx:
                                pr_svc.anchor_report_hash(self.db, row, self.users["issuer"])
                        send.assert_called_once()
        self.assertEqual(ctx.exception.status, 502)

    def test_anchor_report_hash_chain_success(self):
        report = self._create_report()
        row = self.db.get(PeriodReport, report["id"])
        with self._mock_anchor_chain_deps():
            with mock.patch.object(eip712, "sign", return_value="0x" + "ab" * 65):
                with mock.patch.object(eip712, "tx_args_attestation", return_value=()):
                    with mock.patch.object(eip712, "registry_contract") as reg:
                        reg.return_value.functions.attest.return_value = object()
                        with mock.patch(
                            "app.services.chain.send_address_tx",
                            return_value="0x" + "cd" * 32,
                        ) as send:
                            tx = pr_svc.anchor_report_hash(self.db, row, self.users["issuer"])
                        send.assert_called_once()
        self.assertEqual(tx, "0x" + "cd" * 32)

    def test_investor_downloads_period_report_with_payout(self):
        report = self._create_report()
        with mock.patch("app.services.period_reports.anchor_report_hash", return_value=None):
            self._sign(report["id"], "issuer")
            approved = self._sign(report["id"], "auditor")
        self.assertEqual(approved["status"], "approved")
        dist = DividendDistribution(
            real_estate_id=self.asset_id,
            token_address="0x" + "bb" * 20,
            period_label=report["period"],
            notes="",
            total_amount="0",
            distributed_amount="0",
            snapshot_block=1,
            eligible_supply="100",
            recipients_count=1,
            status="published",
            distributed_by=self.users["issuer"].id,
            mode="merkle",
            period_report_id=report["id"],
        )
        self.db.add(dist)
        self.db.commit()
        self.db.refresh(dist)
        self.db.add(
            DividendPayout(
                distribution_id=dist.id,
                investor_id=self.users["investor"].id,
                investor_address=self.users["investor"].address,
                balance="100",
                share_bps=10000,
                amount="0",
                status="published",
                gross_raw="0",
                tax_raw="0",
                net_raw="0",
            )
        )
        self.db.commit()
        r = self.client.get(
            f"/operations/period-reports/{report['id']}/file",
            headers=self.headers("investor"),
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("wordprocessingml", r.headers.get("content-type", ""))

    def test_investor_cannot_download_report_without_payout(self):
        report = self._create_report()
        with mock.patch("app.services.period_reports.anchor_report_hash", return_value=None):
            self._sign(report["id"], "issuer")
            self._sign(report["id"], "auditor")
        r = self.client.get(
            f"/operations/period-reports/{report['id']}/file",
            headers=self.headers("investor"),
        )
        self.assertEqual(r.status_code, 403, r.text)

    def test_typed_data_is_period_report_struct(self):
        report = self._create_report()
        td = self.client.get(
            f"/operations/period-reports/{report['id']}/typed-data",
            headers=self.headers("issuer"),
        ).json()["typed_data"]
        self.assertEqual(td["primaryType"], "PeriodReport")
        fields = {f["name"]: f["type"] for f in td["types"]["PeriodReport"]}
        self.assertEqual(
            fields,
            {
                "assetToken": "address",
                "period": "string",
                "distributable": "uint256",
                "reportHash": "bytes32",
            },
        )
        self.assertEqual(PERIOD_REPORT_TYPE[0]["name"], "assetToken")

    def test_wrong_signer_rejected(self):
        report = self._create_report()
        td = self.client.get(
            f"/operations/period-reports/{report['id']}/typed-data",
            headers=self.headers("issuer"),
        ).json()["typed_data"]
        msg = td["message"]
        if isinstance(msg.get("distributable"), str):
            msg["distributable"] = int(msg["distributable"])
        # Investor signs with their key but posts as issuer → recover mismatch
        bad = eip712.sign(td, self.investor_key)
        r = self.client.post(
            f"/operations/period-reports/{report['id']}/sign",
            json={"signature": bad},
            headers=self.headers("issuer"),
        )
        self.assertIn(r.status_code, (400, 403), r.text)

    # ------------------------------------------------------------------ tax helpers

    def test_tax_bps_default_zero_and_configurable(self):
        gross, tax, net = apply_tax(1_000_000, 0)
        self.assertEqual((gross, tax, net), (1_000_000, 0, 1_000_000))
        gross, tax, net = apply_tax(1_000_000, 100)  # 1%
        self.assertEqual(tax, 10_000)
        self.assertEqual(net, 990_000)
        # No hard-coded dividend tax rate constant in service module.
        import app.services.period_reports as pr

        src = open(pr.__file__, encoding="utf-8").read()
        self.assertNotIn("DIVIDEND_TAX_BPS", src)
        self.assertNotIn("DEFAULT_DIVIDEND_TAX", src)

    # ------------------------------------------------------------------ merkle gate

    def test_dossier_asset_requires_approved_period_report(self):
        r = self.client.post(
            "/dividends/merkle",
            json={
                "asset_id": self.asset_id,
                "total_amount": "8500000",
                "period_label": "2026-03",
            },
            headers=self.headers("issuer"),
        )
        self.assertEqual(r.status_code, 409, r.text)
        detail = r.json()["detail"]
        if isinstance(detail, dict):
            self.assertEqual(detail.get("code"), "period_report_required")
        else:
            self.assertIn("period_report", str(detail))

    def test_unapproved_report_rejected_with_409(self):
        report = self._create_report()
        r = self.client.post(
            "/dividends/merkle",
            json={
                "asset_id": self.asset_id,
                "total_amount": "1",
                "period_label": "2026-03",
                "period_report_id": report["id"],
            },
            headers=self.headers("issuer"),
        )
        self.assertEqual(r.status_code, 409, r.text)
        detail = r.json()["detail"]
        code = detail.get("code") if isinstance(detail, dict) else detail
        self.assertIn("period_report_not_approved", str(code))

    def test_legacy_asset_keeps_old_merkle_path(self):
        """Legacy (no dossier) still allowed without period_report_id — fails later on chain, not 409 gate."""
        with mock.patch("app.api.dividends._distributor", side_effect=Exception("no chain")):
            with mock.patch("app.api.dividends._merkle_plan_or_400", side_effect=Exception("no chain")):
                # Gate should not fire period_report_required for legacy.
                # Call the helper that checks dossier requirement.
                from app.services.period_reports import require_period_report_for_dossier

                with self.assertRaises(Exception) as ctx:
                    # Simulate early check: legacy returns None (no requirement).
                    err = require_period_report_for_dossier(self.db, self.legacy_id, None)
                    self.assertIsNone(err)
                    raise RuntimeError("legacy_ok")
                self.assertEqual(str(ctx.exception), "legacy_ok")

    def test_zero_distributable_publishes_with_reason(self):
        # Empty period: no ledger → distributable 0, vacant True
        report = self._create_report(period="2026-04")
        self.assertEqual(report["distributable_raw"], "0")
        self.assertTrue(report.get("vacant") or report.get("zero_reason"))

        with mock.patch("app.services.period_reports.anchor_report_hash", return_value="0xdead"):
            self._sign(report["id"], "issuer")
            approved = self._sign(report["id"], "auditor")
        self.assertEqual(approved["status"], "approved")

        fake_plan = {
            "snapshot_block": 42,
            "eligible_supply": "100",
            "excluded": [],
            "payouts": [
                {
                    "address": self.users["investor"].address,
                    "user_id": self.users["investor"].id,
                    "balance": "100",
                    "share_bps": 10000,
                    "amount": "0",
                }
            ],
        }
        with mock.patch("app.api.dividends.merkle_plan", return_value=fake_plan):
            r = self.client.post(
                "/dividends/merkle",
                json={
                    "asset_id": self.asset_id,
                    "total_amount": "0",
                    "period_label": "2026-04",
                    "period_report_id": report["id"],
                    "tax_bps": 0,
                },
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["total_amount"], "0")
        self.assertEqual(body["status"], "published")
        self.assertIsNone(body.get("onchain_id"))
        self.assertTrue(body.get("notes") or body.get("zero_reason"))
        self.assertEqual(len(body.get("payouts") or []), 1)

        got = self.client.get(
            f"/operations/period-reports/{report['id']}",
            headers=self.headers("issuer"),
        ).json()
        self.assertEqual(got["status"], "distributed")

        mine = self.client.get("/dividends/mine", headers=self.headers("investor"))
        self.assertEqual(mine.status_code, 200, mine.text)
        items = mine.json()["items"]
        self.assertTrue(any(i.get("zero_reason") or i.get("status") == "published" for i in items), items)

    def test_merkle_plan_total_zero_keeps_zero_amount_holders(self):
        """Real merkle_plan(total=0) must still emit payout rows with amount \"0\" (not drop holders)."""
        from app.services.dividends_merkle import merkle_plan

        asset = self.db.get(RealEstate, self.asset_id)
        inv = self.users["investor"].address
        balances = {Web3.to_checksum_address(inv): 100}

        token = mock.MagicMock()
        token.functions.ISSUER_ROLE.return_value.call.return_value = b"\x01" * 32
        token.functions.hasRole.return_value.call.return_value = False
        token.functions.isFrozen.return_value.call.return_value = False

        registry = mock.MagicMock()
        registry.functions.isVerified.return_value.call.return_value = True

        w3 = mock.MagicMock()
        w3.eth.block_number = 99
        w3.eth.get_code.return_value = b""

        with mock.patch("app.services.dividends_merkle.get_web3", return_value=w3):
            with mock.patch("app.services.dividends_merkle.asset_token", return_value=token):
                with mock.patch("app.services.dividends_merkle.contract", return_value=registry):
                    with mock.patch("app.services.dividends_merkle.token_start_block", return_value=1):
                        with mock.patch(
                            "app.services.dividends_merkle.snapshot_balances",
                            return_value=(balances, "events+eth_call"),
                        ):
                            with mock.patch(
                                "app.services.dividends_merkle.with_escrow_owners",
                                side_effect=lambda b, *_a, **_k: b,
                            ):
                                plan = merkle_plan(asset, 0, self.db, snapshot_block=42)

        self.assertEqual(plan["total_amount"], "0")
        self.assertGreaterEqual(len(plan["payouts"]), 1)
        self.assertTrue(all(p["amount"] == "0" for p in plan["payouts"]))
        self.assertIsNone(plan["merkle_root"])

    def test_investor_download_matches_address_when_investor_id_null(self):
        report = self._create_report()
        with mock.patch("app.services.period_reports.anchor_report_hash", return_value=None):
            self._sign(report["id"], "issuer")
            self._sign(report["id"], "auditor")
        dist = DividendDistribution(
            real_estate_id=self.asset_id,
            token_address="0x" + "bb" * 20,
            period_label=report["period"],
            notes="",
            total_amount="0",
            distributed_amount="0",
            snapshot_block=1,
            eligible_supply="100",
            recipients_count=1,
            status="published",
            distributed_by=self.users["issuer"].id,
            mode="merkle",
            period_report_id=report["id"],
        )
        self.db.add(dist)
        self.db.commit()
        self.db.refresh(dist)
        self.db.add(
            DividendPayout(
                distribution_id=dist.id,
                investor_id=None,
                investor_address=self.users["investor"].address,
                balance="100",
                share_bps=10000,
                amount="0",
                status="published",
                gross_raw="0",
                tax_raw="0",
                net_raw="0",
            )
        )
        self.db.commit()
        r = self.client.get(
            f"/operations/period-reports/{report['id']}/file",
            headers=self.headers("investor"),
        )
        self.assertEqual(r.status_code, 200, r.text)

    def test_mine_includes_gross_tax_net_and_report_link(self):
        # Seed a payout row with tax fields
        dist = DividendDistribution(
            real_estate_id=self.asset_id,
            token_address="0x" + "bb" * 20,
            period_label="2026-03",
            notes="",
            total_amount="990000",
            distributed_amount="990000",
            snapshot_block=1,
            eligible_supply="100",
            recipients_count=1,
            status="open",
            distributed_by=self.users["issuer"].id,
            mode="merkle",
            tax_bps=100,
        )
        self.db.add(dist)
        self.db.commit()
        self.db.refresh(dist)
        self.db.add(
            DividendPayout(
                distribution_id=dist.id,
                investor_id=self.users["investor"].id,
                investor_address=self.users["investor"].address,
                balance="100",
                share_bps=10000,
                amount="990000",
                status="claimable",
                gross_raw="1000000",
                tax_raw="10000",
                net_raw="990000",
            )
        )
        self.db.commit()

        r = self.client.get("/dividends/mine", headers=self.headers("investor"))
        self.assertEqual(r.status_code, 200, r.text)
        item = r.json()["items"][0]
        self.assertEqual(item["gross_raw"], "1000000")
        self.assertEqual(item["tax_raw"], "10000")
        self.assertEqual(item["net_raw"], "990000")
        self.assertIn("period_report", item)

    def test_period_report_typed_data_offline_roundtrip(self):
        domain = eip712.make_domain(31337, "0x" + "11" * 20)
        # Override name for PeriodReport domain
        td = period_report_typed_data(
            domain,
            asset_token="0x" + "bb" * 20,
            period="2026-03",
            distributable=8500000,
            report_hash="0x" + "ab" * 32,
        )
        # Domain name for PeriodReport
        self.assertEqual(td["domain"]["name"], "TTCS-RWA-PeriodReport")
        sig = eip712.sign(td, self.issuer_key)
        self.assertEqual(
            eip712.recover(td, sig).lower(),
            self.issuer_acct.address.lower(),
        )

    def test_anchor_typed_data_uses_period_report_doc_type_and_nonce(self):
        report = self._create_report()
        row = self.db.get(PeriodReport, report["id"])
        asset = self.db.get(RealEstate, self.asset_id)
        with mock.patch.object(pr_svc, "_registry_available", return_value=False):
            td = pr_svc.build_anchor_typed_data(row, asset, self.users["issuer"], nonce=7)
        self.assertEqual(td["primaryType"], "DocumentAttestation")
        self.assertEqual(td["message"]["nonce"], 7)
        self.assertEqual(td["message"]["docType"], eip712.tag("PERIOD_REPORT"))
        self.assertEqual(td["message"]["purpose"], eip712.tag("ISSUER_ATTEST"))

    def test_apply_tax_to_plan_nets_and_rebuilds_tree(self):
        from app.api.dividends import _apply_tax_to_plan

        plan = {
            "payouts": [
                {"address": self.users["investor"].address, "amount": "1000000", "user_id": 1, "balance": "10", "share_bps": 5000},
                {"address": "0x" + "dd" * 20, "amount": "1000000", "user_id": 2, "balance": "10", "share_bps": 5000},
            ],
            "excluded": [],
            "eligible_supply": "20",
            "snapshot_block": 1,
        }
        out, net_total, tax_total = _apply_tax_to_plan(plan, 100)  # 1%
        self.assertEqual(tax_total, 20_000)
        self.assertEqual(net_total, 1_980_000)
        self.assertEqual(out["merkle_root"] is not None, True)
        for p in out["payouts"]:
            self.assertEqual(p["gross_raw"], "1000000")
            self.assertEqual(p["tax_raw"], "10000")
            self.assertEqual(p["net_raw"], "990000")
            self.assertEqual(p["amount"], "990000")
            self.assertTrue(isinstance(p["proof"], list))

    def test_issuer_cannot_read_other_issuer_report(self):
        other = Account.create()
        u = User(
            username="issuer2",
            display_name="issuer2",
            role_label="issuer",
            address=other.address,
        )
        self.db.add(u)
        self.db.commit()
        self.db.refresh(u)
        token = create_access_token(u, self.db)
        report = self._create_report()
        r = self.client.get(
            f"/operations/period-reports/{report['id']}",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(r.status_code, 404, r.text)


if __name__ == "__main__":
    unittest.main()
