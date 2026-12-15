"""AI valuation + appraiser oracle end to end against a running demo-up lab (skips otherwise).

New asset (issuer 1000 tokens, investorA 600) -> AI estimate stored -> appraiser 1 signs EIP-712
(lab key) and investorA relays (anyone may) -> replay refused -> appraiser 2 signs with an
"external wallet" (prepare -> sign typed data locally -> attach), a signature from the wrong key
is refused -> governance sale proposal carries the oracle guard; with a flagged appraisal the
execution fails, a two-appraiser batch clears the flag and the sale executes -> primary sale price
gate -> multisig 2-of-3 suspends an appraiser at once (his signed appraisal can no longer be
relayed) -> an expired appraisal is not relayed (Anvil time travel).
"""

from __future__ import annotations

import secrets
import time
import unittest
from tests.live_wallet import legacy_transfer
from app.core.config import LAB_DEFAULTS

from eth_account import Account

from tests.test_compliance_rules import TOKEN, _call
from tests.lab_seed import mint_legacy  # noqa: E402

APT = {"property_type": "apartment", "province": "Hồ Chí Minh", "district": "Quận 7", "area_m2": 75, "bedrooms": 2, "legal_status": "so_do_hong"}


class LiveValuation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        try:
            from app.services.chain import get_web3, load_deployments

            cls.w3 = get_web3()
            deps = load_deployments()
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"chain RPC not reachable from the test process: {exc}")
        if not deps.get("ValuationOracle"):
            raise unittest.SkipTest("ValuationOracle not deployed (run scripts/demo-up.sh)")
        _, cfg = _call("GET", "/config")
        if int(cfg.get("chain_id") or 0) != int(cls.w3.eth.chain_id):
            raise unittest.SkipTest("test process and API are on different chains")
        cls.anvil = int(cls.w3.eth.chain_id) == 31337
        cls.t = {}
        for name in ("admin", "compliance", "issuer", "investorA", "investorB"):
            status, body = _call("POST", "/auth/login", {"username": name, "password": "lab"})
            if status != 200:
                raise unittest.SkipTest("lab users not seeded")
            cls.t[name] = body["access_token"]
        _, accounts = _call("GET", "/auth/accounts")
        cls.acc = {a["username"]: a for a in accounts}
        for name in ("issuer", "investorA", "investorB"):
            status, body = _call("POST", f"/kyc/whitelist/{cls.acc[name]['id']}?foreign=false", token=cls.t["compliance"])
            assert status == 200, body
        iss = cls.t["issuer"]
        sym = "D" + secrets.token_hex(2).upper()
        status, draft = _call("POST", "/assets/drafts", {"title": "Căn hộ định giá", "subtype": "apartment", "location": "Q7, TP.HCM", "symbol": sym}, iss)
        assert status == 200, draft
        status, tok = _call("POST", f"/assets/{draft['id']}/tokenize", token=iss)
        assert status == 200, tok
        cls.aid = draft["id"]
        cls.token = tok["token_address"]
        mint_legacy(cls.token, cls.acc["issuer"]["address"], 1000 * TOKEN)
        status, body = legacy_transfer(cls.token, LAB_DEFAULTS["issuer_private_key"], cls.acc["investorA"]["address"], 600 * TOKEN)
        assert status == 200, body
        _, ap = _call("GET", "/valuation/appraisers", token=iss)
        cls.lab = ap["lab"]

    # ------------------------------------------------------------ helpers

    def _tick(self, seconds=1, blocks=1):
        if self.anvil:
            status, body = _call("POST", "/governance/lab/advance", {"blocks": blocks, "seconds": seconds}, self.t["admin"])
            self.assertEqual(status, 200, body)
        else:
            time.sleep(seconds + 2)
            target = self.w3.eth.block_number + max(blocks, 1)
            while self.w3.eth.block_number < target:
                time.sleep(1)

    def _estimate(self):
        status, ai = _call("POST", "/valuation/estimate", {"asset_id": self.aid, "inputs": APT}, self.t["issuer"])
        self.assertEqual(status, 200, ai)
        return ai

    def _lab_sign(self, idx, value, ai, valid_days=90, expect=200):
        status, body = _call("POST", "/valuation/appraisals/sign", {"asset_id": self.aid, "ai_valuation_id": ai["id"], "appraiser_index": idx, "value_usdc": str(value), "valid_days": valid_days, "note": "test"}, self.t["admin"])
        self.assertEqual(status, expect, body)
        return body

    def _relay(self, who="investorA", expect=200, ids=None):
        status, body = _call("POST", f"/valuation/assets/{self.aid}/relay", {"appraisal_ids": ids} if ids else {}, self.t[who])
        self.assertEqual(status, expect, body)
        return body

    # ------------------------------------------------------------ tests

    def test_1_ai_estimate_is_stored_with_model_hash(self):
        _, card = _call("GET", "/valuation/model", token=self.t["investorA"])
        self.assertFalse(card["data"]["synthetic"])
        ai = self._estimate()
        self.assertTrue(int(ai["low_usdc"]) < int(ai["estimate_usdc"]) < int(ai["high_usdc"]))
        self.assertEqual(ai["model_hash"], card["model_hash"])
        self.assertTrue(ai["contributions"])
        _, detail = _call("GET", f"/valuation/assets/{self.aid}", token=self.t["investorB"])
        self.assertEqual(detail["ai_valuations"][0]["id"], ai["id"])
        self.assertIsNone(detail["onchain"])
        status, body = _call("POST", "/valuation/estimate", {"asset_id": self.aid, "inputs": APT | {"district": "Quận 99"}}, self.t["issuer"])
        self.assertEqual(status, 422, body)
        type(self).ai = ai

    def test_2_lab_signed_appraisal_relayed_by_anyone_and_replay_refused(self):
        ai = self.ai
        value = int(ai["estimate_usdc"]) * 105 // 100
        signed = self._lab_sign(0, value, ai)
        self.assertEqual(signed["appraisal"]["status"], "pending")
        self.assertEqual(signed["typed_data"]["domain"]["name"], "ValuationOracle")
        res = self._relay("investorA")  # an investor relays: the oracle only checks the signature
        self.assertEqual(res["onchain"]["value_usdc"], str(value))
        self.assertFalse(res["onchain"]["flagged"])
        self.assertTrue(res["onchain"]["fresh"])
        self.assertGreater(res["gas_used"], 0)
        self._relay("investorA", expect=409)  # nothing pending any more
        # replay straight on the contract with the stored signature
        from app.services.valuation import oracle as O
        from app.models.db import Appraisal, SessionLocal
        from web3 import Web3

        db = SessionLocal()
        row = db.get(Appraisal, signed["appraisal"]["id"])
        o = O.oracle()
        with self.assertRaises(Exception) as ctx:
            o.functions.submitAppraisals([tuple(O.message(row).values())], [bytes.fromhex(row.signature[2:])]).call({"from": Web3.to_checksum_address(self.acc["investorB"]["address"])})
        db.close()
        self.assertIn(Web3.keccak(text="NonceAlreadyUsed(address,uint256)")[:4].hex().removeprefix("0x"), str(ctx.exception).lower())
        _, detail = _call("GET", f"/valuation/assets/{self.aid}", token=self.t["investorB"])
        self.assertEqual(detail["history"][0]["signed_by"][0]["appraiser"], self.lab[0]["address"])

    def test_3_external_wallet_flow_and_wrong_signer(self):
        self._tick()
        ai = self.ai
        from app.core.config import get_settings
        from eth_account.messages import encode_typed_data

        key2 = get_settings().appraiser_private_keys.split(",")[1].strip()
        status, prep = _call("POST", "/valuation/appraisals/prepare", {"asset_id": self.aid, "ai_valuation_id": ai["id"], "appraiser": self.lab[1]["address"], "value_usdc": ai["estimate_usdc"], "valid_days": 30}, self.t["issuer"])
        self.assertEqual(status, 200, prep)
        td = prep["typed_data"]
        td_int = {**td, "message": {k: (int(v) if k in ("valueUSDC", "aiEstimateUSDC", "aiLowUSDC", "aiHighUSDC", "issuedAt", "validUntil", "nonce") else v) for k, v in td["message"].items()}}
        bad = Account.sign_message(encode_typed_data(full_message=td_int), private_key=Account.create().key).signature.hex()
        status, body = _call("POST", f"/valuation/appraisals/{prep['appraisal']['id']}/signature", {"signature": "0x" + bad.removeprefix("0x")}, self.t["issuer"])
        self.assertEqual(status, 400, body)
        good = Account.sign_message(encode_typed_data(full_message=td_int), private_key=key2).signature.hex()
        status, body = _call("POST", f"/valuation/appraisals/{prep['appraisal']['id']}/signature", {"signature": "0x" + good.removeprefix("0x")}, self.t["issuer"])
        self.assertEqual(status, 200, body)
        res = self._relay("issuer")
        self.assertEqual(res["onchain"]["value_usdc"], ai["estimate_usdc"])
        self.assertEqual(res["onchain"]["count"], 2)

    def test_4_governance_sale_needs_fresh_unflagged_appraisal(self):
        if not self.anvil:
            self.skipTest("needs Anvil time travel for the voting period")
        iss, a = self.t["issuer"], self.t["investorA"]
        status, ga = _call("POST", f"/governance/assets/{self.aid}/enable", token=iss)
        self.assertEqual(status, 200, ga)
        status, p = _call("POST", "/governance/proposals", {"asset_id": self.aid, "title": "Rao bán căn hộ", "actions": [{"type": "set_status", "status": "ForSale", "note": "Theo giá thẩm định"}]}, a)
        self.assertEqual(status, 200, p)
        self.assertEqual(p["actions"][0]["type"], "require_fresh_appraisal")
        self.assertEqual(p["actions"][1]["type"], "set_status")
        pid = p["id"]
        self._tick(blocks=2)
        status, body = _call("POST", f"/governance/proposals/{pid}/vote", {"support": "for"}, a)
        self.assertEqual(status, 200, body)
        self._tick(blocks=25)
        status, body = _call("POST", f"/governance/proposals/{pid}/queue", token=a)
        self.assertEqual(status, 200, body)
        # a single appraiser far above the AI range -> flagged -> the sale cannot execute
        self._tick(seconds=ga["timelock_delay_seconds"] + 2)
        ai = self.ai
        self._lab_sign(0, int(ai["high_usdc"]) * 2, ai)
        res = self._relay("issuer")
        self.assertTrue(res["onchain"]["flagged"])
        status, body = _call("POST", f"/governance/proposals/{pid}/execute", token=a)
        self.assertEqual(status, 409, body)  # unmet sale precondition (changed from 400 in #62)
        self.assertIn("gắn cờ", body["detail"])
        # second opinion: two appraisers agree -> unflagged -> execute goes through
        self._tick()
        v = int(ai["high_usdc"]) * 2
        self._lab_sign(0, v, ai)
        self._lab_sign(1, v * 104 // 100, ai)
        res = self._relay("investorB")
        self.assertEqual(res["appraisers"], 2)
        self.assertFalse(res["onchain"]["flagged"])
        status, body = _call("POST", f"/governance/proposals/{pid}/execute", token=a)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["asset"]["property_status"], "ForSale")

    def test_5_primary_sale_price_gate(self):
        _, detail = _call("GET", f"/valuation/assets/{self.aid}", token=self.t["issuer"])
        on = detail["onchain"]
        if on is None or on["flagged"]:
            self.skipTest("needs an unflagged appraisal from the earlier steps")
        per_token = int(on["value_usdc"]) * TOKEN // (1000 * TOKEN)
        status, chk = _call("GET", f"/valuation/assets/{self.aid}/price-check?price_per_token={per_token * 2}", token=self.t["issuer"])
        self.assertEqual((status, chk["level"]), (200, "outside"), chk)
        status, body = _call("POST", "/sales", {"asset_id": self.aid, "amount": str(100 * TOKEN), "price_per_token": str(per_token * 2)}, self.t["issuer"])
        self.assertEqual(status, 400, body)
        self.assertIn("thẩm định", body["detail"])
        status, body = _call("POST", "/sales", {"asset_id": self.aid, "amount": str(100 * TOKEN), "price_per_token": str(per_token)}, self.t["issuer"])
        # inside the band the valuation gate lets it through (the deed-signature gate may still answer)
        self.assertNotIn("giá thẩm định", str(body.get("detail", "")))

    def test_6_multisig_suspends_appraiser_immediately(self):
        _, ov = _call("GET", "/governance/overview", token=self.t["admin"])
        if not ov.get("available"):
            self.skipTest("governance not deployed")
        self._tick()
        ai = self._estimate()
        signed = self._lab_sign(1, ai["estimate_usdc"], ai)  # signed before the suspension
        adm = self.t["admin"]
        status, tx = _call("POST", "/governance/multisig/transactions", {"action": "suspend_appraiser", "appraiser": self.lab[1]["address"], "note": "test"}, adm)
        self.assertEqual(status, 200, tx)
        status, body = _call("POST", f"/governance/multisig/transactions/{tx['id']}/confirm", {"signer": "board1"}, adm)
        self.assertEqual(status, 200, body)
        status, body = _call("POST", f"/governance/multisig/transactions/{tx['id']}/execute", token=adm)
        self.assertEqual(status, 200, body)
        _, reg = _call("GET", "/valuation/appraisers", token=adm)
        row = next(r for r in reg["appraisers"] if r["address"] == self.lab[1]["address"])
        self.assertEqual(row["status"], "suspended")
        self._lab_sign(1, ai["estimate_usdc"], ai, expect=409)  # cannot sign any more
        body = self._relay("issuer", expect=400, ids=[signed["appraisal"]["id"]])
        self.assertIn("thẩm định viên", body["detail"])
        # restore for later runs (admin path while the admin wallet still holds the oracle admin role)
        status, body = _call("POST", "/valuation/appraisers", {"address": self.lab[1]["address"], "license_id": "LAB-TDV-002"}, adm)
        self.assertIn(status, (200, 409), body)

    def test_7_expired_appraisal_is_not_relayed(self):
        if not self.anvil:
            self.skipTest("needs Anvil time travel")
        self._tick()
        ai = self._estimate()
        signed = self._lab_sign(0, ai["estimate_usdc"], ai, valid_days=1)
        self._tick(seconds=2 * 86400)
        self._relay("issuer", expect=409, ids=[signed["appraisal"]["id"]])
        _, detail = _call("GET", f"/valuation/assets/{self.aid}", token=self.t["issuer"])
        row = next(r for r in detail["appraisals"] if r["id"] == signed["appraisal"]["id"])
        self.assertEqual(row["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
