"""Merkle dividends, unit part (no chain): tree == OpenZeppelin, allocation adds up to the total,
snapshot replay of Transfer events, claim bookkeeping from indexed events, /dividends/mine."""

from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import dividends as dividends_api
from app.main import app
from app.models.db import Base, ChainEvent, DividendDistribution, DividendPayout, RealEstate, User, get_db
from app.services.auth import get_current_user
from app.services.dividends_merkle import apply_dividend_events, refresh_status
from app.services.holders import SnapshotError, replay_transfers, snapshot_balances
from app.services.merkle import allocate, build_tree, leaf_hash, verify

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
FIXTURE = ROOT / "contracts" / "test" / "fixtures" / "dividend_merkle.json"
ZERO = "0x0000000000000000000000000000000000000000"
A = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
B = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"
C = "0x9965507D1a55bcC2695C58ba16FB37d819B0A4dc"


class MerkleTreeTest(unittest.TestCase):
    def test_matches_openzeppelin_js(self):
        # Same values through @openzeppelin/merkle-tree 1.x StandardMerkleTree.of(..., ["address","uint256"]).
        t = build_tree({A: 1_000_000, B: 2_000_000, C: 3})
        self.assertEqual(t.root, "0x3edeeab1c550b116736cf3a21e155e85120d9620fbe31429fae88b1e490ac95c")
        self.assertEqual(
            t.proof(A),
            [
                "0xa2eb386c2c8dd9dce838a6bddfda3fa3935e06607f8e151886ce5505b69fd49a",
                "0xf66d319e3ec048338d5e17a7a5d63376aaf1b5b4503f6bdc959e36c7568ac284",
            ],
        )

    def test_fixture_used_by_forge_is_reproducible(self):
        # contracts/test/DividendDistributor.t.sol claims with these proofs on the real contract,
        # so Python building == Solidity MerkleProof verification.
        import gen_dividend_fixture

        self.assertEqual(json.loads(FIXTURE.read_text()), json.loads(json.dumps(gen_dividend_fixture.build())))

    def test_every_proof_verifies_and_tampering_fails(self):
        rng = random.Random(7)
        alloc = {"0x" + format(rng.getrandbits(160), "040x"): rng.randint(1, 10**12) for _ in range(37)}
        t = build_tree(alloc)
        for acct, amt in alloc.items():
            proof = t.proof(acct)
            self.assertTrue(verify(proof, t.root, acct, amt))
            self.assertFalse(verify(proof, t.root, acct, amt + 1))
            self.assertLessEqual(len(proof), 6)  # ceil(log2(37))
        other = list(alloc)[1]
        self.assertFalse(verify(t.proof(list(alloc)[0]), t.root, other, alloc[other]))

    def test_single_leaf_root_is_the_leaf(self):
        t = build_tree({A: 5})
        self.assertEqual(t.root, "0x" + leaf_hash(A, 5).hex())
        self.assertEqual(t.proof(A), [])
        self.assertTrue(verify([], t.root, A, 5))

    def test_leaf_is_double_hashed_abi_encode(self):
        from eth_abi import encode
        from web3 import Web3

        inner = Web3.keccak(encode(["address", "uint256"], [A, 7]))
        self.assertEqual(leaf_hash(A, 7), bytes(Web3.keccak(inner)))

    def test_rejects_empty_and_duplicates(self):
        with self.assertRaises(ValueError):
            build_tree({})
        with self.assertRaises(ValueError):
            build_tree([(A, 1), (A.lower(), 2)])

    def test_dump_lists_every_leaf(self):
        t = build_tree({A: 1, B: 2})
        d = t.dump()
        self.assertEqual(d["root"], t.root)
        self.assertEqual({v["value"][0] for v in d["values"]}, {A, B})
        self.assertEqual(d["tree"][0], t.root)


class AllocationTest(unittest.TestCase):
    def test_sum_equals_total_and_close_to_exact_share(self):
        rng = random.Random(42)
        for _ in range(300):
            n = rng.randint(1, 25)
            bal = {f"0x{i:040x}": rng.randint(1, 10**24) for i in range(n)}
            total = rng.randint(0, 10**13)
            out = allocate(total, bal)
            self.assertEqual(sum(out.values()), total)
            supply = sum(bal.values())
            for a, b in bal.items():
                exact = total * b / supply
                self.assertLess(abs(out[a] - exact), 1.0 + 1e-9)

    def test_remainder_goes_to_largest_fraction_deterministically(self):
        self.assertEqual(allocate(100, {"a": 1, "b": 1, "c": 1}), {"a": 34, "b": 33, "c": 33})
        self.assertEqual(allocate(10, {"x": 2, "y": 1}), {"x": 7, "y": 3})  # 6.67 -> 7, 3.33 -> 3
        self.assertEqual(allocate(5, {}), {})
        self.assertEqual(allocate(5, {"a": 0}), {"a": 0})

    def test_fixture_numbers(self):
        f = json.loads(FIXTURE.read_text())
        self.assertEqual(sum(f["amounts"]), f["total"])


