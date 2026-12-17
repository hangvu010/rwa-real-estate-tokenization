"""Opt-in KYC claim revocation on enforcement (no chain: chain calls are replaced).

Freeze with revoke_kyc=true revokes the ONCHAINID claims, removes the legacy whitelist, moves the
investor profile to revoked and writes a claim_revoke enforcement row. Without the flag nothing of
that happens; unfreeze ignores the flag. A revocation failure after a successful freeze is reported
as a partial result, not a 500. The AML freeze records the freeze and takes the same flag. Forced
transfer also requires ClaimIdentityRegistry.isVerified for the receiver when ONCHAINID is deployed."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.models.db import (
    AmlAlert,
    Base,
    EnforcementAction,
    InvestorProfile,
    KycApplication,
    RealEstate,
    User,
    get_db,
)
from app.services import onchainid

SHA = "ab" * 32
CLAIM_TX = ["0x" + "b1" * 32, "0x" + "b2" * 32, "0x" + "b3" * 32]
FREEZE_TX = "0x" + "f1" * 32
WL_TX = "0x" + "e1" * 32
FREEZE = {"reason_code": "COURT_ORDER", "reason_text": "Lenh toa an so 01/2026", "basis_doc_sha256": SHA}


class RevokeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        db = self.Session()
        db.add(User(id=3, username="compliance", display_name="Compliance", role_label="compliance",
                    address="0x" + "33" * 20))
        db.add(User(id=4, username="inv", display_name="Inv", role_label="investor", address="0x" + "44" * 20))
        db.add(User(id=5, username="inv2", display_name="Inv2", role_label="investor", address="0x" + "55" * 20))
        db.add(RealEstate(id=1, title="Can ho", subtype="apartment", location="Q1", symbol="CH1", issuer_id=3,
                          status="tokenized", token_address="0x" + "cc" * 20, valuation="1"))
        db.add(InvestorProfile(user_id=4, kyc_status="approved", tier=2))
        db.add(InvestorProfile(user_id=5, kyc_status="approved", tier=1))
        db.commit()
        db.close()
        from app.main import app
        from app.services.auth import get_current_user

        self.app = app

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=3, role_label="compliance", address="0x" + "33" * 20, username="compliance",
            display_name="Compliance", email=None)
        self.client = TestClient(app, raise_server_exceptions=False)

        # Simulated chain state.
        self.claims_verified = True
        self.legacy_verified = True
        self.revoke = mock.Mock(side_effect=self._revoke)
        self.registry = mock.Mock()
        self.registry.functions.isVerified.side_effect = lambda a: SimpleNamespace(call=lambda: self.legacy_verified)
        self.registry.functions.removeFromWhitelist.side_effect = lambda a: ("remove", a)

        def _send(**kw):
            if kw.get("action") == "removeFromWhitelist":
                self.legacy_verified = False
                return WL_TX
            return FREEZE_TX

        self.send = mock.Mock(side_effect=_send)
        token = mock.Mock()
        token.functions.setFrozen.return_value = mock.Mock()
        patches = [
            mock.patch("app.api.kyc.asset_token", return_value=token),
            mock.patch("app.api.kyc.send_role_tx", self.send),
            mock.patch("app.api.aml.asset_token", return_value=token),
            mock.patch("app.api.aml.send_role_tx", self.send),
            mock.patch("app.api.aml.load_deployments", return_value={}),
            mock.patch("app.services.enforcement.contract", return_value=self.registry),
            mock.patch("app.services.enforcement.send_role_tx", self.send),
            mock.patch("app.services.enforcement.onchainid.available", return_value=True),
            mock.patch("app.services.enforcement.onchainid.status",
                       side_effect=lambda w: {"verified": self.claims_verified}),
            mock.patch("app.services.enforcement.onchainid.revoke_claims", self.revoke),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _revoke(self, db, *, wallet, actor_id):
        if not self.claims_verified:
            return []
        self.claims_verified = False
        return list(CLAIM_TX)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def rows(self, kind):
        db = self.Session()
        try:
            return db.query(EnforcementAction).filter(EnforcementAction.kind == kind).all()
        finally:
            db.close()

    def profile(self, uid=4):
        db = self.Session()
        try:
            return db.query(InvestorProfile).filter(InvestorProfile.user_id == uid).one().kyc_status
        finally:
            db.close()

    def removed_apps(self, uid=4):
        db = self.Session()
        try:
            return db.query(KycApplication).filter(KycApplication.user_id == uid,
                                                   KycApplication.status == "removed").count()
        finally:
            db.close()


class FreezeRevoke(RevokeBase):
    def freeze(self, **extra):
        return self.client.post("/kyc/freeze", json={"asset_id": 1, "user_id": 4, "frozen": True, **FREEZE, **extra})

    def test_flag_revokes_claims_whitelist_profile_and_records(self):
        r = self.freeze(revoke_kyc=True)
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["tx_hash"], FREEZE_TX)
        rev = body["kyc_revocation"]
        self.assertTrue(rev["ok"])
        self.assertFalse(rev["partial"])
        self.assertEqual(rev["claim_tx_hashes"], CLAIM_TX)
        self.assertEqual(rev["whitelist_tx_hash"], WL_TX)
        self.assertEqual(rev["tx_hashes"], CLAIM_TX + [WL_TX])
        self.assertEqual(self.revoke.call_args.kwargs["wallet"], Web3.to_checksum_address("0x" + "44" * 20))
        self.registry.functions.removeFromWhitelist.assert_called_once()
        self.assertEqual(self.profile(), "revoked")
        self.assertEqual(self.removed_apps(), 1)
        rows = self.rows("claim_revoke")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].target_user_id, rows[0].asset_id, rows[0].tx_hash), (4, 1, CLAIM_TX[0]))
        self.assertEqual(rows[0].reason_code, "COURT_ORDER")
        self.assertEqual(len(self.rows("freeze")), 1)

    def test_without_flag_nothing_is_revoked(self):
        r = self.freeze()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("kyc_revocation", r.json())
        self.revoke.assert_not_called()
        self.registry.functions.removeFromWhitelist.assert_not_called()
        self.assertEqual(self.profile(), "approved")
        self.assertEqual(self.rows("claim_revoke"), [])

    def test_unfreeze_ignores_flag(self):
        r = self.client.post("/kyc/freeze", json={"asset_id": 1, "user_id": 4, "frozen": False,
                                                 "reason_code": "ERROR_CORRECTION", "reason_text": "Mo bang",
                                                 "revoke_kyc": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("kyc_revocation", r.json())
        self.revoke.assert_not_called()
        self.assertEqual(self.profile(), "approved")

    def test_partial_failure_is_reported_not_500(self):
        self.revoke.side_effect = onchainid.ChainError("compliance key out of ETH")
        r = self.freeze(revoke_kyc=True)
        self.assertEqual(r.status_code, 200, r.text)
        rev = r.json()["kyc_revocation"]
        self.assertFalse(rev["ok"])
        self.assertTrue(rev["partial"])
        self.assertIn("tạm khóa", rev["message_vi"])
        self.assertIn("frozen", rev["message_en"])
        self.assertIn("ETH", rev["error"])
        self.assertEqual(len(self.rows("freeze")), 1)
        self.assertEqual(self.rows("claim_revoke"), [])
        self.assertEqual(self.profile(), "approved")

    def test_retry_after_partial_failure_completes_without_duplicate_rows(self):
        self.revoke.side_effect = [onchainid.ChainError("rpc down"), None]
        first = self.freeze(revoke_kyc=True).json()["kyc_revocation"]
        self.assertTrue(first["partial"])
        self.revoke.side_effect = self._revoke
        second = self.freeze(revoke_kyc=True).json()["kyc_revocation"]
        self.assertTrue(second["ok"], second)
        self.assertEqual(self.profile(), "revoked")
        self.assertEqual(len(self.rows("claim_revoke")), 1)
        # Third call: everything already revoked -> idempotent, no new row, no new txs.
        third = self.freeze(revoke_kyc=True).json()["kyc_revocation"]
        self.assertTrue(third["ok"])
        self.assertTrue(third["already_revoked"])
        self.assertEqual(third["tx_hashes"], [])
        self.assertEqual(len(self.rows("claim_revoke")), 1)
        self.assertEqual(self.removed_apps(), 1)

    def test_retry_when_claims_done_but_whitelist_failed(self):
        calls = {"n": 0}
        orig = self.send.side_effect

        def flaky(**kw):
            if kw.get("action") == "removeFromWhitelist":
                calls["n"] += 1
                if calls["n"] == 1:
                    raise RuntimeError("whitelist tx reverted")
            return orig(**kw)

        self.send.side_effect = flaky
        first = self.freeze(revoke_kyc=True).json()["kyc_revocation"]
        self.assertTrue(first["partial"])
        self.assertEqual(first["claim_tx_hashes"], CLAIM_TX)
        second = self.freeze(revoke_kyc=True).json()["kyc_revocation"]
        self.assertTrue(second["ok"], second)
        self.assertEqual(second["claim_tx_hashes"], [])
        self.assertEqual(second["whitelist_tx_hash"], WL_TX)
        self.assertEqual(self.profile(), "revoked")
        self.assertEqual(len(self.rows("claim_revoke")), 1)


class AmlFreezeRevoke(RevokeBase):
    def setUp(self):
        super().setUp()
        db = self.Session()
        db.add(AmlAlert(id=7, tx_hash="0x" + "77" * 32, log_index=0, kind="p2p_transfer",
                        wallet=Web3.to_checksum_address("0x" + "44" * 20), real_estate_id=1,
                        token_address="0x" + "cc" * 20, risk_score=90.0, status="open",
                        created_at=datetime(2026, 12, 1)))
        db.commit()
        db.close()

    def test_aml_freeze_records_enforcement(self):
        r = self.client.post("/compliance/aml/alerts/7/freeze", json={"note": "Vong giao dich"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("kyc_revocation", r.json())
        rows = self.rows("freeze")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].reason_code, rows[0].target_user_id, rows[0].asset_id), ("AML_SUSPICION", 4, 1))
        self.assertIn("Vong giao dich", rows[0].reason_text)
        self.revoke.assert_not_called()
        self.assertEqual(self.profile(), "approved")

    def test_aml_freeze_with_flag_revokes(self):
        r = self.client.post("/compliance/aml/alerts/7/freeze", json={"note": "", "revoke_kyc": True})
        self.assertEqual(r.status_code, 200, r.text)
        rev = r.json()["kyc_revocation"]
        self.assertTrue(rev["ok"], rev)
        self.assertEqual(rev["tx_hashes"], CLAIM_TX + [WL_TX])
        self.assertEqual(self.profile(), "revoked")
        self.assertEqual(len(self.rows("freeze")), 1)
        self.assertEqual(len(self.rows("claim_revoke")), 1)

    def test_aml_partial_failure(self):
        self.revoke.side_effect = RuntimeError("boom")
        r = self.client.post("/compliance/aml/alerts/7/freeze", json={"revoke_kyc": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "frozen")
        self.assertTrue(r.json()["kyc_revocation"]["partial"])


USERS = {
    3: SimpleNamespace(id=3, role_label="compliance", address="0x" + "c3" * 20, username="c", display_name="C"),
    4: SimpleNamespace(id=4, role_label="investor", address="0x" + "44" * 20, username="a", display_name="A"),
    5: SimpleNamespace(id=5, role_label="investor", address="0x" + "55" * 20, username="b", display_name="B"),
}


class FakeDb:
    def get(self, _model, key):
        return USERS.get(key)


class ForcedReceiverClaims(unittest.TestCase):
    def setUp(self):
        from app.main import app
        from app.services.auth import get_current_user

        self.app = app
        app.dependency_overrides[get_db] = lambda: FakeDb()
        app.dependency_overrides[get_current_user] = lambda: USERS[3]
        self.client = TestClient(app, raise_server_exceptions=False)
        self.asset = SimpleNamespace(id=1, token_address="0x" + "77" * 20, symbol="SUN")
        token = mock.MagicMock()
        token.functions.balanceOf.return_value.call.return_value = 10 * 10**18
        token.functions.isFrozen.return_value.call.return_value = False
        self.token = token

    def tearDown(self):
        self.app.dependency_overrides.clear()

    def post(self, *, claims_available=True, claims_verified=True, raises=False):
        claim_reg = mock.MagicMock()
        if raises:
            claim_reg.functions.isVerified.return_value.call.side_effect = RuntimeError("rpc")
        else:
            claim_reg.functions.isVerified.return_value.call.return_value = claims_verified
        with mock.patch("app.api.forced._asset_or_404", return_value=self.asset), mock.patch(
            "app.api.forced.asset_token", return_value=self.token
        ), mock.patch("app.api.forced._on_chain_verified", return_value=True), mock.patch(
            "app.api.forced.onchainid.available", return_value=claims_available
        ), mock.patch("app.api.forced.contract", return_value=claim_reg) as c, mock.patch(
            "app.api.forced.send_role_tx", return_value="0x" + "ab" * 32
        ) as send, mock.patch("app.api.auditor.record_enforcement"):
            res = self.client.post("/compliance/forced-transfer", json={
                "asset_id": 1, "from_user_id": 4, "to_user_id": 5, "amount": str(10**18),
                "reason": "Mat khoa vi, co quyet dinh cua toa"})
        return res, send, c

    def test_receiver_with_revoked_claims_is_refused(self):
        res, send, c = self.post(claims_verified=False)
        self.assertEqual(res.status_code, 400, res.text)
        self.assertIn("định danh số", res.json()["detail"])
        self.assertNotIn("ONCHAINID", res.json()["detail"])
        c.assert_called_with("ClaimIdentityRegistry")
        send.assert_not_called()

    def test_unverifiable_claims_are_refused(self):
        res, send, _ = self.post(raises=True)
        self.assertEqual(res.status_code, 400, res.text)
        send.assert_not_called()

    def test_verified_on_both_registries_passes(self):
        res, send, _ = self.post(claims_verified=True)
        self.assertEqual(res.status_code, 200, res.text)
        send.assert_called_once()

    def test_without_onchainid_only_legacy_registry_counts(self):
        res, send, c = self.post(claims_available=False, claims_verified=False)
        self.assertEqual(res.status_code, 200, res.text)
        c.assert_not_called()


if __name__ == "__main__":
    unittest.main()
