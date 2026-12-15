"""Holder governance end to end against a running demo-up lab (skips otherwise).

New asset -> A 600 / B 300 / issuer keeps 100 unsold -> issuer enables governance and funds the
treasury -> A proposes "pay the contractor 1,500 mUSDC + status UnderRenovation" -> attack cases
(no tokens, unverified, frozen, double vote, tokens moved after the snapshot) -> vote -> queue ->
execute refused before the timelock delay -> (Anvil) time travel -> execute moves the USDC and
the status on-chain. Then the admin multisig: pause needs 2-of-3 (board member signs EIP-712,
the backend relays confirmBySig), a replayed signature is refused.

The ownership handover (admin EOA renounces) is irreversible for the lab, so it only runs with
RWA_LIVE_HANDOVER=1 (scripts/governance-demo.sh does it on a fresh lab).
"""

from __future__ import annotations

import os
import secrets
import unittest
from tests.live_wallet import legacy_transfer
from app.core.config import LAB_DEFAULTS

from tests.test_compliance_rules import TOKEN, USDC, _call
from tests.lab_seed import mint_legacy


class LiveGovernance(unittest.TestCase):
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
        if not deps.get("AssetGovernanceFactory"):
            raise unittest.SkipTest("governance not deployed (run scripts/demo-up.sh)")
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
        _, ov = _call("GET", "/governance/overview", token=cls.t["admin"])
        if ov.get("handover", {}).get("done") and not os.environ.get("RWA_LIVE_HANDOVER"):
            pass  # assets are still creatable after handover; the multisig tests adapt below
        iss = cls.t["issuer"]
        sym = "G" + secrets.token_hex(2).upper()
        status, draft = _call("POST", "/assets/drafts", {"title": "Chung cư biểu quyết", "subtype": "apartment", "location": "Q7", "symbol": sym}, iss)
        assert status == 200, draft
        status, tok = _call("POST", f"/assets/{draft['id']}/tokenize", token=iss)
        assert status == 200, tok
        cls.aid = draft["id"]
        cls.tok_addr = tok["token_address"]
        mint_legacy(tok["token_address"], cls.acc["issuer"]["address"], 1000 * TOKEN)
        for name, qty in (("investorA", 600), ("investorB", 300)):
            status, body = legacy_transfer(tok["token_address"], LAB_DEFAULTS["issuer_private_key"], cls.acc[name]["address"], qty * TOKEN)
            assert status == 200, body
        _call("POST", "/usdc/faucet", {"amount": str(10_000 * USDC)}, iss)
        cls.contractor = "0x" + secrets.token_hex(20)

    def _advance(self, blocks=0, seconds=0):
        if not self.anvil:  # Besu: real time, 2 s blocks
            import time

            if seconds:
                time.sleep(seconds + 2)
            target = self.w3.eth.block_number + max(blocks, 1)
            while self.w3.eth.block_number < target:
                time.sleep(1)
            return {}
        status, body = _call("POST", "/governance/lab/advance", {"blocks": blocks, "seconds": seconds}, self.t["admin"])
        self.assertEqual(status, 200, body)
        return body

    def _usdc_of(self, addr):
        from app.services.chain import contract
        from web3 import Web3

        return int(contract("MockUSDC").functions.balanceOf(Web3.to_checksum_address(addr)).call())

    def test_1_enable_and_fund(self):
        iss, aid = self.t["issuer"], self.aid
        status, ga = _call("POST", f"/governance/assets/{aid}/enable", token=iss)
        self.assertEqual(status, 200, ga)
        for k in ("governor", "timelock", "record"):
            self.assertTrue(ga[k].startswith("0x"), ga)
        self.assertEqual(ga["property_status"], "Active")
        status, again = _call("POST", f"/governance/assets/{aid}/enable", token=iss)
        self.assertEqual((status, again.get("already")), (200, True))  # idempotent, no second governor
        self.assertEqual(again["governor"], ga["governor"])
        status, res = _call("POST", f"/governance/assets/{aid}/treasury", {"amount": str(2000 * USDC)}, iss)
        self.assertEqual(status, 200, res)
        self.assertEqual(self._usdc_of(ga["timelock"]), 2000 * USDC)
        _, assets = _call("GET", "/governance/assets", token=self.t["investorA"])
        row = next(a for a in assets if a["asset_id"] == aid)
        # issuer's 100 unsold tokens do not vote: votable supply = 900
        self.assertEqual(row["votable_supply"], str(900 * TOKEN))
        self.assertEqual(row["my_votes"], str(600 * TOKEN))
        type(self).ga = ga

    def test_2_proposal_attacks_vote_queue_execute(self):
        aid, a, b = self.aid, self.t["investorA"], self.t["investorB"]
        actions = [
            {"type": "treasury_payout", "recipient": self.contractor, "amount": str(1500 * USDC)},
            {"type": "set_status", "status": "UnderRenovation", "note": "Thay thang máy block A"},
        ]
        # admin holds no tokens: refused at the API by role; compliance too
        status, body = _call("POST", "/governance/proposals", {"asset_id": aid, "title": "Thay thang máy", "actions": actions}, self.t["admin"])
        self.assertEqual(status, 403, body)
        status, p = _call("POST", "/governance/proposals", {"asset_id": aid, "title": "Thay thang máy block A", "body": "Báo giá 1.500 mUSDC", "actions": actions}, a)
        self.assertEqual(status, 200, p)
        self.assertEqual(p["state"], "Pending")
        pid = p["id"]
        type(self).pid = pid
        status, body = _call("POST", f"/governance/proposals/{pid}/vote", {"support": "for"}, a)
        self.assertEqual(status, 409, body)  # voting not open yet (votingDelay)

        self._advance(blocks=2)
        # tokens moved after the snapshot: A sends 100 to B, both keep snapshot weights
        status, body = legacy_transfer(self.tok_addr, LAB_DEFAULTS["investor_a_private_key"], self.acc["investorB"]["address"], 100 * TOKEN)
        self.assertEqual(status, 200, body)

        # unverified voter
        cid = self.acc["investorB"]["id"]
        status, body = _call("POST", f"/kyc/unwhitelist/{cid}", token=self.t["compliance"])
        self.assertEqual(status, 200, body)
        status, body = _call("POST", f"/governance/proposals/{pid}/vote", {"support": "against"}, b)
        self.assertEqual(status, 400, body)
        self.assertIn("KYC", body["detail"])
        status, body = _call("POST", f"/kyc/whitelist/{cid}?foreign=false", token=self.t["compliance"])
        self.assertEqual(status, 200, body)
        # frozen voter
        status, body = _call("POST", "/kyc/freeze", {"asset_id": aid, "user_id": cid, "frozen": True, "reason_code": "OTHER", "reason_text": "Live test freeze or unfreeze reason", "basis_doc_sha256": "beac364c8ed8065c8654a45da61400dd92a951bd36bf3c6a7adbaa3688ba89d2"}, self.t["compliance"])
        self.assertEqual(status, 200, body)
        status, body = _call("POST", f"/governance/proposals/{pid}/vote", {"support": "against"}, b)
        self.assertEqual(status, 400, body)
        self.assertIn("đóng băng", body["detail"])
        status, body = _call("POST", "/kyc/freeze", {"asset_id": aid, "user_id": cid, "frozen": False, "reason_code": "OTHER", "reason_text": "Live test freeze or unfreeze reason", "basis_doc_sha256": "beac364c8ed8065c8654a45da61400dd92a951bd36bf3c6a7adbaa3688ba89d2"}, self.t["compliance"])
        self.assertEqual(status, 200, body)

        status, v = _call("POST", f"/governance/proposals/{pid}/vote", {"support": "for", "reason": "Thang máy hỏng 2 lần/tháng"}, a)
        self.assertEqual(status, 200, v)
        self.assertEqual((v["my_votes"], v["my_has_voted"]), (str(600 * TOKEN), True))  # snapshot weight, not today's 500
        status, body = _call("POST", f"/governance/proposals/{pid}/vote", {"support": "against"}, a)
        self.assertEqual(status, 409, body)  # double vote (409 since #62)
        self.assertIn("đã bỏ phiếu", body["detail"])
        status, v = _call("POST", f"/governance/proposals/{pid}/vote", {"support": "against"}, b)
        self.assertEqual(status, 200, v)
        self.assertEqual(v["my_votes"], str(300 * TOKEN))  # not today's 400

        status, body = _call("POST", f"/governance/proposals/{pid}/queue", token=a)
        self.assertEqual(status, 409, body)  # still Active
        _, prop = _call("GET", f"/governance/proposals/{pid}", token=a)
        self.assertEqual((prop["for_votes"], prop["against_votes"]), (str(600 * TOKEN), str(300 * TOKEN)))
        self.assertEqual(prop["quorum"], str(180 * TOKEN))  # 20% of the 900 votable at the snapshot
        self.assertEqual([(x["voter_name"] is not None, x["weight"]) for x in prop["votes"]], [(True, str(600 * TOKEN)), (True, str(300 * TOKEN))])
        self._advance(blocks=prop["blocks_until_end"] + 1)
        status, q = _call("POST", f"/governance/proposals/{pid}/queue", token=self.t["investorB"])
        self.assertEqual(status, 200, q)
        self.assertEqual(q["state"], "Queued")
        status, body = _call("POST", f"/governance/proposals/{pid}/execute", token=a)
        self.assertEqual(status, 409, body)  # timelock delay
        self.assertIn("timelock", body["detail"])
        self._advance(seconds=self.ga["timelock_delay_seconds"] + 5)
        status, ex = _call("POST", f"/governance/proposals/{pid}/execute", token=a)
        self.assertEqual(status, 200, ex)
        self.assertEqual(ex["state"], "Executed")
        self.assertEqual(self._usdc_of(self.contractor), 1500 * USDC)
        self.assertEqual(self._usdc_of(self.ga["timelock"]), 500 * USDC)
        self.assertEqual(ex["asset"]["property_status"], "UnderRenovation")
        status, body = _call("POST", f"/governance/proposals/{pid}/execute", token=a)
        self.assertEqual(status, 409, body)  # no replay

    def test_3_defeated_without_quorum(self):
        if not self.anvil:
            self.skipTest("needs Anvil time travel")
        aid = self.aid
        status, p = _call("POST", "/governance/proposals", {"asset_id": aid, "title": "Bán tài sản giá thấp", "actions": [{"type": "set_status", "status": "ForSale"}]}, self.t["investorB"])
        self.assertEqual(status, 200, p)
        self._advance(blocks=25)  # nobody votes
        _, prop = _call("GET", f"/governance/proposals/{p['id']}", token=self.t["investorB"])
        self.assertEqual(prop["state"], "Defeated")
        status, body = _call("POST", f"/governance/proposals/{p['id']}/queue", token=self.t["investorB"])
        self.assertEqual(status, 409, body)

    def test_4_multisig_pause_needs_two_of_three(self):
        adm, aid = self.t["admin"], self.aid
        status, tx = _call("POST", "/governance/multisig/transactions", {"action": "pause", "asset_id": aid, "note": "nghi lộ khóa issuer"}, adm)
        self.assertEqual(status, 200, tx)
        self.assertEqual(tx["confirmations"], 1)  # submitter (admin) auto-confirms
        status, body = _call("POST", f"/governance/multisig/transactions/{tx['id']}/execute", token=adm)
        self.assertEqual(status, 409, body)  # 1 of 2
        status, c = _call("POST", f"/governance/multisig/transactions/{tx['id']}/confirm", {"signer": "board1"}, adm)
        self.assertEqual(status, 200, c)
        self.assertEqual(c["confirmations"], 2)
        status, body = _call("POST", f"/governance/multisig/transactions/{tx['id']}/confirm", {"signer": "board1"}, adm)
        self.assertEqual(status, 409, body)  # same board member again
        status, ex = _call("POST", f"/governance/multisig/transactions/{tx['id']}/execute", token=adm)
        self.assertEqual(status, 200, ex)
        self.assertTrue(ex["executed"])
        from app.services.chain import asset_token

        _, a = _call("GET", f"/assets/{aid}", token=adm)
        self.assertTrue(asset_token(a["token_address"]).functions.paused().call())
        status, body = _call("POST", f"/governance/multisig/transactions/{tx['id']}/execute", token=adm)
        self.assertEqual(status, 409, body)  # replay
        status, body = _call("POST", f"/admin/assets/{aid}/unpause", token=adm)
        if status == 409:  # after handover: unpause goes through the timelock
            self.assertIn("multisig", body["detail"])
        else:
            self.assertEqual(status, 200, body)

    def test_5_signature_replay_on_chain(self):
        """The digest the backend signs equals AdminMultisig.confirmDigest; a board signature for one
        transaction cannot confirm another one (txId is inside the signed message)."""
        from eth_account import Account
        from eth_account.messages import encode_typed_data
        from web3 import Web3

        from app.api.governance import confirm_typed_data
        from app.services import governance as gov

        adm, aid = self.t["admin"], self.aid
        status, tx1 = _call("POST", "/governance/multisig/transactions", {"action": "pause", "asset_id": aid}, adm)
        self.assertEqual(status, 200, tx1)
        status, tx2 = _call("POST", "/governance/multisig/transactions", {"action": "pause", "asset_id": aid}, adm)
        self.assertEqual(status, 200, tx2)
        ms = gov.multisig()
        txn, _count = ms.functions.getTransaction(tx1["tx_id"]).call()
        typed = confirm_typed_data(ms.address, int(self.w3.eth.chain_id), tx1["tx_id"], txn[0], txn[1], txn[2])
        signable = encode_typed_data(full_message=typed)
        digest = Web3.keccak(b"\x19" + signable.version + signable.header + signable.body)
        self.assertEqual(bytes(ms.functions.confirmDigest(tx1["tx_id"]).call()), bytes(digest))
        board = Account.from_key(gov.board_keys()[1])
        sig = board.sign_message(signable).signature
        with self.assertRaises(Exception) as ctx:
            ms.functions.confirmBySig(tx2["tx_id"], board.address, sig).call({"from": self.acc["admin"]["address"]})
        self.assertIn(Web3.keccak(text="InvalidSignature()")[:4].hex().removeprefix("0x"), str(ctx.exception).lower())
        ms.functions.confirmBySig(tx1["tx_id"], board.address, sig).call({"from": self.acc["admin"]["address"]})  # right tx: ok

    @unittest.skipUnless(os.environ.get("RWA_LIVE_HANDOVER"), "irreversible: set RWA_LIVE_HANDOVER=1 on a throwaway lab")
    def test_9_handover_then_admin_eoa_is_powerless(self):
        adm = self.t["admin"]
        status, res = _call("POST", "/governance/admin/handover", token=adm)
        self.assertEqual(status, 200, res)
        self.assertTrue(res["status"]["done"], res["status"])
        status, body = _call("POST", "/admin/roles/grant", {"user_id": self.acc["investorA"]["id"], "role": "issuer"}, adm)
        self.assertEqual(status, 409, body)
        # grant goes through multisig (2-of-3) + AdminTimelock delay
        status, tx = _call("POST", "/governance/multisig/transactions", {"action": "grant_role", "user_id": self.acc["investorA"]["id"], "role": "issuer"}, adm)
        self.assertEqual(status, 200, tx)
        _call("POST", f"/governance/multisig/transactions/{tx['id']}/confirm", {"signer": "board2"}, adm)
        status, ex = _call("POST", f"/governance/multisig/transactions/{tx['id']}/execute", token=adm)
        self.assertEqual(status, 200, ex)
        status, body = _call("POST", f"/governance/multisig/transactions/{tx['id']}/timelock-execute", token=adm)
        self.assertEqual(status, 409, body)
        if not self.anvil:
            return
        self._advance(seconds=125)
        status, body = _call("POST", f"/governance/multisig/transactions/{tx['id']}/timelock-execute", token=adm)
        self.assertEqual(status, 200, body)
        # emergency revoke is immediate (no timelock)
        status, tx = _call("POST", "/governance/multisig/transactions", {"action": "emergency_revoke", "user_id": self.acc["investorA"]["id"], "role": "issuer"}, adm)
        self.assertEqual(status, 200, tx)
        _call("POST", f"/governance/multisig/transactions/{tx['id']}/confirm", {"signer": "board1"}, adm)
        status, ex = _call("POST", f"/governance/multisig/transactions/{tx['id']}/execute", token=adm)
        self.assertEqual(status, 200, ex)