class _Fn:
    def __init__(self, value):
        self.value = value

    def call(self, block_identifier=None):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class FakeToken:
    """Just enough of a web3 contract for holders.snapshot_balances."""

    def __init__(self, logs, onchain=None, supply=None, fail=False):
        self._logs = logs
        self._onchain = onchain or {}
        self._supply = supply
        self._fail = fail
        token = self

        class _Transfer:
            def get_logs(self, from_block, to_block):
                return [lg for lg in token._logs if from_block <= lg["blockNumber"] <= to_block]

        self.events = SimpleNamespace(Transfer=lambda: _Transfer())
        self.functions = SimpleNamespace(
            totalSupply=lambda: _Fn(RuntimeError("missing trie node") if fail else self._supply),
            balanceOf=lambda a: _Fn(RuntimeError("missing trie node") if fail else self._onchain.get(a, 0)),
        )


def _log(block, idx, frm, to, value):
    return {"blockNumber": block, "logIndex": idx, "args": {"from": frm, "to": to, "value": value}}


class SnapshotTest(unittest.TestCase):
    LOGS = [
        _log(10, 0, ZERO, A, 1000),  # mint to A
        _log(12, 1, A, B, 300),  # A -> B
        _log(12, 0, ZERO, C, 50),  # same block, lower log index first
        _log(15, 0, B, ZERO, 100),  # burn
        _log(20, 0, A, C, 700),  # after the snapshot block 15
    ]

    def test_replay_mint_transfer_burn(self):
        self.assertEqual(replay_transfers([(ZERO, A, 10), (A, B, 4), (B, ZERO, 1)]), {A: 6, B: 3})
        self.assertEqual(replay_transfers([(ZERO, A, 5), (A, B, 5)]), {B: 5})  # zero balances dropped
        with self.assertRaises(SnapshotError):
            replay_transfers([(A, B, 1)])

    def test_events_cross_checked_with_eth_call(self):
        tok = FakeToken(self.LOGS, onchain={A: 700, B: 200, C: 50}, supply=950)
        bal, check = snapshot_balances(tok, 15)
        self.assertEqual(bal, {A: 700, B: 200, C: 50})
        self.assertEqual(check, "events+eth_call")

    def test_pruned_state_falls_back_to_events(self):
        bal, check = snapshot_balances(FakeToken(self.LOGS, fail=True), 15)
        self.assertEqual(bal, {A: 700, B: 200, C: 50})
        self.assertEqual(check, "events")

    def test_mismatch_refuses(self):
        tok = FakeToken(self.LOGS, onchain={A: 701, B: 200, C: 50}, supply=951)
        with self.assertRaises(SnapshotError):
            snapshot_balances(tok, 15)

    def test_snapshot_ignores_later_blocks(self):
        bal, _ = snapshot_balances(FakeToken(self.LOGS, fail=True), 25)
        self.assertEqual(bal, {C: 750, B: 200})


class BookkeepingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        self.db = self.Session()
        users = [("issuer", "issuer", "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"), ("investorA", "investor", A),
                 ("investorB", "investor", B)]
        self.uid = {}
        for name, role, addr in users:
            u = User(username=name, display_name=name, role_label=role, address=addr, password="lab")
            self.db.add(u)
            self.db.commit()
            self.uid[name] = u.id
        asset = RealEstate(title="Căn hộ", subtype="apartment", location="Q7", symbol="CHQ7",
                           issuer_id=self.uid["issuer"], token_address="0x" + "11" * 20)
        self.db.add(asset)
        self.db.commit()
        tree = build_tree({A: 750, B: 250})
        self.dd = "0x" + "22" * 20
        d = DividendDistribution(
            real_estate_id=asset.id, token_address=asset.token_address, period_label="Q4", total_amount="1000",
            distributed_amount="1000", snapshot_block=9, eligible_supply="400", recipients_count=2,
            status="open", distributed_by=self.uid["issuer"], mode="merkle", onchain_id=3,
            distributor_address=self.dd, merkle_root=tree.root, deadline=2_000_000_000, claimed_amount="0",
            tree_json=json.dumps(tree.dump()),
        )
        self.db.add(d)
        self.db.commit()
        self.dist_id = d.id
        for addr, amt, uid in ((A, 750, self.uid["investorA"]), (B, 250, self.uid["investorB"])):
            self.db.add(DividendPayout(distribution_id=d.id, investor_id=uid, investor_address=addr, balance="1",
                                       share_bps=0, amount=str(amt), status="claimable",
                                       proof_json=json.dumps(tree.proof(addr))))
        self.db.commit()

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)
        self.patch = mock.patch.object(dividends_api, "load_deployments", return_value={})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        app.dependency_overrides.clear()
        self.db.close()
        os.unlink(self.tmp.name)

    def as_user(self, name):
        uid = self.uid[name]

        def _me():
            s = self.Session()
            try:
                return s.get(User, uid)
            finally:
                s.close()

        app.dependency_overrides[get_current_user] = _me

    def _event(self, name, to, amount, onchain_id=3, idx=0, contract=None):
        self.db.add(ChainEvent(chain_id=31337, block_number=20, block_timestamp=1_900_000_000,
                               tx_hash="0x" + f"{idx:064x}", log_index=idx, contract=contract or self.dd,
                               event_name=name, to_addr=to, amount=str(amount),
                               payload=json.dumps({"distributionId": onchain_id}), created_at=datetime.utcnow()))
        self.db.commit()

    def test_mine_shows_claimable_with_proof(self):
        self.as_user("investorA")
        body = self.client.get("/dividends/mine").json()
        self.assertEqual(body["total_claimable"], "750")
        self.assertEqual(body["total_received"], "0")
        item = body["items"][0]
        self.assertEqual((item["mode"], item["status"], item["claimable"]), ("merkle", "claimable", "750"))
        proof = self.client.get(f"/dividends/{self.dist_id}/proof").json()
        self.assertEqual(proof["distribution_id"], 3)
        d = self.db.get(DividendDistribution, self.dist_id)
        self.assertTrue(verify(proof["proof"], d.merkle_root, A, 750))
        # B's proof is not A's business, and A has no row in another distribution.
        self.assertEqual(self.client.get("/dividends/999/proof").status_code, 404)

    def test_claim_events_mark_payouts_once(self):
        self._event("DividendClaimed", A, 750, idx=1)
        self._event("DividendClaimed", A, 750, onchain_id=4, idx=2)  # other on-chain id: ignored
        self._event("DividendClaimed", B, 250, idx=3, contract="0x" + "33" * 20)  # other contract: ignored
        self.assertEqual(apply_dividend_events(self.db), 1)
        self.assertEqual(apply_dividend_events(self.db), 0)  # idempotent
        d = self.db.get(DividendDistribution, self.dist_id)
        self.assertEqual(d.claimed_amount, "750")
        rows = {p.investor_address: p for p in self.db.query(DividendPayout).all()}
        self.assertEqual(rows[A].status, "claimed")
        self.assertEqual(rows[B].status, "claimable")
        self.as_user("investorA")
        body = self.client.get("/dividends/mine").json()
        self.assertEqual((body["total_received"], body["total_claimable"]), ("750", "0"))

    def test_redeployed_distributor_keeps_old_distributions(self):
        """After a DividendDistributor redeploy, old rows still point at (and index) their own contract."""
        from app.services.aml import indexer

        new_dd = "0x" + "44" * 20
        with mock.patch.object(indexer, "load_deployments", return_value={"DividendDistributor": new_dd}):
            addrs = indexer.dividend_distributor_addresses(self.db)
        self.assertEqual([a.lower() for a in addrs], [new_dd, self.dd])
        with mock.patch.object(dividends_api, "contract", side_effect=lambda name, address=None: (name, address)):
            d = self.db.get(DividendDistribution, self.dist_id)
            self.assertEqual(dividends_api._distributor(d), ("DividendDistributor", self.dd))

    def test_reclaim_event_and_deadline_status(self):
        refresh_status(self.db, 2_000_000_001)
        self.assertEqual(self.db.get(DividendDistribution, self.dist_id).status, "closed")
        self._event("DividendReclaimed", "0x70997970C51812dc3A010C7d01b50e0d17dc79C8", 250, idx=4)
        apply_dividend_events(self.db)
        d = self.db.get(DividendDistribution, self.dist_id)
        self.assertEqual((d.status, d.reclaimed_amount), ("reclaimed", "250"))

    def test_tree_endpoint_and_role_gates(self):
        self.as_user("investorB")
        tree = self.client.get(f"/dividends/{self.dist_id}/tree").json()
        self.assertEqual(tree["format"], "standard-v1")
        self.assertEqual(self.client.post(f"/dividends/{self.dist_id}/reclaim").status_code, 403)
        self.assertEqual(self.client.get("/dividends/merkle/preview?asset_id=1&total_amount=5").status_code, 403)
        self.as_user("issuer")
        self.assertEqual(self.client.post(f"/dividends/{self.dist_id}/claim").status_code, 403)
        detail = self.client.get(f"/dividends/{self.dist_id}").json()
        self.assertEqual(detail["mode"], "merkle")
        self.assertEqual(detail["onchain_id"], 3)
        self.assertEqual(len(detail["payouts"]), 2)

    def test_double_claim_is_refused_before_any_tx(self):
        p = self.db.query(DividendPayout).filter(DividendPayout.investor_address == A).one()
        p.status = "claimed"
        self.db.commit()
        self.as_user("investorA")
        r = self.client.post(f"/dividends/{self.dist_id}/claim")
        self.assertEqual(r.status_code, 400)
        self.assertIn("đã nhận", r.json()["detail"])
