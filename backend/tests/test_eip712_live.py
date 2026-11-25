"""EIP-712 document signing end to end against a running demo-up lab (skips otherwise):
Issuer attest -> Compliance review -> sale opens -> investor PurchaseAck -> buy."""

from __future__ import annotations

import unittest

from web3 import Web3

from app.core.config import get_settings
from app.models.db import AuditSign, DocumentSignature, SessionLocal
from app.services import eip712
from app.services.chain import load_deployments
from test_compliance_rules import TOKEN, USDC, _call


class LiveDocumentSigning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            _, health = _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        if not health.get("ipfs"):
            raise unittest.SkipTest("IPFS is not up")
        if not load_deployments().get("DocumentRegistry"):
            raise unittest.SkipTest("DocumentRegistry not deployed: re-run demo-up")
        cls.t = {}
        for name in ("compliance", "issuer", "investorA"):
            status, body = _call("POST", "/auth/login", {"username": name, "password": "lab"})
            if status != 200:
                raise unittest.SkipTest("lab users not seeded")
            cls.t[name] = body["access_token"]
        _, accounts = _call("GET", "/auth/accounts")
        cls.acc = {a["username"]: a for a in accounts}
        for name in ("issuer", "investorA"):
            status, body = _call("POST", f"/kyc/whitelist/{cls.acc[name]['id']}?foreign=false", token=cls.t["compliance"])
            assert status == 200, body
        status, asset = _call(
            "POST", "/assets", {"title": "EIP-712 test", "subtype": "apartment", "location": "Q7", "symbol": "SIG"},
            cls.t["issuer"],
        )
        assert status == 200, asset
        cls.asset_id = asset["id"]
        status, body = _call(
            "POST", f"/assets/{cls.asset_id}/mint", {"to": cls.acc["issuer"]["address"], "amount": str(100 * TOKEN)},
            cls.t["issuer"],
        )
        assert status == 200, body
        status, res = _call("POST", f"/assets/{cls.asset_id}/documents/deed", None, cls.t["issuer"])
        assert status == 200, res
        cls.deed = res["document"]
        _call("POST", "/usdc/faucet", {"amount": str(1000 * USDC)}, cls.t["investorA"])

    def _sign(self, purpose, who, **extra):
        return _call(
            "POST", f"/assets/{self.asset_id}/documents/{self.deed['cid']}/sign", {"purpose": purpose, **extra}, self.t[who]
        )

    def _open(self):
        return _call(
            "POST", "/sales", {"asset_id": self.asset_id, "amount": str(50 * TOKEN), "price_per_token": str(USDC)},
            self.t["issuer"],
        )

    def test_1_flow(self):
        self.assertEqual(self.deed["doc_type"], "legal_deed")
        if get_settings().doc_signing_gate:
            status, body = self._open()
            self.assertEqual(status, 400, body)
            self.assertIn("EIP-712", body["detail"])

        status, body = self._sign("compliance_review", "compliance")
        self.assertEqual(status, 400, body)  # issuer signs first
        status, body = self._sign("issuer_attest", "investorA")
        self.assertEqual(status, 403, body)

        # Browser-wallet path: fetch typed data, sign locally, send the signature back.
        status, td = _call(
            "GET",
            f"/assets/{self.asset_id}/documents/{self.deed['cid']}/typed-data?purpose=issuer_attest",
            token=self.t["issuer"],
        )
        self.assertEqual(status, 200, td)
        typed = td["typed_data"]
        reg = eip712.registry_contract()
        onchain_digest = "0x" + bytes(reg.functions.hashAttestation(eip712.tx_args_attestation(typed)).call()).hex()
        self.assertEqual(onchain_digest, td["digest"])  # Python and Solidity agree byte for byte
        self.assertEqual("0x" + bytes(reg.functions.domainSeparator().call()).hex(), td["domain_separator"])

        wrong = eip712.sign(typed, get_settings().investor_a_private_key)
        status, body = self._sign("issuer_attest", "issuer", signature=wrong, deadline=typed["message"]["deadline"])
        self.assertEqual(status, 400, body)
        good = eip712.sign(typed, get_settings().issuer_private_key)
        status, body = self._sign("issuer_attest", "issuer", signature=good, deadline=typed["message"]["deadline"])
        self.assertEqual(status, 200, body)
        self.assertEqual(body["signature"]["signed_via"], "wallet")
        self.assertEqual(body["signatures"]["issuer"]["signer"], Web3.to_checksum_address(self.acc["issuer"]["address"]))
        self.assertFalse(body["signatures"]["complete"])
        status, again = self._sign("issuer_attest", "issuer")
        self.assertEqual(status, 400, again)

        status, body = self._sign("compliance_review", "compliance")  # lab key path
        self.assertEqual(status, 200, body)
        self.assertTrue(body["signatures"]["complete"])
        self.assertEqual(body["signature"]["signed_via"], "lab")

        status, detail = _call("GET", f"/assets/{self.asset_id}", token=self.t["investorA"])
        self.assertTrue(detail["doc_signing"]["deed_signed"])
        status, prev = _call("GET", f"/assets/{self.asset_id}/documents/{self.deed['cid']}/preview", token=self.t["investorA"])
        self.assertEqual(len(prev["signatures"]["items"]), 2)

        status, body = self._open()
        self.assertEqual(status, 200, body)

        amount = str(5 * TOKEN)
        status, body = _call("POST", f"/sales/{self.asset_id}/buy", {"amount": amount}, self.t["investorA"])
        self.assertEqual(status, 400, body)
        self.assertIn("PurchaseAck", body["detail"])
        status, ack = _call("POST", f"/sales/{self.asset_id}/ack", {"amount": amount}, self.t["investorA"])
        self.assertEqual(status, 200, ack)
        status, body = _call("POST", f"/sales/{self.asset_id}/buy", {"amount": str(6 * TOKEN)}, self.t["investorA"])
        self.assertEqual(status, 400, body)  # ack was for 5, not 6
        status, body = _call("POST", f"/sales/{self.asset_id}/buy", {"amount": amount}, self.t["investorA"])
        self.assertEqual(status, 200, body)
        self.assertEqual(body["ack_digest"], ack["digest"])
        status, body = _call("POST", f"/sales/{self.asset_id}/buy", {"amount": amount}, self.t["investorA"])
        self.assertEqual(status, 400, body)  # one ack, one buy

        rec = reg.functions.ackOf(bytes.fromhex(ack["digest"][2:])).call()
        self.assertEqual(Web3.to_checksum_address(rec[0]), Web3.to_checksum_address(self.acc["investorA"]["address"]))

        db = SessionLocal()
        try:
            actions = {a.action for a in db.query(AuditSign).filter(AuditSign.contract == "DocumentRegistry").all()}
            self.assertTrue({"attestDocument", "reviewDocument", "acknowledgePurchase"} <= actions, actions)
            used = db.query(DocumentSignature).filter(DocumentSignature.digest == ack["digest"]).one()
            self.assertEqual(used.status, "used")
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
