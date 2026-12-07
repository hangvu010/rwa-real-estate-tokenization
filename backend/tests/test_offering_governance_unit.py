"""Offering assets (OfferingAssetFactory) must support governance like legacy AssetFactory assets.

Unit tests: no chain. The second AssetGovernanceFactory (OfferingAssetGovernanceFactory) is
bound to OfferingAssetFactory; the backend must pick it when listing / enabling votes.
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
from app.models.db import get_db


FACTORY = "0x" + "11" * 20
OFFERING_FACTORY = "0x" + "22" * 20
GOV_FACTORY = "0x" + "33" * 20
OFFERING_GOV_FACTORY = "0x" + "44" * 20
LEGACY_TOKEN = Web3.to_checksum_address("0x" + "aa" * 20)
OFFERING_TOKEN = Web3.to_checksum_address("0x" + "bb" * 20)
UNKNOWN_TOKEN = Web3.to_checksum_address("0x" + "cc" * 20)


def _deps(**extra):
    return {
        "AssetFactory": FACTORY,
        "OfferingAssetFactory": OFFERING_FACTORY,
        "AssetGovernanceFactory": GOV_FACTORY,
        "OfferingAssetGovernanceFactory": OFFERING_GOV_FACTORY,
        "AdminMultisig": "0x" + "55" * 20,
        "AdminTimelock": "0x" + "66" * 20,
        **extra,
    }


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
            "app.services.governance.contract",
            side_effect=lambda name, addr=None: FakeFactory(
                addr or deps[name if name != "AssetFactory" else "AssetFactory"],
                {LEGACY_TOKEN} if (addr or deps.get(name)) == FACTORY else {OFFERING_TOKEN},
            )
            if name == "AssetFactory"
            else FakeGovFactory(addr or deps[name]),
        ):
            # contract("AssetFactory") -> main; contract("AssetFactory", offering) -> offering
            def _contract(name, addr=None):
                if name == "AssetFactory":
                    target = addr or deps["AssetFactory"]
                    owned = {LEGACY_TOKEN} if target.lower() == FACTORY.lower() else {OFFERING_TOKEN}
                    return FakeFactory(target, owned)
                if name == "AssetGovernanceFactory":
                    return FakeGovFactory(addr or deps["AssetGovernanceFactory"])
                raise AssertionError(name)

            with mock.patch("app.services.governance.contract", side_effect=_contract):
                key, factory = gov.gov_factory_for_token(LEGACY_TOKEN)
                self.assertEqual(key, "AssetGovernanceFactory")
                self.assertEqual(factory.address.lower(), GOV_FACTORY.lower())

    def test_offering_token_maps_to_offering_governance_factory(self):
        deps = _deps()

        def _contract(name, addr=None):
            if name == "AssetFactory":
                target = addr or deps["AssetFactory"]
                owned = {LEGACY_TOKEN} if target.lower() == FACTORY.lower() else {OFFERING_TOKEN}
                return FakeFactory(target, owned)
            if name == "AssetGovernanceFactory":
                return FakeGovFactory(addr or deps["AssetGovernanceFactory"])
            raise AssertionError(name)

        with mock.patch.object(gov, "deployed", return_value=deps), mock.patch(
            "app.services.governance.contract", side_effect=_contract
        ):
            key, factory = gov.gov_factory_for_token(OFFERING_TOKEN)
            self.assertEqual(key, "OfferingAssetGovernanceFactory")
            self.assertEqual(factory.address.lower(), OFFERING_GOV_FACTORY.lower())

    def test_unknown_token_is_not_votable(self):
        deps = _deps()

        def _contract(name, addr=None):
            if name == "AssetFactory":
                target = addr or deps["AssetFactory"]
                owned = {LEGACY_TOKEN} if target.lower() == FACTORY.lower() else {OFFERING_TOKEN}
                return FakeFactory(target, owned)
            raise AssertionError(name)

        with mock.patch.object(gov, "deployed", return_value=deps), mock.patch(
            "app.services.governance.contract", side_effect=_contract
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
            "governor": "0x" + "g1" * 20,
            "timelock": "0x" + "t1" * 20,
            "record": "0x" + "r1" * 20,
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
            # GovernanceCreated event path: forge one event so enable returns success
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
            self.assertEqual(send_tx.call_args.kwargs["contract_name"], "AssetGovernanceFactory")
            self.assertEqual(offering_gov.created, [OFFERING_TOKEN])
            self.assertEqual(res.json()["asset_id"], 7)


class OfferingValuationResolve(unittest.TestCase):
    """Valuation APIs key off RealEstate.token_address; dossier-linked offering assets must resolve."""

    def setUp(self):
        self.client = TestClient(app)
        self.db = mock.MagicMock()
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=2, role_label="issuer", address="0x" + "72" * 20, username="issuer", display_name="Issuer"
        )

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_valuation_asset_detail_works_for_offering_real_estate(self):
        row = SimpleNamespace(
            id=42,
            symbol="LSR02",
            title="Lam Son",
            location="Q1",
            token_address=OFFERING_TOKEN,
            valuation="200000000000",
            issuer_id=2,
        )
        self.db.get.return_value = row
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
