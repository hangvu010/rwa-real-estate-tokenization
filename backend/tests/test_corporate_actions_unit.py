"""P3-02: Corporate actions — buyback / liquidation backend (TDD unit suite)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import (
    AssetDossier,
    AssetTradingHalt,
    Base,
    ChainSyncCursor,
    CorporateAction,
    CorporateActionPosition,
    GovernanceAsset,
    GovernanceProposal,
    RealEstate,
    StateTransition,
    User,
    get_db,
)
from app.services import corporate_actions as ca
from app.services import workflow as wf
from app.services.auth import create_access_token

E18 = 10**18
NOW = datetime(2026, 6, 1, 12, 0, 0)


class CorporateActionsUnitTest(unittest.TestCase):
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
            title="Can ho P3-02",
            subtype="apartment",
            location="Q1, TP.HCM",
            symbol="P302",
            issuer_id=self.users["issuer"].id,
            status="tokenized",
            token_address="0x" + "aa" * 20,
            valuation="100000000000",  # 100k mUSDC raw
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        self.asset = asset
        self.asset_id = asset.id

        dossier = AssetDossier(
            issuer_id=self.users["issuer"].id,
            state="operating",
            title="Can ho P3-02",
            subtype="apartment",
            address="Q1",
            certificate_no="GCN-1",
            certificate_sha256="a" * 64,
            max_supply_tokens=1000,
            valuation_raw="100000000000",
            real_estate_id=asset.id,
            token_address=asset.token_address,
        )
        self.db.add(dossier)
        self.db.commit()
        self.db.refresh(dossier)
        self.dossier = dossier

    def headers(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[username]}"}

    # ------------------------------------------------------------------ schema

    def test_tables_exist(self):
        tables = set(sa_inspect(self.engine).get_table_names())
        self.assertIn("corporate_actions", tables)
        self.assertIn("corporate_action_positions", tables)

    # ------------------------------------------------------------------ discount / second vote (F8)

    def test_discount_exceeds_band(self):
        # valuation 100, band 20% → floor 80; sale 70 exceeds
        self.assertTrue(ca.discount_exceeds_band(70, 100, 0.20))
        self.assertFalse(ca.discount_exceeds_band(85, 100, 0.20))
        # sale_price <= 0 must NOT skip the gate when valuation is known
        self.assertTrue(ca.discount_exceeds_band(0, 100, 0.20))

    def test_second_vote_required_when_sale_below_valuation(self):
        with self.assertRaises(ca.CorporateActionError) as cm:
            ca.assert_second_vote_if_needed(
                self.db,
                asset_id=self.asset_id,
                sale_price_raw="50000000000",  # 50% of valuation
                proposal_row_id=None,
            )
        self.assertEqual(cm.exception.code, "second_vote_required")

    def test_single_executed_proposal_is_not_enough_for_second_vote(self):
        prop = GovernanceProposal(
            real_estate_id=self.asset_id,
            governor_address="0x" + "bb" * 20,
            proposal_id="1",
            proposer="0x" + "cc" * 20,
            description="Ban tai san lan 1",
            targets_json="[]",
            values_json="[]",
            calldatas_json="[]",
            vote_start=1,
            vote_end=2,
            state="Executed",
            template="sell_asset",
        )
        self.db.add(prop)
        self.db.commit()
        self.db.refresh(prop)
        with self.assertRaises(ca.CorporateActionError) as cm:
            ca.assert_second_vote_if_needed(
                self.db,
                asset_id=self.asset_id,
                sale_price_raw="50000000000",
                proposal_row_id=prop.id,
            )
        self.assertEqual(cm.exception.code, "second_vote_required")

    def test_second_vote_accepts_executed_proposal_with_prior(self):
        first = GovernanceProposal(
            real_estate_id=self.asset_id,
            governor_address="0x" + "bb" * 20,
            proposal_id="1",
            proposer="0x" + "cc" * 20,
            description="Ban lan 1",
            targets_json="[]",
            values_json="[]",
            calldatas_json="[]",
            vote_start=1,
            vote_end=2,
            state="Executed",
            template="sell_asset",
        )
        second = GovernanceProposal(
            real_estate_id=self.asset_id,
            governor_address="0x" + "bb" * 20,
            proposal_id="2",
            proposer="0x" + "cc" * 20,
            description="Ban lan 2 (gia thap)",
            targets_json="[]",
            values_json="[]",
            calldatas_json="[]",
            vote_start=3,
            vote_end=4,
            state="Executed",
            template="sell_asset",
        )
        self.db.add_all([first, second])
        self.db.commit()
        self.db.refresh(second)
        out = ca.assert_second_vote_if_needed(
            self.db,
            asset_id=self.asset_id,
            sale_price_raw="50000000000",
            proposal_row_id=second.id,
        )
        self.assertTrue(out["needs_second_vote"])
        self.assertEqual(out["proposal_row_id"], second.id)

    def test_no_second_vote_when_price_within_band(self):
        out = ca.assert_second_vote_if_needed(
            self.db,
            asset_id=self.asset_id,
            sale_price_raw="90000000000",
            proposal_row_id=None,
        )
        self.assertFalse(out["needs_second_vote"])

    # ------------------------------------------------------------------ workflow SYSTEM ForSale

    def test_system_operating_to_liquidating_on_for_sale(self):
        with patch.object(ca, "halt_secondary_trading") as halt:
            ok = ca.on_property_for_sale(self.db, self.asset_id, tx_hash="0x" + "11" * 32, note="ForSale")
        self.assertTrue(ok)
        self.db.refresh(self.dossier)
        self.assertEqual(self.dossier.state, "liquidating")
        halt.assert_called_once()
        audits = (
            self.db.query(StateTransition)
            .filter(
                StateTransition.entity_type == "asset",
                StateTransition.entity_id == self.dossier.id,
                StateTransition.to_state == "liquidating",
            )
            .all()
        )
        self.assertEqual(len(audits), 1)
        self.assertEqual(audits[0].actor_role, "system")

    def test_admin_liquidating_edge_still_works(self):
        # Keep existing admin edge (reason required)
        wf.transition(
            self.db,
            self.dossier,
            "liquidating",
            self.users["admin"],
            reason="Admin chuyen thanh ly",
        )
        self.db.refresh(self.dossier)
        self.assertEqual(self.dossier.state, "liquidating")
        wf.transition(
            self.db,
            self.dossier,
            "closed",
            self.users["admin"],
            reason="Da tat toan SPV",
        )
        self.db.refresh(self.dossier)
        self.assertEqual(self.dossier.state, "closed")

    def test_close_asset_requires_admin_reason_and_swept(self):
        self.dossier.state = "liquidating"
        self.db.commit()
        with self.assertRaises(ca.CorporateActionError):
            ca.close_asset_after_settlement(
                self.db, self.users["issuer"], self.asset_id, reason="x"
            )
        with self.assertRaises(ca.CorporateActionError) as cm:
            ca.close_asset_after_settlement(
                self.db, self.users["admin"], self.asset_id, reason="Chua sweep"
            )
        self.assertEqual(cm.exception.code, "not_settled")

        self.db.add(
            CorporateAction(
                asset_id=self.asset_id,
                kind="liquidation",
                status="swept",
                created_by=self.users["issuer"].id,
                sale_price_raw="90000000000",
            )
        )
        self.db.commit()
        out = ca.close_asset_after_settlement(
            self.db, self.users["admin"], self.asset_id, reason="Tat toan vault + giai the SPV"
        )
        self.assertEqual(out["state"], "closed")

    def test_idor_attach_sale_contract_blocked_for_other_issuer(self):
        other = User(
            username="issuer2",
            display_name="issuer2",
            role_label="issuer",
            address="0x" + "99" * 20,
        )
        self.db.add(other)
        self.db.commit()
        self.db.refresh(other)
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="liquidation",
            status="open",
            created_by=self.users["issuer"].id,
            sale_price_raw="90000000000",
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        with self.assertRaises(ca.CorporateActionError) as cm:
            ca.attach_sale_contract(self.db, other, row.id, file_sha256="ab" * 32)
        self.assertEqual(cm.exception.code, "not_issuer")

    # ------------------------------------------------------------------ API CRUD without chain (DB rows)

    def test_list_empty_and_create_row_via_db(self):
        h = self.headers("issuer")
        r = self.client.get(f"/corporate-actions/assets/{self.asset_id}", headers=h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), [])

        row = CorporateAction(
            asset_id=self.asset_id,
            kind="buyback",
            onchain_id=1,
            price_per_token_raw="50000000",
            max_amount_raw=str(100 * E18),
            funded_raw="0",
            start=NOW,
            end=NOW + timedelta(days=7),
            status="funding",
            created_by=self.users["issuer"].id,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

        listed = self.client.get(f"/corporate-actions/assets/{self.asset_id}", headers=h)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)
        self.assertEqual(listed.json()[0]["kind"], "buyback")

        detail = self.client.get(f"/corporate-actions/{row.id}", headers=h)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["onchain_id"], 1)

    def test_sale_contract_hash(self):
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="liquidation",
            status="open",
            created_by=self.users["issuer"].id,
            sale_price_raw="90000000000",
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

        h = self.headers("issuer")
        r = self.client.post(
            f"/corporate-actions/{row.id}/sale-contract",
            json={"file_sha256": "ab" * 32, "file_uri": "ipfs://sale"},
            headers=h,
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["contract_hash"], "ab" * 32)
        self.assertEqual(r.json()["contract_uri"], "ipfs://sale")

    def test_investor_forbidden_create_buyback_endpoint_role(self):
        # Without mocking chain, create hits vault — but role check is FastAPI-level 403 first.
        r = self.client.post(
            f"/corporate-actions/assets/{self.asset_id}/buybacks",
            json={
                "price_per_token_raw": "50000000",
                "max_amount_raw": str(10 * E18),
                "start": int(NOW.timestamp()) + 3600,
                "end": int(NOW.timestamp()) + 86400,
            },
            headers=self.headers("investor"),
        )
        self.assertEqual(r.status_code, 403)

    def test_mine_returns_holder_positions(self):
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="buyback",
            onchain_id=7,
            status="open",
            created_by=self.users["issuer"].id,
            price_per_token_raw="50000000",
            max_amount_raw=str(50 * E18),
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        pos = CorporateActionPosition(
            corporate_action_id=row.id,
            holder=self.users["investor"].address,
            tendered_raw=str(5 * E18),
            accepted_raw="0",
            paid_raw="0",
            claimed=False,
        )
        self.db.add(pos)
        self.db.commit()

        r = self.client.get("/corporate-actions/mine", headers=self.headers("investor"))
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["my_position"]["tendered_raw"], str(5 * E18))

    def test_liquidation_create_blocked_without_second_vote(self):
        """Low sale price without proposal → 409 before chain call."""
        with patch.object(ca, "vault_contract", side_effect=AssertionError("should not hit chain")):
            r = self.client.post(
                f"/corporate-actions/assets/{self.asset_id}/liquidations",
                json={
                    "property_record": "0x" + "dd" * 20,
                    "spv_wallet": "0x" + "ee" * 20,
                    "deadline": int((NOW + timedelta(days=30)).timestamp()),
                    "proceeds_raw": "1000000",
                    "sale_price_raw": "40000000000",
                },
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 409, r.text)
        detail = r.json()["detail"]
        self.assertEqual(detail["code"], "second_vote_required")

    def test_liquidation_rejects_zero_sale_price(self):
        with patch.object(ca, "vault_contract", side_effect=AssertionError("should not hit chain")):
            r = self.client.post(
                f"/corporate-actions/assets/{self.asset_id}/liquidations",
                json={
                    "property_record": "0x" + "dd" * 20,
                    "spv_wallet": "0x" + "ee" * 20,
                    "deadline": int((NOW + timedelta(days=30)).timestamp()),
                    "proceeds_raw": "1000000",
                    "sale_price_raw": "0",
                },
                headers=self.headers("issuer"),
            )
        self.assertIn(r.status_code, (400, 409, 422), r.text)

    def test_sync_endpoint_reachable(self):
        with patch.object(ca, "sync_vault_events", return_value={"buybacks": 0, "for_sale": 0}):
            r = self.client.post("/corporate-actions/sync", headers=self.headers("admin"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("buybacks", r.json())

    # ------------------------------------------------------------------ Redeemed dedup / sync

    def test_apply_redeemed_once_idempotent_same_marker(self):
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="liquidation",
            status="open",
            max_amount_raw=str(100 * E18),
            funded_raw="1000000",
            created_by=self.users["issuer"].id,
            sale_price_raw="90000000000",
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        holder = self.users["investor"].address
        tx = "0x" + "cd" * 32
        kwargs = dict(
            holder=holder,
            amount=5 * E18,
            paid=250_000_000,
            tx_hash=tx,
            log_index=9,
        )
        self.assertTrue(ca._apply_redeemed_once(self.db, row, **kwargs))
        self.db.commit()
        pos = (
            self.db.query(CorporateActionPosition)
            .filter(
                CorporateActionPosition.corporate_action_id == row.id,
                CorporateActionPosition.holder == holder,
            )
            .one()
        )
        self.assertEqual(pos.accepted_raw, str(5 * E18))
        self.assertEqual(pos.paid_raw, "250000000")
        self.assertFalse(ca._apply_redeemed_once(self.db, row, **kwargs))
        self.db.commit()
        self.db.refresh(pos)
        self.assertEqual(pos.accepted_raw, str(5 * E18))
        self.assertEqual(pos.paid_raw, "250000000")
        marker = ca._event_marker("Redeemed", tx, 9)
        self.assertTrue(ca._event_already_applied(self.db, row.id, marker))

    def test_finalize_redeem_then_sync_event_no_double_count(self):
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="liquidation",
            status="open",
            max_amount_raw=str(100 * E18),
            funded_raw="1000000",
            created_by=self.users["issuer"].id,
            sale_price_raw="90000000000",
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        holder = self.users["investor"].address
        tx = "0x" + "ef" * 32
        log_index = 3
        amount = 2 * E18
        paid = 100_000_000

        class _Ev(dict):
            pass

        redeemed_ev = {
            "logIndex": log_index,
            "args": {"amount": amount, "paid": paid, "holder": holder, "assetToken": self.asset.token_address},
        }

        class _Vault:
            class events:
                @staticmethod
                def Redeemed():
                    class _Proc:
                        @staticmethod
                        def process_receipt(_receipt):
                            return [redeemed_ev]

                    return _Proc()

        with (
            patch.object(ca, "vault_contract", return_value=_Vault()),
            patch.object(ca, "get_web3") as gw,
        ):
            gw.return_value.eth.get_transaction_receipt.return_value = {"status": 1}
            out = ca._finalize_redeem(
                self.db,
                self.users["investor"],
                tx,
                {"corporate_action_id": row.id, "holder": holder, "amount_raw": str(amount)},
            )
        self.assertEqual(out["tx_hash"], tx)
        pos = (
            self.db.query(CorporateActionPosition)
            .filter(CorporateActionPosition.corporate_action_id == row.id)
            .one()
        )
        self.assertEqual(pos.accepted_raw, str(amount))
        self.assertEqual(pos.paid_raw, str(paid))

        counts = {"redeems": 0}
        ca._apply_vault_sync_event(
            self.db,
            counts,
            ev_name="Redeemed",
            args={
                "assetToken": self.asset.token_address,
                "holder": holder,
                "amount": amount,
                "paid": paid,
            },
            tx_hash=tx,
            log_index=log_index,
        )
        self.db.commit()
        self.db.refresh(pos)
        self.assertEqual(counts["redeems"], 0)
        self.assertEqual(pos.accepted_raw, str(amount))
        self.assertEqual(pos.paid_raw, str(paid))

    def test_sync_vault_events_cursor_and_redeem_idempotent(self):
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="liquidation",
            status="open",
            max_amount_raw=str(50 * E18),
            funded_raw="500000",
            created_by=self.users["issuer"].id,
            sale_price_raw="90000000000",
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

        vault_addr = "0x" + "11" * 20
        tx = "0x" + "22" * 32
        holder = self.users["investor"].address
        amount = 4 * E18
        paid = 80_000_000

        redeemed_log = {
            "blockNumber": 10,
            "transactionIndex": 0,
            "logIndex": 4,
            "transactionHash": bytes.fromhex(tx[2:]),
            "args": {
                "assetToken": self.asset.token_address,
                "holder": holder,
                "amount": amount,
                "paid": paid,
            },
        }

        class _EvObj:
            def get_logs(self, from_block=None, to_block=None):
                if self._name == "Redeemed":
                    return [redeemed_log]
                return []

            def __init__(self, name):
                self._name = name

        class _Events:
            def __getattr__(self, name):
                return lambda: _EvObj(name)

        class _Vault:
            address = vault_addr
            events = _Events()

        class _W3:
            class eth:
                block_number = 10

        with (
            patch.object(ca, "vault_available", return_value=True),
            patch.object(ca, "vault_contract", return_value=_Vault()),
            patch.object(ca, "get_web3", return_value=_W3()),
            patch.object(ca, "contract", side_effect=AssertionError("no property sync")),
        ):
            # First sync applies Redeemed + advances cursor
            c1 = ca.sync_vault_events(self.db)
            self.assertEqual(c1["redeems"], 1)
            cur = (
                self.db.query(ChainSyncCursor)
                .filter(ChainSyncCursor.cursor_key == ca.CURSOR_KEY)
                .one()
            )
            self.assertEqual(cur.last_block, 10)
            pos = (
                self.db.query(CorporateActionPosition)
                .filter(CorporateActionPosition.corporate_action_id == row.id)
                .one()
            )
            self.assertEqual(pos.accepted_raw, str(amount))

            # Reset cursor to re-scan same logs — marker must block double-count
            cur.last_block = -1
            self.db.commit()
            c2 = ca.sync_vault_events(self.db)
            self.assertEqual(c2["redeems"], 0)
            self.db.refresh(pos)
            self.assertEqual(pos.accepted_raw, str(amount))
            self.assertEqual(pos.paid_raw, str(paid))

    def test_for_sale_retries_halt_when_already_liquidating(self):
        self.dossier.state = "liquidating"
        self.db.commit()
        with patch.object(ca, "halt_secondary_trading") as halt:
            ok = ca.on_property_for_sale(self.db, self.asset_id, tx_hash="0x" + "33" * 32, note="retry")
        self.assertTrue(ok)
        halt.assert_called_once()

    def test_for_sale_skips_when_liquidating_and_halted(self):
        self.dossier.state = "liquidating"
        self.db.add(
            AssetTradingHalt(
                asset_id=self.asset_id,
                halted=True,
                reason="already",
                actor="system",
            )
        )
        self.db.commit()
        with patch.object(ca, "halt_secondary_trading") as halt:
            ok = ca.on_property_for_sale(self.db, self.asset_id, tx_hash="0x" + "44" * 32)
        self.assertFalse(ok)
        halt.assert_not_called()

    def test_close_asset_when_fully_redeemed_without_sweep(self):
        self.dossier.state = "liquidating"
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="liquidation",
            status="open",
            max_amount_raw=str(10 * E18),
            funded_raw="1000",
            created_by=self.users["issuer"].id,
            sale_price_raw="90000000000",
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        self.db.add(
            CorporateActionPosition(
                corporate_action_id=row.id,
                holder=self.users["investor"].address,
                tendered_raw=str(10 * E18),
                accepted_raw=str(10 * E18),
                paid_raw="1000",
                claimed=True,
            )
        )
        self.db.commit()
        out = ca.close_asset_after_settlement(
            self.db, self.users["admin"], self.asset_id, reason="Redeem 100%, khong can sweep"
        )
        self.assertEqual(out["state"], "closed")

    def test_mine_includes_asset_title(self):
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="buyback",
            onchain_id=3,
            status="open",
            created_by=self.users["issuer"].id,
            price_per_token_raw="50000000",
            max_amount_raw=str(10 * E18),
        )
        self.db.add(row)
        self.db.commit()
        r = self.client.get("/corporate-actions/mine", headers=self.headers("investor"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()[0]["asset_title"], "Can ho P3-02")

    def test_buyback_fully_funded_helper(self):
        row = CorporateAction(
            asset_id=self.asset_id,
            kind="buyback",
            price_per_token_raw="50000000",  # 50 mUSDC
            max_amount_raw=str(2 * E18),
            funded_raw="100000000",  # 100 mUSDC = 2 * 50
            status="funding",
            created_by=self.users["issuer"].id,
        )
        self.assertTrue(ca._buyback_fully_funded(row))
        row.funded_raw = "99999999"
        self.assertFalse(ca._buyback_fully_funded(row))

    def test_ensure_vault_burner_and_property_record_helpers(self):
        burner_role = b"\x01" * 32
        tok = MagicMock()
        tok.functions.BURNER_ROLE.return_value.call.return_value = burner_role
        tok.functions.hasRole.return_value.call.side_effect = [False, True]
        vault = MagicMock()
        vault.address = "0x" + "aa" * 20
        vault.functions.propertyRecordOf.return_value.call.side_effect = [
            "0x0000000000000000000000000000000000000000",
            "0x" + "bb" * 20,
        ]
        record_addr = "0x" + "bb" * 20

        with (
            patch.object(ca, "asset_token", return_value=tok),
            patch.object(ca, "send_role_tx", return_value="0x" + "11" * 32) as send_mock,
        ):
            ca._ensure_vault_burner(self.db, self.users["issuer"], self.asset, vault)
            ca._ensure_vault_burner(self.db, self.users["issuer"], self.asset, vault)
            ca._ensure_vault_property_record(
                self.db, self.users["issuer"], self.asset.token_address, record_addr, vault
            )
            ca._ensure_vault_property_record(
                self.db, self.users["issuer"], self.asset.token_address, record_addr, vault
            )

        self.assertEqual(send_mock.call_count, 2)
        self.assertEqual(send_mock.call_args_list[0].args[2], "grantBurnerRole")
        self.assertEqual(send_mock.call_args_list[1].args[2], "registerPropertyRecord")
        tok.functions.grantRole.assert_called_once_with(burner_role, vault.address)
        vault.functions.registerPropertyRecord.assert_called_once()

        from app.services.chain import load_abi

        fn_names = {item["name"] for item in load_abi("AssetToken") if item.get("type") == "function"}
        self.assertIn("BURNER_ROLE", fn_names)
        self.assertIn("burnFromVault", fn_names)

    def test_liquidation_requires_governance_asset(self):
        with (
            patch.object(ca, "vault_contract", side_effect=AssertionError("should not hit vault")),
            patch.object(ca, "_ensure_vault_property_record", side_effect=AssertionError("should not register")),
        ):
            r = self.client.post(
                f"/corporate-actions/assets/{self.asset_id}/liquidations",
                json={
                    "property_record": "0x" + "dd" * 20,
                    "spv_wallet": "0x" + "ee" * 20,
                    "deadline": int((NOW + timedelta(days=30)).timestamp()),
                    "proceeds_raw": "100000000000",
                    "sale_price_raw": "100000000000",
                },
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()["detail"]["code"], "governance_required")

    def test_liquidation_rejects_untrusted_property_record(self):
        canonical = "0x" + "77" * 20
        ga = GovernanceAsset(
            real_estate_id=self.asset_id,
            token_address=self.asset.token_address,
            governor_address="0x" + "55" * 20,
            timelock_address="0x" + "66" * 20,
            record_address=canonical,
            factory_address="0x" + "88" * 20,
        )
        self.db.add(ga)
        self.db.commit()

        with (
            patch.object(ca, "vault_contract", side_effect=AssertionError("should not hit vault")),
            patch.object(ca, "_ensure_vault_property_record", side_effect=AssertionError("should not register")),
        ):
            r = self.client.post(
                f"/corporate-actions/assets/{self.asset_id}/liquidations",
                json={
                    "property_record": "0x" + "dd" * 20,
                    "spv_wallet": "0x" + "ee" * 20,
                    "deadline": int((NOW + timedelta(days=30)).timestamp()),
                    "proceeds_raw": "100000000000",
                    "sale_price_raw": "100000000000",
                },
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 400, r.text)
        self.assertEqual(r.json()["detail"]["code"], "invalid_property_record")

    def test_liquidation_uses_canonical_governance_record(self):
        from web3 import Web3

        canonical = Web3.to_checksum_address("0x" + "77" * 20)
        ga = GovernanceAsset(
            real_estate_id=self.asset_id,
            token_address=self.asset.token_address,
            governor_address="0x" + "55" * 20,
            timelock_address="0x" + "66" * 20,
            record_address=canonical.lower(),
            factory_address="0x" + "88" * 20,
        )
        self.db.add(ga)
        self.db.commit()

        vault = MagicMock()
        vault.address = "0x" + "99" * 20
        usdc = MagicMock()
        with (
            patch.object(ca, "vault_contract", return_value=vault),
            patch.object(ca, "contract", return_value=usdc),
            patch.object(ca, "_ensure_vault_burner"),
            patch.object(ca, "_ensure_vault_property_record") as reg_mock,
            patch.object(ca, "ensure_allowance"),
            patch.object(ca, "send_address_tx", return_value="0x" + "12" * 32),
        ):
            r = self.client.post(
                f"/corporate-actions/assets/{self.asset_id}/liquidations",
                json={
                    "property_record": canonical.lower(),
                    "spv_wallet": "0x" + "ee" * 20,
                    "deadline": int((NOW + timedelta(days=30)).timestamp()),
                    "proceeds_raw": "100000000000",
                    "sale_price_raw": "100000000000",
                },
                headers=self.headers("issuer"),
            )
        self.assertEqual(r.status_code, 200, r.text)
        reg_mock.assert_called_once()
        self.assertEqual(reg_mock.call_args.args[3], canonical)
        self.assertEqual(vault.functions.openLiquidation.call_args.args[1], canonical)


class TestCorporateActionsMigration(unittest.TestCase):
    def test_0023_upgrade_and_downgrade_on_scratch_db(self):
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
                self.assertIn("corporate_actions", tables_up)
                self.assertIn("corporate_action_positions", tables_up)
                cols = {c["name"] for c in insp.get_columns("corporate_actions")}
                for col in (
                    "id",
                    "asset_id",
                    "kind",
                    "onchain_id",
                    "proposal_row_id",
                    "price_per_token_raw",
                    "max_amount_raw",
                    "funded_raw",
                    "start",
                    "end",
                    "status",
                    "contract_hash",
                    "created_by",
                    "created_at",
                ):
                    self.assertIn(col, cols)
                pos_cols = {c["name"] for c in insp.get_columns("corporate_action_positions")}
                for col in ("corporate_action_id", "holder", "tendered_raw", "accepted_raw", "paid_raw", "claimed"):
                    self.assertIn(col, pos_cols)
            finally:
                eng_up.dispose()

            run("downgrade", "0022")
            eng_down = sa.create_engine(url)
            try:
                tables_down = set(sa_inspect(eng_down).get_table_names())
                self.assertNotIn("corporate_actions", tables_down)
                self.assertNotIn("corporate_action_positions", tables_down)
            finally:
                eng_down.dispose()


if __name__ == "__main__":
    unittest.main()
