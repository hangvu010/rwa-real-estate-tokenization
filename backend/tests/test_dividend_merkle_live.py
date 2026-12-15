"""Merkle dividends end to end against a running demo-up lab (skips otherwise).

tokenize -> holders A 300 / B 100 -> preview (snapshot) -> create (fund + root on-chain) ->
A claims through the API -> B claims straight on the contract (like `cast send`) -> the indexer
marks B -> double claim refused -> second distribution nobody claims -> (Anvil only) time travel
past the deadline -> late claim refused -> issuer reclaims.

The backend process running this test must point at the same chain as the API
(CHAIN_RPC_URL / DEPLOYMENTS_PATH), because B's claim is sent from here.
"""

from __future__ import annotations

import secrets
import unittest
from app.core.config import LAB_DEFAULTS
from tests.live_wallet import legacy_transfer
from app.core.config import LAB_DEFAULTS

from tests.test_compliance_rules import TOKEN, USDC, _call
from tests.lab_seed import mint_legacy


class LiveMerkleDividends(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            _, health = _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        try:
            from app.services.chain import get_web3, load_deployments

            cls.w3 = get_web3()
            deps = load_deployments()
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"chain RPC not reachable from the test process: {exc}")
        if not deps.get("DividendDistributor"):
            raise unittest.SkipTest("DividendDistributor not deployed (run make demo-up)")
        _, cfg = _call("GET", "/config")
        if int(cfg.get("chain_id") or 0) != int(cls.w3.eth.chain_id):
            raise unittest.SkipTest("test process and API are on different chains")
        cls.t = {}
        for name in ("compliance", "issuer", "investorA", "investorB"):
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
        sym = "M" + secrets.token_hex(2).upper()
        status, draft = _call("POST", "/assets/drafts", {"title": "Merkle live", "subtype": "apartment", "location": "Q2", "symbol": sym}, iss)
        assert status == 200, draft
        status, tok = _call("POST", f"/assets/{draft['id']}/tokenize", token=iss)
        assert status == 200, tok
        cls.aid = draft["id"]
        cls.tok_addr = tok["token_address"]
        mint_legacy(tok["token_address"], cls.acc["issuer"]["address"], 1000 * TOKEN)
        for name, qty in (("investorA", 300), ("investorB", 100)):
            status, body = legacy_transfer(tok["token_address"], LAB_DEFAULTS["issuer_private_key"], cls.acc[name]["address"], qty * TOKEN)
            assert status == 200, body
        _call("POST", "/usdc/faucet", {"amount": str(10_000 * USDC)}, iss)

    def _usdc(self, name):
        _, me = _call("GET", "/usdc/me", token=self.t[name])
        return int(me["balance"])

    def test_1_create_claim_sync_double_claim(self):
        iss, aid = self.t["issuer"], self.aid
        a_addr, b_addr = self.acc["investorA"]["address"], self.acc["investorB"]["address"]
        status, plan = _call("GET", f"/dividends/merkle/preview?asset_id={aid}&total_amount={1000 * USDC}", token=iss)
        self.assertEqual(status, 200, plan)
        by = {p["address"].lower(): p for p in plan["payouts"]}
        self.assertEqual(by[a_addr.lower()]["amount"], str(750 * USDC))
        self.assertEqual(by[b_addr.lower()]["amount"], str(250 * USDC))
        self.assertEqual(plan["dust"], "0")
        self.assertIn(plan["snapshot_check"], ("events+eth_call", "events"))
        self.assertIn(self.acc["issuer"]["address"].lower(), [x["address"].lower() for x in plan["excluded"]])

        status, dist = _call(
            "POST", "/dividends/merkle",
            {"asset_id": aid, "total_amount": str(1000 * USDC), "period_label": "Q4 merkle", "claim_days": 30}, iss,
        )
        self.assertEqual(status, 200, dist)
        self.assertEqual((dist["mode"], dist["status"]), ("merkle", "open"))
        self.assertEqual(dist["merkle_root"], plan["merkle_root"])
        type(self).dist = dist

        # Transfers after the snapshot do not change the entitlement (snapshot attack).
        status, body = legacy_transfer(self.tok_addr, LAB_DEFAULTS["issuer_private_key"], b_addr, 200 * TOKEN)
        self.assertEqual(status, 200, body)

        _, mine = _call("GET", "/dividends/mine", token=self.t["investorA"])
        item = next(i for i in mine["items"] if i["distribution_id"] == dist["id"])
        self.assertEqual((item["status"], item["claimable"]), ("claimable", str(750 * USDC)))

        before = self._usdc("investorA")
        status, res = _call("POST", f"/dividends/{dist['id']}/claim", token=self.t["investorA"])
        self.assertEqual(status, 200, res)
        self.assertEqual(res["status"], "claimed")
        self.assertEqual(self._usdc("investorA") - before, 750 * USDC)
        status, body = _call("POST", f"/dividends/{dist['id']}/claim", token=self.t["investorA"])
        self.assertEqual(status, 400, body)

        # B claims directly on the contract with the proof from the API (what cast send does).
        from app.services.chain import contract, key_for_address
        from eth_account import Account

        status, pr = _call("GET", f"/dividends/{dist['id']}/proof", token=self.t["investorB"])
        self.assertEqual(status, 200, pr)
        dd = contract("DividendDistributor")
        # Non-custodial lab: the server does not hold investor keys; B signs with its public lab key.
        acct = Account.from_key(key_for_address(b_addr) or LAB_DEFAULTS["investor_b_private_key"])
        fn = dd.functions.claim(pr["distribution_id"], pr["account"], int(pr["amount"]), pr["proof"])
        tx = fn.build_transaction({"from": acct.address, "nonce": self.w3.eth.get_transaction_count(acct.address, "pending"),
                                   "chainId": self.w3.eth.chain_id, "gas": 300_000})
        raw = acct.sign_transaction(tx)
        h = self.w3.eth.send_raw_transaction(getattr(raw, "raw_transaction", None) or raw.rawTransaction)
        rc = self.w3.eth.wait_for_transaction_receipt(h, timeout=120)
        self.assertEqual(rc.status, 1)
        status, body = _call("POST", "/dividends/sync", token=self.t["investorB"])
        self.assertEqual(status, 200, body)
        status, detail = _call("GET", f"/dividends/{dist['id']}", token=iss)
        self.assertEqual(detail["claimed_amount"], str(1000 * USDC))
        self.assertEqual({p["status"] for p in detail["payouts"]}, {"claimed"})

    def test_2_reclaim_after_deadline(self):
        iss, aid = self.t["issuer"], self.aid
        status, dist = _call(
            "POST", "/dividends/merkle",
            {"asset_id": aid, "total_amount": str(10 * USDC), "period_label": "unclaimed", "claim_seconds": 3600}, iss,
        )
        self.assertEqual(status, 200, dist)
        status, body = _call("POST", f"/dividends/{dist['id']}/reclaim", token=iss)
        self.assertEqual(status, 400, body)  # still open
        if int(self.w3.eth.chain_id) != 31337:
            self.skipTest("time travel needs Anvil (evm_increaseTime)")
        self.w3.provider.make_request("evm_increaseTime", [3600 + 300 + 60])
        self.w3.provider.make_request("evm_mine", [])
        status, body = _call("POST", f"/dividends/{dist['id']}/claim", token=self.t["investorA"])
        self.assertEqual(status, 400, body)
        before = self._usdc("issuer")
        status, res = _call("POST", f"/dividends/{dist['id']}/reclaim", token=iss)
        self.assertEqual(status, 200, res)
        self.assertEqual((res["status"], res["reclaimed_amount"]), ("reclaimed", str(10 * USDC)))
        self.assertEqual(self._usdc("issuer") - before, 10 * USDC)
