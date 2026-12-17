"""Follow-up app bugs: sale appraisal precondition, confirm_sale -> Sold template,
liquidation deadline from chain time, duplicate vote -> 409 (offline unit suite)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import (
    Base,
    GovernanceAsset,
    GovernanceProposal,
    GovernanceVote,
    RealEstate,
    User,
    get_db,
)
from app.services import corporate_actions as ca
from app.services import governance as gov
from app.services import governance_motions as motions
from app.services.auth import create_access_token

CHAIN_TS = 2_000_000_000  # far ahead of wall clock, like a lab advanced with labAdvance


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        self.addCleanup(self.engine.dispose)
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db = self.Session()
        self.addCleanup(self.db.close)
        prev = dict(app.dependency_overrides)
        self.addCleanup(lambda: app.dependency_overrides.clear() or app.dependency_overrides.update(prev))

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)
        self.users = {}
        self.tokens = {}
        for i, (name, role) in enumerate([("issuer", "issuer"), ("investor_a", "investor"), ("investor_b", "investor")], start=1):
            u = User(username=name, display_name=name, role_label=role, address="0x" + f"{i:040x}")
            self.db.add(u)
            self.db.commit()
            self.db.refresh(u)
            self.users[name] = u
            self.tokens[name] = create_access_token(u, self.db)
        asset = RealEstate(
            title="Can ho bug", subtype="apartment", location="Q7", symbol="BUG1",
            issuer_id=self.users["issuer"].id, status="tokenized", token_address="0x" + "aa" * 20,
            valuation="50000000000",
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        self.asset_id = asset.id
        self.ga = GovernanceAsset(
            real_estate_id=asset.id, token_address=asset.token_address,
            governor_address="0x" + "bb" * 20, timelock_address="0x" + "cc" * 20,
            record_address="0x" + "dd" * 20, factory_address="0x" + "ee" * 20,
        )
        self.db.add(self.ga)
        self.db.commit()
        hp = patch.object(motions, "is_token_holder", return_value=True)
        hp.start()
        self.addCleanup(hp.stop)

    def h(self, name):
        return {"Authorization": f"Bearer {self.tokens[name]}"}


class ConfirmSaleTemplateTests(_Base):
    def test_confirm_sale_maps_to_set_status_sold(self):
        self.assertIn("confirm_sale", motions.TEMPLATES)
        actions = motions.actions_for_template("confirm_sale", {}, "Xac nhan da ban")
        self.assertEqual(actions[0]["type"], "set_status")
        self.assertEqual(actions[0]["status"], "Sold")
        # No contract change: recorded on-chain as TEMPLATE_OTHER (0), simple majority.
        self.assertEqual(motions.TEMPLATE_ONCHAIN["confirm_sale"], 0)
        self.assertEqual(motions.TEMPLATE_THRESHOLD["confirm_sale"]["rule"], "simple_majority")

    def _create(self, status_index):
        record = MagicMock()
        record.functions.status.return_value.call.return_value = status_index
        with patch.object(gov, "at", return_value=record), patch.object(gov, "sale_appraisal_status", return_value=None):
            return self.client.post(
                "/governance/motions",
                json={"asset_id": self.asset_id, "template": "confirm_sale", "title": "Xac nhan da ban", "payload": {}},
                headers=self.h("investor_a"),
            )

    def test_confirm_sale_rejected_unless_for_sale(self):
        r = self._create(0)  # Active
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("rao bán", r.json()["detail"]["message"])
        self.assertEqual(r.json()["detail"]["code"], "property_not_for_sale")

    def test_confirm_sale_allowed_when_for_sale(self):
        r = self._create(1)  # ForSale
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["template"], "confirm_sale")
        self.assertEqual(r.json()["property_status"], "ForSale")


class SaleAppraisalPreconditionTests(_Base):
    def test_status_missing_expired_flagged_ok(self):
        with patch.object(gov, "deployed", return_value={"ValuationOracle": "0x" + "99" * 20}):
            from app.services.valuation import oracle as O

            with patch.object(O, "head_timestamp", return_value=CHAIN_TS):
                with patch.object(O, "latest", return_value=None):
                    st = gov.sale_appraisal_status("0x" + "aa" * 20)
                    self.assertEqual((st["ok"], st["reason"]), (False, "missing"))
                with patch.object(O, "latest", return_value={"fresh": False, "flagged": False, "valid_until": 1, "value_usdc": "5"}):
                    self.assertEqual(gov.sale_appraisal_status("0x" + "aa" * 20)["reason"], "expired")
                with patch.object(O, "latest", return_value={"fresh": True, "flagged": True, "valid_until": 1, "value_usdc": "5"}):
                    self.assertEqual(gov.sale_appraisal_status("0x" + "aa" * 20)["reason"], "flagged")
                with patch.object(O, "latest", return_value={"fresh": True, "flagged": False, "valid_until": CHAIN_TS + 9, "value_usdc": "5"}):
                    st = gov.sale_appraisal_status("0x" + "aa" * 20)
                    self.assertEqual((st["ok"], st["reason"]), (True, "ok"))

    def test_sell_motion_exposes_precondition(self):
        missing = {"required": True, "ok": False, "reason": "missing"}
        with patch.object(gov, "sale_appraisal_status", return_value=missing):
            r = self.client.post(
                "/governance/motions",
                json={"asset_id": self.asset_id, "template": "sell_asset", "title": "Ban tai san", "payload": {}},
                headers=self.h("investor_a"),
            )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["sale_appraisal"], missing)

    def test_execute_refused_with_clear_message_when_no_fresh_appraisal(self):
        row = GovernanceProposal(
            real_estate_id=self.asset_id, governor_address=self.ga.governor_address, proposal_id="123",
            proposer=self.users["investor_a"].address, description="# Ban", targets_json="[]", values_json="[]",
            calldatas_json="[]", vote_start=0, vote_end=0, state="Queued",
            actions_json=json.dumps([
                {"type": "require_fresh_appraisal", "oracle": "0x" + "99" * 20},
                {"type": "set_status", "status": "ForSale", "note": ""},
            ]),
        )
        self.db.add(row)
        self.db.commit()
        governor = MagicMock()
        governor.functions.state.return_value.call.return_value = 5  # Queued
        governor.functions.proposalEta.return_value.call.return_value = 1
        w3 = MagicMock()
        w3.eth.get_block.return_value = {"timestamp": CHAIN_TS}
        with patch.object(gov, "governor_of", return_value=governor), patch(
            "app.api.governance.get_web3", return_value=w3
        ), patch.object(
            gov, "sale_appraisal_status", return_value={"required": True, "ok": False, "reason": "missing"}
        ), patch("app.api.governance.send_address_tx", side_effect=AssertionError("must not send tx")):
            r = self.client.post(f"/governance/proposals/{row.id}/execute", headers=self.h("issuer"))
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("thẩm định", r.json()["detail"])
        self.assertIn("Định giá", r.json()["detail"])


class LiquidationChainTimeTests(_Base):
    def test_duration_days_uses_latest_block_timestamp(self):
        seen = {}

        def fake_parse(value, field):
            seen[field] = value
            raise ca.CorporateActionError("stop", 418, "stop")

        with patch.object(ca, "chain_timestamp", return_value=CHAIN_TS), patch.object(ca, "_parse_ts", side_effect=fake_parse):
            r = self.client.post(
                f"/corporate-actions/assets/{self.asset_id}/liquidations",
                json={
                    "property_record": "0x" + "dd" * 20, "spv_wallet": "0x" + "ee" * 20,
                    "duration_days": 30, "proceeds_raw": "1000000", "sale_price_raw": "50000000000",
                },
                headers=self.h("issuer"),
            )
        self.assertEqual(r.status_code, 418, r.text)
        self.assertEqual(seen["deadline"], CHAIN_TS + 30 * 86400)
        self.assertGreater(seen["deadline"], int(datetime.now(timezone.utc).timestamp()) + 30 * 86400)

    def test_missing_deadline_and_duration_rejected(self):
        r = self.client.post(
            f"/corporate-actions/assets/{self.asset_id}/liquidations",
            json={
                "property_record": "0x" + "dd" * 20, "spv_wallet": "0x" + "ee" * 20,
                "proceeds_raw": "1000000", "sale_price_raw": "50000000000",
            },
            headers=self.h("issuer"),
        )
        self.assertEqual(r.status_code, 400, r.text)

    def test_chain_time_endpoint(self):
        w3 = MagicMock()
        w3.eth.get_block.return_value = {"timestamp": CHAIN_TS, "number": 42}
        with patch("app.services.chain.get_web3", return_value=w3):
            r = self.client.get("/corporate-actions/chain-time", headers=self.h("issuer"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"block_number": 42, "timestamp": CHAIN_TS})


class DuplicateVoteTests(_Base):
    def _proposal(self):
        row = GovernanceProposal(
            real_estate_id=self.asset_id, governor_address=self.ga.governor_address, proposal_id="777",
            proposer=self.users["investor_a"].address, description="# Vote", targets_json="[]", values_json="[]",
            calldatas_json="[]", actions_json="[]", vote_start=0, vote_end=0, state="Active",
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def test_duplicate_vote_returns_409(self):
        row = self._proposal()
        governor = MagicMock()
        governor.functions.state.return_value.call.return_value = 1  # Active
        governor.functions.hasVoted.return_value.call.return_value = True
        with patch.object(gov, "governor_of", return_value=governor), patch(
            "app.api.governance.send_address_tx", side_effect=AssertionError("must not send tx")
        ):
            r = self.client.post(f"/governance/proposals/{row.id}/vote", json={"support": "for"}, headers=self.h("investor_a"))
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("đã bỏ phiếu", r.json()["detail"])
        with patch.object(gov, "governor_of", return_value=governor), patch(
            "app.api.governance.send_address_tx", side_effect=AssertionError("must not send tx")
        ):
            r_en = self.client.post(
                f"/governance/proposals/{row.id}/vote",
                json={"support": "for"},
                headers={**self.h("investor_a"), "Accept-Language": "en"},
            )
        self.assertEqual(r_en.status_code, 409, r_en.text)
        self.assertIn("already voted", r_en.json()["detail"])

    def test_cached_vote_race_does_not_500(self):
        """Vote succeeds on-chain but the VoteCast row was already cached: no UNIQUE 500."""
        row = self._proposal()
        voter = gov.cs(self.users["investor_a"].address)
        self.db.add(GovernanceVote(proposal_row_id=row.id, voter=voter, support=1, weight="1"))
        self.db.commit()
        governor = MagicMock()
        governor.functions.state.return_value.call.return_value = 1
        governor.functions.hasVoted.return_value.call.return_value = False

        def racing_apply(db, ga, tx):
            db.add(GovernanceVote(proposal_row_id=row.id, voter=voter, support=1, weight="1"))
            db.commit()

        with patch.object(gov, "governor_of", return_value=governor), patch(
            "app.api.governance.send_address_tx", return_value="0xvote"
        ), patch("app.api.governance._apply_governor_receipt", side_effect=racing_apply), patch(
            "app.api.governance._receipt", return_value={"gasUsed": 1}
        ), patch("app.api.governance._proposal_out", return_value={"id": row.id}):
            r = self.client.post(f"/governance/proposals/{row.id}/vote", json={"support": "for"}, headers=self.h("investor_a"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.db.query(GovernanceVote).filter(GovernanceVote.proposal_row_id == row.id).count(), 1)


if __name__ == "__main__":
    unittest.main()
