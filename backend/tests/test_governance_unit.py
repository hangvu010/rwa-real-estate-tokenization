"""Holder governance + admin multisig, without a chain.

- every custom error the new contracts can raise has a Vietnamese message (selector match);
- role separation at the API (403 before any RPC call);
- proposal actions encode to the exact calldata the contracts expect, and decode back;
- the EIP-712 Confirm message the backend signs for a board member follows the spec byte for byte
  (the live test also compares it with AdminMultisig.confirmDigest on-chain).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from eth_abi import encode
from eth_account import Account
from eth_account.messages import encode_typed_data
from fastapi.testclient import TestClient
from web3 import Web3

from app.api.governance import confirm_typed_data
from app.main import app
from app.services import governance as gov
from app.services.auth import get_current_user
from app.services.chain import REVERT_MESSAGES, REVERT_SELECTORS

ABI_DIR = Path(__file__).resolve().parents[2] / "contracts" / "abi"


def _errors(name: str) -> set[str]:
    abi = json.loads((ABI_DIR / f"{name}.json").read_text())
    return {
        f"{e['name']}({','.join(i['type'] for i in e['inputs'])})" for e in abi if e.get("type") == "error"
    }


class RevertMessages(unittest.TestCase):
    def test_new_contract_errors_have_vietnamese_messages(self):
        own = (
            _errors("AdminMultisig")
            | {e for e in _errors("AssetGovernanceFactory") if not e.startswith("AccessControl")}
            | {"VoterNotVerified(address)", "VoterFrozen(address)", "NoVotingPower(address,uint256)"}
            | {"NotGovernance(address)", "NotRevocableByGuardian(bytes32)"}
        )
        own -= {"ECDSAInvalidSignature()", "ECDSAInvalidSignatureLength(uint256)", "ECDSAInvalidSignatureS(bytes32)",
                "ReentrancyGuardReentrantCall()", "InvalidShortString()", "StringTooLong(string)",
                "OnlySelf()", "UnknownTransaction(uint256)", "NotConfirmed(uint256,address)",
                "InvalidOwner(address)", "InvalidThreshold(uint256,uint256)", "InvalidConfig()",
                "RoleConflict(address,bytes32)"}
        missing = sorted(sig for sig in own if sig not in REVERT_MESSAGES)
        self.assertEqual(missing, [])

    def test_governor_errors_users_hit_are_mapped(self):
        governor = _errors("AssetGovernor")
        for sig in ("GovernorAlreadyCastVote(address)", "GovernorInsufficientProposerVotes(address,uint256,uint256)",
                    "GovernorUnexpectedProposalState(uint256,uint8,bytes32)", "VoterNotVerified(address)",
                    "VoterFrozen(address)", "NoVotingPower(address,uint256)"):
            self.assertIn(sig, governor)
            selector = "0x" + Web3.keccak(text=sig)[:4].hex().removeprefix("0x")
            self.assertIn(selector, REVERT_SELECTORS)


ADMIN_ONLY = [
    ("POST", "/governance/admin/handover", None),
    ("POST", "/governance/multisig/transactions", {"action": "pause", "asset_id": 1}),
    ("POST", "/governance/multisig/transactions/1/confirm", {"signer": "board1"}),
    ("POST", "/governance/multisig/transactions/1/execute", None),
    ("POST", "/governance/multisig/transactions/1/timelock-execute", None),
]
HOLDERS_ONLY = [
    ("POST", "/governance/proposals", {"asset_id": 1, "title": "Sửa thang máy", "actions": [{"type": "set_status", "status": "UnderRenovation"}]}),
    ("POST", "/governance/proposals/1/vote", {"support": "for"}),
]


class ApiRoles(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def _as(self, role):
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=99, role_label=role, address="0x" + "22" * 20, username=role, display_name=role
        )

    def _refused(self, role, routes):
        self._as(role)
        for method, path, body in routes:
            with self.subTest(role=role, route=f"{method} {path}"):
                self.assertEqual(self.client.request(method, path, json=body).status_code, 403)

    def test_only_admin_drives_the_multisig_and_handover(self):
        for role in ("investor", "issuer", "compliance"):
            self._refused(role, ADMIN_ONLY)

    def test_only_holders_and_issuer_propose_or_vote(self):
        for role in ("admin", "compliance"):
            self._refused(role, HOLDERS_ONLY)

    def test_only_issuer_or_admin_enable_and_only_issuer_funds(self):
        self._refused("investor", [("POST", "/governance/assets/1/enable", None)])
        self._refused("compliance", [("POST", "/governance/assets/1/enable", None)])
        for role in ("investor", "admin", "compliance"):
            self._refused(role, [("POST", "/governance/assets/1/treasury", {"amount": "1"})])

    def test_bad_vote_choice_is_rejected_before_chain(self):
        self._as("investor")
        res = self.client.post("/governance/proposals/1/vote", json={"support": "maybe"})
        self.assertEqual(res.status_code, 422)


def _offline(name: str, address: str):
    abi = json.loads((ABI_DIR / f"{name}.json").read_text())
    return Web3().eth.contract(address=Web3.to_checksum_address(address), abi=abi)


USDC_ADDR = "0x" + "aa" * 20
RECORD_ADDR = "0x" + "bb" * 20
GOVERNOR_ADDR = "0x" + "cc" * 20


class ProposalActions(unittest.TestCase):
    def setUp(self):
        self.ga = SimpleNamespace(
            record_address=Web3.to_checksum_address(RECORD_ADDR), governor_address=Web3.to_checksum_address(GOVERNOR_ADDR)
        )
        names = {RECORD_ADDR: "PropertyRecord", GOVERNOR_ADDR: "AssetGovernor"}
        self.patches = [
            mock.patch.object(gov, "_usdc", lambda: _offline("MockUSDC", USDC_ADDR)),
            mock.patch.object(gov, "at", lambda name, addr: _offline(name, addr)),
            mock.patch.object(gov, "governor_of", lambda ga: _offline("AssetGovernor", ga.governor_address)),
        ]
        for p in self.patches:
            p.start()
        self.names = names

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_repair_proposal_encodes_exact_calldata(self):
        contractor = "0x" + "12" * 20
        targets, values, calldatas, summary = gov.build_actions(
            self.ga,
            [
                {"type": "treasury_payout", "recipient": contractor, "amount": "1500000000"},
                {"type": "set_status", "status": "UnderRenovation", "note": "Thay thang máy"},
            ],
        )
        self.assertEqual(targets, [Web3.to_checksum_address(USDC_ADDR), Web3.to_checksum_address(RECORD_ADDR)])
        self.assertEqual(values, [0, 0])
        transfer = Web3.keccak(text="transfer(address,uint256)")[:4] + encode(["address", "uint256"], [contractor, 1_500_000_000])
        self.assertEqual(calldatas[0], transfer)
        set_status = Web3.keccak(text="setStatus(uint8,string)")[:4] + encode(["uint8", "string"], [2, "Thay thang máy"])
        self.assertEqual(calldatas[1], set_status)
        self.assertEqual(summary[0]["amount"], "1500000000")

        decoded = gov.decode_actions(self.ga, targets, ["0x" + c.hex() for c in calldatas])
        self.assertEqual(decoded[0], {"type": "treasury_payout", "recipient": Web3.to_checksum_address(contractor), "amount": "1500000000"})
        self.assertEqual(decoded[1]["status"], "UnderRenovation")

    def test_invalid_actions_refused(self):
        for bad, msg in (
            ([], "ít nhất"),
            ([{"type": "set_status", "status": "Demolished"}], "Trạng thái"),
            ([{"type": "treasury_payout", "recipient": "0x" + "12" * 20, "amount": "0"}], "lớn hơn 0"),
            ([{"type": "record_decision", "document_hash": "0x1234"}], "64 ký tự hex"),
            ([{"type": "selfdestruct"}], "không được hỗ trợ"),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(gov.GovernanceError) as ctx:
                    gov.build_actions(self.ga, bad)
                self.assertIn(msg, str(ctx.exception))

    def test_manager_and_decision_actions(self):
        h = "ab" * 32
        _, _, calldatas, summary = gov.build_actions(
            self.ga,
            [
                {"type": "set_manager", "manager": "0x" + "34" * 20, "name": "Savills VN", "note": "Đổi đơn vị quản lý"},
                {"type": "record_decision", "document_hash": h, "note": "Biên bản họp"},
            ],
        )
        self.assertEqual(calldatas[1][:4], Web3.keccak(text="recordDecision(bytes32,string)")[:4])
        self.assertEqual(summary[1]["document_hash"], "0x" + h)


class Eip712Confirm(unittest.TestCase):
    def test_digest_matches_manual_eip712(self):
        ms = Web3.to_checksum_address("0x" + "5a" * 20)
        to = Web3.to_checksum_address("0x" + "6b" * 20)
        data = bytes.fromhex("8456cb59")  # pause()
        typed = confirm_typed_data(ms, 31337, 7, to, 0, data)
        signable = encode_typed_data(full_message=typed)
        digest = Web3.keccak(b"\x19" + signable.version + signable.header + signable.body)

        domain_type = Web3.keccak(text="EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)")
        domain = Web3.keccak(encode(["bytes32", "bytes32", "bytes32", "uint256", "address"],
                                    [domain_type, Web3.keccak(text="AdminMultisig"), Web3.keccak(text="1"), 31337, ms]))
        type_hash = Web3.keccak(text="Confirm(uint256 txId,address to,uint256 value,bytes32 dataHash)")
        struct = Web3.keccak(encode(["bytes32", "uint256", "address", "uint256", "bytes32"], [type_hash, 7, to, 0, Web3.keccak(data)]))
        self.assertEqual(digest, Web3.keccak(b"\x19\x01" + domain + struct))

        # Replay protection lives in the message: another txId, chain or contract = another digest.
        for other in (confirm_typed_data(ms, 31337, 8, to, 0, data), confirm_typed_data(ms, 2026, 7, to, 0, data),
                      confirm_typed_data(to, 31337, 7, to, 0, data)):
            s2 = encode_typed_data(full_message=other)
            self.assertNotEqual(Web3.keccak(b"\x19" + s2.version + s2.header + s2.body), digest)

    def test_board_keys_are_the_deployed_owners(self):
        addrs = [Account.from_key(k).address for k in gov.board_keys()]
        self.assertEqual(addrs, ["0xBcd4042DE499D14e55001CcbB24a551F3b954096", "0x71bE63f3384f5fb98995898A86B02Fb2426c5788"])


class Migration0008(unittest.TestCase):
    def test_upgrade_and_downgrade_on_a_scratch_db(self):
        import os
        import subprocess
        import sys
        import tempfile

        import sqlalchemy as sa

        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            url = f"sqlite:///{d}/m.db"
            env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(backend)}
            run = lambda *a: subprocess.run([sys.executable, "-m", "alembic", *a], cwd=backend, env=env, check=True, capture_output=True)  # noqa: E731
            run("upgrade", "head")
            names = set(sa.inspect(sa.create_engine(url)).get_table_names())
            self.assertTrue({"governance_assets", "governance_proposals", "governance_votes", "multisig_transactions"} <= names)
            run("downgrade", "0007")
            names = set(sa.inspect(sa.create_engine(url)).get_table_names())
            self.assertFalse(names & {"governance_assets", "governance_proposals", "governance_votes", "multisig_transactions"})


class WrappedRevert(unittest.TestCase):
    def test_multisig_call_failed_names_the_inner_error(self):
        from app.services.chain import friendly_revert

        inner = Web3.keccak(text="AccessControlUnauthorizedAccount(address,bytes32)")[:4] + bytes(64)
        data = Web3.keccak(text="CallFailed(uint256,bytes)")[:4] + encode(["uint256", "bytes"], [3, inner])
        text = friendly_revert(f"execution reverted: custom error 0x{data.hex()}")
        self.assertIn("Thao tác trong yêu cầu quản trị không thể thực hiện", text)
        self.assertIn("không có quyền", text)
