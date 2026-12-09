"""TDD unit tests for Cụm 3 fixes (governance non-custodial retry & ownership/RBAC,
AML freeze status guard, chunked get_logs in holders & valuation oracle,
valuation RBAC & single predict(), multi-wallet dividends & CSV exports,
system reconcile deadline).
"""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import (
    AmlAlert,
    Base,
    DividendDistribution,
    DividendPayout,
    GovernanceAsset,
    GovernanceProposal,
    LinkedWallet,
    RealEstate,
    User,
    get_db,
)
from app.services.auth import get_current_user
from app.services.crypto import hash_password
from app.services.holders import holders_at
from app.services.valuation import oracle as O


class _Cum3Db(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        for uid, uname, role, addr in (
            (1, "admin", "admin", "0x" + "11" * 20),
            (2, "issuer", "issuer", "0x" + "22" * 20),
            (3, "compliance", "compliance", "0x" + "33" * 20),
            (4, "investorA", "investor", "0x" + "44" * 20),
            (5, "otherIssuer", "issuer", "0x" + "55" * 20),
            (6, "appraiser", "appraiser", "0x" + "66" * 20),
            (7, "property_manager", "property_manager", "0x" + "77" * 20),
            (8, "auditor", "auditor", "0x" + "88" * 20),
        ):
            self.db.add(
                User(
                    id=uid,
                    username=uname,
                    display_name=uname,
                    role_label=role,
                    address=addr,
                    password_hash=hash_password("lab"),
                )
            )
        self.db.commit()

        from app.main import app

        self.app = app
        self.as_user = self.db.get(User, 4)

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

    def _seed_asset(self, issuer_id: int = 2) -> RealEstate:
        row = RealEstate(
            id=1,
            title="Saigon Tower",
            subtype="apartment",
            location="Quận 1, TP.HCM",
            description="Asset",
            legal_status="Sổ hồng",
            metadata_uri="ipfs://QmMeta",
            metadata_cid="QmMeta",
            metadata_sha256="0x" + "aa" * 32,
            token_address="0x" + "ab" * 20,
            symbol="SGT",
            issuer_id=issuer_id,
        )
        self.db.add(row)
        self.db.commit()
        return row


class GovernanceFixesTest(_Cum3Db):
    def _seed_governance(self):
        asset = self._seed_asset(issuer_id=2)
        ga = GovernanceAsset(
            id=1,
            real_estate_id=asset.id,
            token_address=asset.token_address,
            governor_address="0x" + "a1" * 20,
            timelock_address="0x" + "a2" * 20,
            record_address="0x" + "a3" * 20,
            factory_address="0x" + "a4" * 20,
        )
        prop = GovernanceProposal(
            id=1,
            real_estate_id=asset.id,
            governor_address=ga.governor_address,
            proposal_id="12345",
            proposer=self.db.get(User, 4).address,
            description="# Update status\nBody",
            targets_json='["0x' + "a3" * 20 + '"]',
            values_json="[0]",
            calldatas_json='["0x1234"]',
            actions_json="[]",
            vote_start=10,
            vote_end=20,
            state="Succeeded",
        )
        self.db.add(ga)
        self.db.add(prop)
        self.db.commit()
        return asset, ga, prop

    def test_enable_and_fund_require_asset_owner(self):
        _, _, _ = self._seed_governance()
        self._as(5)  # another issuer
        with patch("app.api.governance.gov.require_available", return_value=None):
            r_en = self.client.post("/governance/assets/1/enable")
        self.assertEqual(r_en.status_code, 403, r_en.text)

        r_fund = self.client.post("/governance/assets/1/treasury", json={"amount": "1000000"})
        self.assertEqual(r_fund.status_code, 403, r_fund.text)

    def test_queue_execute_sync_advance_reject_restricted_roles(self):
        self._seed_governance()
        for uid in (6, 7, 8):  # appraiser, property_manager, auditor
            self._as(uid)
            for path, body in (
                ("/governance/proposals/1/queue", None),
                ("/governance/proposals/1/execute", None),
                ("/governance/sync", None),
                ("/governance/lab/advance", {"blocks": 1}),
            ):
                r = self.client.post(path, json=body)
                self.assertEqual(r.status_code, 403, f"uid={uid} {path} -> {r.status_code}: {r.text}")

    def test_non_custodial_retry_with_submitted_tx_bypasses_prechecks(self):
        self._seed_governance()
        self._as(4)  # investor
        fake_gov = MagicMock()
        fake_gov.functions.hashProposal.return_value.call.return_value = 999
        fake_gov.functions.proposalSnapshot.return_value.call.return_value = 50  # already mined
        fake_gov.functions.state.return_value.call.return_value = 5  # Queued (propose/queue retry) or 7 Executed
        fake_gov.functions.proposalEta.return_value.call.return_value = 9_999_999_999

        with (
            patch("app.api.governance.gov.require_available", return_value=None),
            patch("app.api.governance.gov.build_actions", return_value=(["0x" + "a3" * 20], [0], ["0x1234"], [])),
            patch("app.api.governance.gov.governor_of", return_value=fake_gov),
            patch("app.api.governance.submitted_tx_hashes", return_value=("0x" + "fe" * 32,)),
            patch("app.api.governance.send_address_tx", return_value="0x" + "fe" * 32) as m_send,
            patch("app.api.governance._apply_governor_receipt", return_value=[]),
            patch("app.api.governance._receipt", return_value={"gasUsed": 21000}),
            patch("app.api.governance._proposal_out", return_value={"id": 1, "state": "Queued"}),
            patch("app.api.governance.gov.asset_live", return_value={}),
            patch("app.api.governance.notify_role"),
            patch("app.api.governance.get_web3", return_value=SimpleNamespace(eth=SimpleNamespace(get_block=lambda _: {"timestamp": 100}))),
        ):
            r_prop = self.client.post(
                "/governance/proposals",
                json={"asset_id": 1, "title": "Update property status", "actions": [{"type": "set_status", "status": "Active"}]},
            )
            self.assertEqual(r_prop.status_code, 200, r_prop.text)
            r_q = self.client.post("/governance/proposals/1/queue")
            self.assertEqual(r_q.status_code, 200, r_q.text)
            r_ex = self.client.post("/governance/proposals/1/execute")
            self.assertEqual(r_ex.status_code, 200, r_ex.text)
            self.assertEqual(m_send.call_count, 3)


class AmlFreezeStatusTest(_Cum3Db):
    def test_freeze_rejects_dismissed_and_already_frozen_before_chain_tx(self):
        self._seed_asset()
        self.db.add_all(
            [
                AmlAlert(
                    id=10,
                    tx_hash="0x" + "11" * 32,
                    log_index=0,
                    kind="market_buy",
                    wallet="0x" + "44" * 20,
                    real_estate_id=1,
                    token_address="0x" + "ab" * 20,
                    risk_score=85.0,
                    status="dismissed",
                ),
                AmlAlert(
                    id=11,
                    tx_hash="0x" + "22" * 32,
                    log_index=0,
                    kind="market_buy",
                    wallet="0x" + "44" * 20,
                    real_estate_id=1,
                    token_address="0x" + "ab" * 20,
                    risk_score=90.0,
                    status="frozen",
                ),
                AmlAlert(
                    id=12,
                    tx_hash="0x" + "33" * 32,
                    log_index=0,
                    kind="market_buy",
                    wallet="0x" + "44" * 20,
                    real_estate_id=1,
                    token_address="0x" + "ab" * 20,
                    risk_score=95.0,
                    status="escalated",
                ),
            ]
        )
        self.db.commit()
        self._as(3)  # compliance

        with (
            patch("app.api.aml.asset_token", return_value=MagicMock()),
            patch("app.api.aml.send_role_tx", return_value="0x" + "aa" * 32) as m_tx,
            patch("app.api.aml._anchor", return_value=None),
        ):
            r1 = self.client.post("/compliance/aml/alerts/10/freeze", json={"note": "retry"})
            self.assertEqual(r1.status_code, 400, r1.text)
            r2 = self.client.post("/compliance/aml/alerts/11/freeze", json={"note": "retry"})
            self.assertEqual(r2.status_code, 400, r2.text)
            m_tx.assert_not_called()

            # Escalated -> frozen remains valid
            r3 = self.client.post("/compliance/aml/alerts/12/freeze", json={"note": "freeze"})
            self.assertEqual(r3.status_code, 200, r3.text)
            self.assertEqual(r3.json()["status"], "frozen")
            m_tx.assert_called_once()


class ChunkedLogsTest(unittest.TestCase):
    def test_holders_at_chunks_logs(self):
        fake_token = MagicMock()
        ev = fake_token.events.Transfer.return_value
        ev.get_logs.return_value = []
        holders_at(fake_token, block=4500)
        ranges = [(c.kwargs["from_block"], c.kwargs["to_block"]) for c in ev.get_logs.call_args_list]
        self.assertEqual(ranges, [(0, 1999), (2000, 3999), (4000, 4500)])

    def test_valuation_oracle_history_and_registry_chunk_logs(self):
        fake_oracle = MagicMock()
        fake_oracle.events.ValuationRecorded.return_value.get_logs.return_value = []
        fake_oracle.events.AppraisalAccepted.return_value.get_logs.return_value = []
        fake_oracle.events.AppraiserAdded.return_value.get_logs.return_value = []
        fake_w3 = SimpleNamespace(eth=SimpleNamespace(block_number=4200))

        with (
            patch("app.services.valuation.oracle.oracle", return_value=fake_oracle),
            patch("app.services.valuation.oracle.get_web3", return_value=fake_w3),
            patch("app.services.valuation.oracle.lab_appraisers", return_value=[]),
        ):
            O.history("0x" + "ab" * 20)
            O.registry()

        rec_ranges = [
            (c.kwargs["from_block"], c.kwargs["to_block"])
            for c in fake_oracle.events.ValuationRecorded.return_value.get_logs.call_args_list
        ]
        app_ranges = [
            (c.kwargs["from_block"], c.kwargs["to_block"])
            for c in fake_oracle.events.AppraiserAdded.return_value.get_logs.call_args_list
        ]
        self.assertEqual(rec_ranges, [(0, 1999), (2000, 3999), (4000, 4200)])
        self.assertEqual(app_ranges, [(0, 1999), (2000, 3999), (4000, 4200)])


class ValuationFixesTest(_Cum3Db):
    def test_estimate_calls_predict_once_and_rbac(self):
        self._seed_asset()
        inputs = {
            "property_type": "apartment",
            "province": "Hồ Chí Minh",
            "district": "Quận 1",
            "area_m2": 80,
            "legal_status": "so_do_hong",
        }
        fake_pred = {
            "inputs": inputs,
            "estimate_vnd": 5_000_000_000,
            "low_vnd": 4_500_000_000,
            "high_vnd": 5_500_000_000,
            "low90_vnd": 4_300_000_000,
            "high90_vnd": 5_700_000_000,
            "baseline_vnd": 4_800_000_000,
            "interval": {"low80": 0.8, "high80": 0.8},
            "contributions": [],
            "model_version": "ridge-v1",
            "model_hash": "0x" + "11" * 32,
        }
        fake_model = MagicMock(model_hash="0x" + "11" * 32)
        fake_model.predict.return_value = fake_pred

        self._as(6)  # appraiser
        with patch("app.api.valuation.get_model", return_value=fake_model):
            r = self.client.post("/valuation/estimate", json={"asset_id": 1, "inputs": inputs})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(fake_model.predict.call_count, 1)

        # Investor, property_manager, auditor cannot call estimate/prepare/signature
        for uid in (4, 7, 8):
            self._as(uid)
            self.assertEqual(self.client.post("/valuation/estimate", json={"asset_id": 1, "inputs": inputs}).status_code, 403)
            self.assertEqual(
                self.client.post(
                    "/valuation/appraisals/prepare",
                    json={"asset_id": 1, "ai_valuation_id": 1, "value_usdc": "1000000", "appraiser": "0x" + "66" * 20},
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post("/valuation/appraisals/1/signature", json={"signature": "0x" + "00" * 65}).status_code,
                403,
            )

        # property_manager and auditor cannot relay
        for uid in (7, 8):
            self._as(uid)
            self.assertEqual(self.client.post("/valuation/assets/1/relay").status_code, 403)


class DividendsAndExportFixesTest(_Cum3Db):
    def test_my_dividends_and_csv_include_linked_wallet_and_export_fixes(self):
        asset = self._seed_asset()
        linked_addr = "0x9999999999999999999999999999999999999999"
        self.db.add(
            LinkedWallet(
                user_id=4,
                address=linked_addr,
                address_lower=linked_addr.lower(),
                label="Ledger",
                status="approved",
                message="challenge",
                signature="0x" + "ab" * 65,
                identity="0x" + "cd" * 20,
            )
        )
        dist = DividendDistribution(
            id=1,
            real_estate_id=asset.id,
            token_address=asset.token_address,
            period_label="Q4/2026",
            total_amount="100000000",
            distributed_amount="100000000",
            snapshot_block=10,
            eligible_supply="10000000000000000000",
            recipients_count=1,
            status="open",
            distributed_by=2,
            mode="merkle",
            onchain_id=1,
        )
        self.db.add(dist)
        self.db.commit()
        payout = DividendPayout(
            id=1,
            distribution_id=1,
            investor_id=4,
            investor_address=linked_addr,
            balance="2000000000000000000",
            share_bps=2000,
            amount="20000000",
            status="claimable",
            proof_json='["0x' + "ee" * 32 + '"]',
        )
        self.db.add(payout)
        self.db.add(
            AmlAlert(
                id=1,
                tx_hash="0x" + "55" * 32,
                log_index=0,
                kind="market_buy",
                wallet=linked_addr,
                real_estate_id=1,
                token_address=asset.token_address,
                amount="2000000000000000000",  # 2 tokens (18 dec)
                cost="150000000",  # 150 mUSDC (6 dec)
                risk_score=75.0,
                status="open",
            )
        )
        self.db.commit()

        self._as(4)
        with patch("app.api.dividends._try_sync"):
            r_mine = self.client.get("/dividends/mine")
            r_proof = self.client.get("/dividends/1/proof")
        self.assertEqual(r_mine.status_code, 200, r_mine.text)
        items = r_mine.json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["address"], linked_addr)
        self.assertEqual(r_proof.status_code, 200, r_proof.text)
        self.assertEqual(r_proof.json()["account"], linked_addr)

        r_csv = self.client.get("/export/my-dividends.csv")
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("20", r_csv.text)
        self.assertIn("SGT", r_csv.text)

        # POST /dividends/sync rejects auditor / appraiser / property_manager
        for uid in (6, 7, 8):
            self._as(uid)
            self.assertEqual(self.client.post("/dividends/sync").status_code, 403)

        # GET /export/holders/{id}.csv allows admin & GET /export/aml-alerts.csv formats raw units
        self._as(1)  # admin
        fake_token = MagicMock()
        fake_token.functions.isFrozen.return_value.call.return_value = False
        with (
            patch("app.api.export.asset_token", return_value=fake_token),
            patch("app.api.export.get_web3", return_value=SimpleNamespace(eth=SimpleNamespace(block_number=10))),
            patch("app.api.export.holders_at", return_value={linked_addr: 2 * 10**18}),
            patch("app.api.export.with_escrow_owners", side_effect=lambda b, *_: b),
        ):
            r_hold = self.client.get("/export/holders/1.csv")
        self.assertEqual(r_hold.status_code, 200, r_hold.text)
        self.assertIn(",2,", r_hold.text)

        r_aml = self.client.get("/export/aml-alerts.csv")
        self.assertEqual(r_aml.status_code, 200, r_aml.text)
        self.assertIn(",2,150,", r_aml.text)

    def test_reconcile_passes_deadline_to_final_inspect(self):
        self._as(1)
        fake_report = {"rpc_connected": True, "drift_count": 0, "fixed": 0, "drifts": []}
        with patch("app.api.system.inspect", return_value=fake_report) as m_inspect:
            r = self.client.post("/system/reconcile")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(m_inspect.call_count, 3)
        for i, c in enumerate(m_inspect.call_args_list):
            self.assertIsNotNone(c.kwargs.get("deadline"), f"inspect call #{i + 1} missing deadline")
