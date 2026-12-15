"""Offering assets (OfferingAssetFactory) must support governance + valuation like legacy assets.

Unit tests: no chain. The second AssetGovernanceFactory (OfferingAssetGovernanceFactory) is
bound to OfferingAssetFactory; the backend must pick it when listing / enabling votes, sync both
factories, and resolve valuation list / appraisal report / relay / sync-token for offering tokens.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from web3 import Web3

from app.main import app
from app.services import governance as gov
from app.services.auth import get_current_user
from app.services.valuation import oracle as O
from app.models.db import get_db


FACTORY = "0x" + "11" * 20
OFFERING_FACTORY = "0x" + "22" * 20
GOV_FACTORY = "0x" + "33" * 20
OFFERING_GOV_FACTORY = "0x" + "44" * 20
LEGACY_TOKEN = Web3.to_checksum_address("0x" + "aa" * 20)
OFFERING_TOKEN = Web3.to_checksum_address("0x" + "bb" * 20)
UNKNOWN_TOKEN = Web3.to_checksum_address("0x" + "cc" * 20)
ORACLE_ADDR = Web3.to_checksum_address("0x" + "dd" * 20)
GOVERNOR_ADDR = Web3.to_checksum_address("0x" + "ee" * 20)
RECORD_ADDR = Web3.to_checksum_address("0x" + "ff" * 20)
TIMELOCK_ADDR = Web3.to_checksum_address("0x" + "ab" * 20)


def _deps(**extra):
    return {
        "AssetFactory": FACTORY,
        "OfferingAssetFactory": OFFERING_FACTORY,
        "AssetGovernanceFactory": GOV_FACTORY,
        "OfferingAssetGovernanceFactory": OFFERING_GOV_FACTORY,
        "AdminMultisig": "0x" + "55" * 20,
        "AdminTimelock": "0x" + "66" * 20,
        "ValuationOracle": ORACLE_ADDR,
        **extra,
    }


def _contract_side_effect(deps):
    def _contract(name, addr=None):
        if name == "AssetFactory":
            target = addr or deps["AssetFactory"]
            owned = {LEGACY_TOKEN} if target.lower() == FACTORY.lower() else {OFFERING_TOKEN}
            return FakeFactory(target, owned)
        if name == "AssetGovernanceFactory":
            return FakeGovFactory(addr or deps["AssetGovernanceFactory"])
        raise AssertionError(name)

    return _contract


class FakeFactory:
    """Minimal AssetFactory stand-in: isAsset(token) from a set of owned addresses."""

    def __init__(self, address: str, owned: set[str]):
        self.address = Web3.to_checksum_address(address)
        owned_cs = {Web3.to_checksum_address(a) for a in owned}

        class _Fn:
            def __init__(self, owned):
                self._owned = owned

            def isAsset(self, token):
                return SimpleNamespace(call=lambda: Web3.to_checksum_address(token) in self._owned)

        self.functions = _Fn(owned_cs)


class FakeGovFactory:
    def __init__(self, address: str):
        self.address = Web3.to_checksum_address(address)
        self.created = []

        class _Fn:
            def __init__(self, outer):
                self._outer = outer

            def createGovernance(self, token):
                self._outer.created.append(Web3.to_checksum_address(token))
                return SimpleNamespace(_token=token)

        self.functions = _Fn(self)
        self.events = SimpleNamespace(GovernanceCreated=lambda: SimpleNamespace(process_receipt=lambda *_a, **_k: []))


class ResolveFactory(unittest.TestCase):
    def test_legacy_token_maps_to_main_governance_factory(self):
        deps = _deps()
        with mock.patch.object(gov, "deployed", return_value=deps), mock.patch(
            "app.services.governance.contract", side_effect=_contract_side_effect(deps)
        ):
            key, factory = gov.gov_factory_for_token(LEGACY_TOKEN)
            self.assertEqual(key, "AssetGovernanceFactory")
            self.assertEqual(factory.address.lower(), GOV_FACTORY.lower())

    def test_offering_token_maps_to_offering_governance_factory(self):
        deps = _deps()
        with mock.patch.object(gov, "deployed", return_value=deps), mock.patch(
            "app.services.governance.contract", side_effect=_contract_side_effect(deps)
        ):
            key, factory = gov.gov_factory_for_token(OFFERING_TOKEN)
            self.assertEqual(key, "OfferingAssetGovernanceFactory")
            self.assertEqual(factory.address.lower(), OFFERING_GOV_FACTORY.lower())

    def test_unknown_token_is_not_votable(self):
        deps = _deps()
        with mock.patch.object(gov, "deployed", return_value=deps), mock.patch(
            "app.services.governance.contract", side_effect=_contract_side_effect(deps)
        ):
            self.assertFalse(gov.token_supports_votes(UNKNOWN_TOKEN))
            with self.assertRaises(gov.GovernanceError):
                gov.gov_factory_for_token(UNKNOWN_TOKEN)


class ListAndEnableApi(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.db = mock.MagicMock()
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=1, role_label="issuer", address="0x" + "71" * 20, username="issuer", display_name="Issuer"
        )
        self.patches = [
            mock.patch.object(gov, "governance_available", return_value=True),
            mock.patch.object(gov, "require_available"),
            mock.patch.object(gov, "sync_governance", return_value={}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        app.dependency_overrides.clear()

    def test_list_marks_offering_asset_supports_votes(self):
        offering = SimpleNamespace(
            id=7, title="LSR02", symbol="LSR02", token_address=OFFERING_TOKEN
        )
        legacy = SimpleNamespace(id=3, title="SUN", symbol="SUN", token_address=LEGACY_TOKEN)

        def _supports(token):
            return Web3.to_checksum_address(token) in {LEGACY_TOKEN, OFFERING_TOKEN}

        ga_q = mock.MagicMock()
        ga_q.filter.return_value = ga_q
        ga_q.one_or_none.return_value = None

        re_q = mock.MagicMock()
        re_q.filter.return_value = re_q
        re_q.order_by.return_value = re_q
        re_q.all.return_value = [legacy, offering]

        def _query(model):
            from app.models.db import GovernanceAsset, RealEstate

            if model is RealEstate:
                return re_q
            if model is GovernanceAsset:
                return ga_q
            return mock.MagicMock()

        self.db.query.side_effect = _query
        with mock.patch.object(gov, "token_supports_votes", side_effect=_supports):
            res = self.client.get("/governance/assets")
            self.assertEqual(res.status_code, 200, res.text)
            by_id = {row["asset_id"]: row for row in res.json()}
            self.assertTrue(by_id[7]["supports_votes"])
            self.assertTrue(by_id[3]["supports_votes"])
            self.assertFalse(by_id[7]["enabled"])

    def test_enable_offering_asset_calls_offering_governance_factory(self):
        offering = SimpleNamespace(
            id=7, title="LSR02", symbol="LSR02", token_address=OFFERING_TOKEN
        )
        self.db.get.return_value = offering
        ga_q = mock.MagicMock()
        ga_q.filter.return_value = ga_q
        ga_q.one_or_none.return_value = None
        self.db.query.return_value = ga_q

        offering_gov = FakeGovFactory(OFFERING_GOV_FACTORY)
        live = {
            "governor": GOVERNOR_ADDR,
            "timelock": TIMELOCK_ADDR,
            "record": RECORD_ADDR,
            "treasury_musdc": "0",
            "property_status": "Active",
            "property_status_label": "Đang khai thác",
            "manager": "0x" + "00" * 20,
            "manager_name": "",
            "decision_count": 0,
            "votable_supply": "0",
            "total_supply": "0",
            "timelock_delay_seconds": 60,
            "guardian_can_cancel": True,
        }
        ga_row = SimpleNamespace(
            real_estate_id=7,
            governor_address=live["governor"],
            timelock_address=live["timelock"],
            record_address=live["record"],
        )

        with mock.patch.object(
            gov, "gov_factory_for_token", return_value=("OfferingAssetGovernanceFactory", offering_gov)
        ), mock.patch.object(gov, "token_supports_votes", return_value=True), mock.patch(
            "app.api.governance.send_address_tx", return_value="0xabc"
        ) as send_tx, mock.patch(
            "app.api.governance._receipt", return_value={"blockNumber": 1, "gasUsed": 100}
        ), mock.patch.object(
            gov,
            "upsert_governance_asset",
            return_value=ga_row,
        ), mock.patch.object(gov, "asset_live", return_value=live):
            offering_gov.events = SimpleNamespace(
                GovernanceCreated=lambda: SimpleNamespace(
                    process_receipt=lambda *_a, **_k: [
                        {
                            "args": {
                                "asset": OFFERING_TOKEN,
                                "governor": live["governor"],
                                "timelock": live["timelock"],
                                "record": live["record"],
                            }
                        }
                    ]
                )
            )
            res = self.client.post("/governance/assets/7/enable")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(send_tx.call_args.kwargs["contract_name"], "OfferingAssetGovernanceFactory")
            self.assertEqual(offering_gov.created, [OFFERING_TOKEN])
            self.assertEqual(res.json()["asset_id"], 7)


class ProposeAndVoteOffering(unittest.TestCase):
    """Once governance is enabled for an offering asset, propose + vote go through the same APIs."""

    def setUp(self):
        self.client = TestClient(app)
        self.db = mock.MagicMock()
        app.dependency_overrides[get_db] = lambda: self.db
        self.investor = SimpleNamespace(
            id=9, role_label="investor", address="0x" + "91" * 20, username="inv", display_name="Inv"
        )
        app.dependency_overrides[get_current_user] = lambda: self.investor
        self.ga = SimpleNamespace(
            real_estate_id=7,
            token_address=OFFERING_TOKEN,
            governor_address=GOVERNOR_ADDR,
            timelock_address=TIMELOCK_ADDR,
            record_address=RECORD_ADDR,
            factory_address=OFFERING_GOV_FACTORY,
        )
        self.patches = [
            mock.patch.object(gov, "governance_available", return_value=True),
            mock.patch.object(gov, "require_available"),
            mock.patch.object(gov, "sync_governance", return_value={}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        app.dependency_overrides.clear()

    def test_propose_for_offering_governance_asset(self):
        from app.api import governance as api

        proposal_row = SimpleNamespace(
            id=1,
            real_estate_id=7,
            governor_address=GOVERNOR_ADDR,
            proposal_id="42",
            proposer=self.investor.address,
            description="# Bao tri\n\nThang may",
            actions_json="[]",
            targets_json="[]",
            values_json="[]",
            calldatas_json="[]",
            create_tx="0x1",
            queue_tx=None,
            execute_tx=None,
            cancel_tx=None,
        )
        asset = SimpleNamespace(id=7, symbol="LSR02", title="Lam Son")
        ga_q = mock.MagicMock()
        ga_q.filter.return_value = ga_q
        ga_q.one.return_value = self.ga
        ga_q.one_or_none.return_value = self.ga
        self.db.query.return_value = ga_q
        self.db.get.side_effect = lambda model, pk: asset if pk == 7 else proposal_row if pk == 1 else None

        governor = mock.MagicMock()
        governor.functions.hashProposal.return_value.call.return_value = 42
        governor.functions.proposalSnapshot.return_value.call.return_value = 0
        governor.functions.propose.return_value = SimpleNamespace()

        with mock.patch.object(api, "_ga", return_value=self.ga), mock.patch.object(
            gov, "build_actions", return_value=([RECORD_ADDR], [0], [b"\x12\x34"], [{"type": "set_status", "status": "UnderRenovation"}])
        ), mock.patch.object(gov, "governor_of", return_value=governor), mock.patch(
            "app.api.governance.send_address_tx", return_value="0xpropose"
        ) as send_tx, mock.patch.object(
            api, "_apply_governor_receipt", return_value=["ProposalCreated"]
        ), mock.patch.object(
            gov, "_proposal_row", return_value=proposal_row
        ), mock.patch.object(
            api, "_proposal_out", return_value={"id": 1, "proposal_id": "42", "asset_id": 7, "state": "Pending"}
        ), mock.patch(
            "app.api.governance.notify_role"
        ), mock.patch.object(
            api, "_receipt", return_value={"gasUsed": 21000}
        ):
            res = self.client.post(
                "/governance/proposals",
                json={
                    "asset_id": 7,
                    "title": "Bao tri thang may",
                    "body": "LSR02",
                    "actions": [{"type": "set_status", "status": "UnderRenovation"}],
                },
            )
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["asset_id"], 7)
            self.assertEqual(send_tx.call_args.kwargs["contract_name"], "AssetGovernor")
            self.assertEqual(send_tx.call_args.kwargs["action"], "governance:propose")

    def test_vote_for_offering_proposal(self):
        from app.api import governance as api

        proposal_row = SimpleNamespace(
            id=1,
            real_estate_id=7,
            governor_address=GOVERNOR_ADDR,
            proposal_id="42",
            proposer=self.investor.address,
            description="# Bao tri",
            actions_json="[]",
            targets_json="[]",
            values_json="[]",
            calldatas_json="[]",
            create_tx="0x1",
            queue_tx=None,
            execute_tx=None,
            cancel_tx=None,
        )
        self.db.get.return_value = proposal_row
        ga_q = mock.MagicMock()
        ga_q.filter.return_value = ga_q
        ga_q.one.return_value = self.ga
        self.db.query.return_value = ga_q

        governor = mock.MagicMock()
        governor.functions.state.return_value.call.return_value = 1  # Active
        governor.functions.castVote.return_value = SimpleNamespace()

        with mock.patch.object(gov, "governor_of", return_value=governor), mock.patch(
            "app.api.governance.send_address_tx", return_value="0xvote"
        ) as send_tx, mock.patch.object(
            api, "_apply_governor_receipt", return_value=["VoteCast"]
        ), mock.patch.object(
            api, "_proposal_out", return_value={"id": 1, "asset_id": 7, "state": "Active", "my_has_voted": True}
        ), mock.patch.object(
            api, "_receipt", return_value={"gasUsed": 12000}
        ):
            res = self.client.post("/governance/proposals/1/vote", json={"support": "for"})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["asset_id"], 7)
            self.assertEqual(send_tx.call_args.kwargs["action"], "governance:vote:for")


class SyncBothFactories(unittest.TestCase):
    def test_sync_governance_walks_both_factory_addresses(self):
        deps = _deps()
        seen = []

        class EvFactory:
            def __init__(self, address):
                self.address = Web3.to_checksum_address(address)
                self.events = SimpleNamespace(
                    GovernanceCreated=lambda: SimpleNamespace(get_logs=lambda **_k: [])
                )

        def fake_at(name, addr):
            seen.append(Web3.to_checksum_address(addr))
            return EvFactory(addr)

        db = mock.MagicMock()
        cursor = SimpleNamespace(last_block=-1, updated_at=None)
        ga_q = mock.MagicMock()
        ga_q.filter.return_value = ga_q
        ga_q.all.return_value = []
        db.query.return_value = ga_q

        ms = mock.MagicMock()
        ms.address = deps["AdminMultisig"]
        ms.events.Submitted.return_value.get_logs.return_value = []

        with mock.patch.object(gov, "governance_available", return_value=True), mock.patch.object(
            gov, "deployed", return_value=deps
        ), mock.patch.object(gov, "get_web3") as w3, mock.patch.object(
            gov, "at", side_effect=fake_at
        ), mock.patch.object(
            gov, "_cursor", return_value=cursor
        ), mock.patch.object(
            gov, "_logs", return_value=[]
        ), mock.patch.object(
            gov, "multisig", return_value=ms
        ):
            w3.return_value.eth.block_number = 10
            out = gov.sync_governance(db)
            self.assertNotEqual(out.get("available"), False)
            self.assertIn(Web3.to_checksum_address(GOV_FACTORY), seen)
            self.assertIn(Web3.to_checksum_address(OFFERING_GOV_FACTORY), seen)


class OfferingValuationApi(unittest.TestCase):
    """Valuation list / appraisal report / relay / sync-token for offering RealEstate rows."""

    def setUp(self):
        self.client = TestClient(app)
        self.db = mock.MagicMock()
        app.dependency_overrides[get_db] = lambda: self.db
        self.user = SimpleNamespace(
            id=2, role_label="issuer", address="0x" + "72" * 20, username="issuer", display_name="Issuer"
        )
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.asset = SimpleNamespace(
            id=42,
            symbol="LSR02",
            title="Lam Son",
            location="Q1",
            subtype="apartment",
            area_m2=75.0,
            token_address=OFFERING_TOKEN,
            valuation="200000000000",
            issuer_id=2,
        )

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_valuation_list_includes_offering_asset(self):
        re_q = mock.MagicMock()
        re_q.filter.return_value = re_q
        re_q.order_by.return_value = re_q
        re_q.all.return_value = [self.asset]
        ai_q = mock.MagicMock()
        ai_q.filter.return_value = ai_q
        ai_q.order_by.return_value = ai_q
        ai_q.first.return_value = None
        ap_q = mock.MagicMock()
        ap_q.filter.return_value = ap_q
        ap_q.count.return_value = 0

        def _query(model):
            from app.models.db import AiValuation, Appraisal, RealEstate

            if model is RealEstate:
                return re_q
            if model is AiValuation:
                return ai_q
            if model is Appraisal:
                return ap_q
            return mock.MagicMock()

        self.db.query.side_effect = _query
        with mock.patch.object(O, "available", return_value=True), mock.patch.object(
            O, "latest", return_value={"value_usdc": "200000000000", "fresh": True, "flagged": False}
        ) as latest:
            res = self.client.get("/valuation/assets")
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(len(body), 1)
            self.assertEqual(body[0]["asset_id"], 42)
            self.assertEqual(body[0]["token_address"], OFFERING_TOKEN)
            latest.assert_called_with(OFFERING_TOKEN)

    def test_valuation_asset_detail_works_for_offering_real_estate(self):
        self.db.get.return_value = self.asset
        ai_q = mock.MagicMock()
        ai_q.filter.return_value = ai_q
        ai_q.order_by.return_value = ai_q
        ai_q.limit.return_value = ai_q
        ai_q.all.return_value = []
        ap_q = mock.MagicMock()
        ap_q.filter.return_value = ap_q
        ap_q.order_by.return_value = ap_q
        ap_q.limit.return_value = ap_q
        ap_q.all.return_value = []

        def _query(model):
            from app.models.db import AiValuation, Appraisal

            if model is AiValuation:
                return ai_q
            if model is Appraisal:
                return ap_q
            return mock.MagicMock()

        self.db.query.side_effect = _query
        with mock.patch("app.api.valuation.O.available", return_value=False):
            res = self.client.get("/valuation/assets/42")
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["asset_id"], 42)
            self.assertEqual(body["token_address"], OFFERING_TOKEN)
            self.assertEqual(body["token_valuation"], "200000000000")

    def test_appraisal_report_bytes_bind_offering_token(self):
        """Report JSON (hashed before EIP-712 sign) must embed the offering token address."""
        report = {
            "type": "rwa-appraisal-report/v1",
            "asset": {
                "id": self.asset.id,
                "symbol": self.asset.symbol,
                "title": self.asset.title,
                "location": self.asset.location,
                "token": self.asset.token_address,
            },
            "appraiser": "0x" + "99" * 20,
            "license_id": "TDV-1",
            "value_usdc": "210000000000",
            "note": "offering",
            "issued_at": 1_800_000_000,
            "valid_until": 1_807_776_000,
        }
        raw, digest = O.report_bytes(report)
        self.assertIn(OFFERING_TOKEN.lower().encode(), raw.lower())
        self.assertTrue(digest.startswith("0x"))
        self.assertEqual(len(digest), 66)

    def test_relay_uses_offering_asset_token_address(self):
        self.db.get.return_value = self.asset
        pending = SimpleNamespace(
            id=5,
            real_estate_id=42,
            status="pending",
            oracle_address=ORACLE_ADDR,
            appraiser=Web3.to_checksum_address("0x" + "a1" * 20),
            valid_until=9_999_999_999,
            signature="0x" + "11" * 65,
            value_usdc="210000000000",
            ai_estimate_usdc="200000000000",
            ai_low_usdc="100000000000",
            ai_high_usdc="300000000000",
            model_hash="0x" + "ab" * 32,
            report_hash="0x" + "cd" * 32,
            report_cid="",
            issued_at=1_800_000_000,
            nonce="7",
            asset_address=OFFERING_TOKEN,
        )
        q = mock.MagicMock()
        q.filter.return_value = q
        q.order_by.return_value = q
        q.all.return_value = [pending]
        self.db.query.return_value = q

        oracle_c = mock.MagicMock()
        oracle_c.address = ORACLE_ADDR
        oracle_c.functions.submitAppraisals.return_value = SimpleNamespace()

        with mock.patch.object(O, "oracle", return_value=oracle_c), mock.patch.object(
            O, "head_timestamp", return_value=1_800_000_100
        ), mock.patch.object(
            O, "params", return_value={"min_appraisers": 1, "max_spread_bps": 500, "max_validity_seconds": 365 * 86400}
        ), mock.patch.object(
            O, "message", return_value={"asset": OFFERING_TOKEN, "valueUSDC": 1}
        ), mock.patch(
            "app.api.valuation.send_address_tx", return_value="0xrelay"
        ) as send_tx, mock.patch(
            "app.api.valuation.get_web3"
        ) as w3, mock.patch.object(
            O, "latest", return_value={"value_usdc": "210000000000", "fresh": True, "flagged": False}
        ) as latest:
            w3.return_value.eth.get_transaction_receipt.return_value = {"gasUsed": 90000}
            res = self.client.post("/valuation/assets/42/relay", json={})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["tx_hash"], "0xrelay")
            latest.assert_called_with(OFFERING_TOKEN)
            self.assertEqual(send_tx.call_args.args[4], "ValuationOracle")

    def test_sync_token_copies_appraisal_onto_offering_asset(self):
        self.db.get.return_value = self.asset
        with mock.patch.object(O, "available", return_value=True), mock.patch.object(
            O, "latest", return_value={"value_usdc": "215000000000", "fresh": True, "flagged": False}
        ) as latest, mock.patch(
            "app.api.assets._set_valuation_onchain", return_value="0xsync"
        ) as set_val:
            res = self.client.post("/valuation/assets/42/sync-token")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["tx_hash"], "0xsync")
            self.assertEqual(res.json()["valuation"], "215000000000")
            latest.assert_called_with(OFFERING_TOKEN)
            self.assertEqual(set_val.call_args.args[0].token_address, OFFERING_TOKEN)
            self.assertEqual(set_val.call_args.args[1], 215000000000)
