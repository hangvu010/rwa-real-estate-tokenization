"""GET /system/network without a chain: QBFT numbers, node up/down, halted/degraded status,
Anvil fallback, and auth."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from app.main import app
from app.services import network as net
from app.services.auth import get_current_user

V = [
    "0x474b2d587bfa42539d6140c34f63631c72993dda",
    "0x4eb8964087774239b93f41ed59ac71f4398e0555",
    "0xbf98b1347dc997831e740d21d80910043625f34f",
    "0xea34512ea7c3fe120694a597c9ea9da0caf1c5f3",
]
NOW = 1_800_000_000
MAIN = "http://main"


def fake_chain(height=100, age=1, down=(), validators=V, qbft=True):
    """RPC double: MAIN answers like Besu validator1; node URLs 8546..8550 answer unless listed in down."""

    def rpc(url, method, params=None, timeout=1.5):
        if url != MAIN:
            port = int(url.rsplit(":", 1)[1])
            idx = port - 8545  # 8546 -> validator1
            if idx in down or idx == 5:
                raise net.RpcFailure("connection refused")
            if method == "eth_blockNumber":
                return hex(height)
            if method == "net_peerCount":
                return "0x3"
        if method == "eth_chainId":
            return hex(2026)
        if method == "eth_getBlockByNumber":
            n = height if params[0] == "latest" else int(params[0], 16)
            return {"number": hex(n), "timestamp": hex(NOW - age - (height - n) * 2),
                    "transactions": ["0x1"] if n % 2 else [], "gasUsed": "0x5208",
                    "miner": validators[n % len(validators)] if validators else "0x" + "0" * 40}
        if method == "net_peerCount":
            return "0x3"
        if method == "qbft_getValidatorsByBlockNumber":
            if not qbft:
                raise net.RpcFailure("Method not found")
            return validators
        if method == "qbft_getSignerMetrics":
            return [{"address": a, "proposedBlockCount": "0x19", "lastProposedBlockNumber": hex(height - i)}
                    for i, a in enumerate(validators)]
        raise net.RpcFailure(f"unexpected {method}")

    return rpc


def settings(chain="besu"):
    return SimpleNamespace(
        chain=chain,
        besu_node_rpc_urls=",".join(f"http://127.0.0.1:{p}" for p in range(8546, 8551)),
    )


class BftNumbers(unittest.TestCase):
    def test_qbft_thresholds(self):
        self.assertEqual(net.bft_numbers(4), {"n": 4, "f": 1, "quorum": 3})
        self.assertEqual(net.bft_numbers(5), {"n": 5, "f": 1, "quorum": 4})
        self.assertEqual(net.bft_numbers(7), {"n": 7, "f": 2, "quorum": 5})
        self.assertEqual(net.bft_numbers(1), {"n": 1, "f": 0, "quorum": 1})


class NetworkStatus(unittest.TestCase):
    def run_status(self, chain="besu", **kw):
        with mock.patch.object(net, "_rpc", fake_chain(**kw)), \
             mock.patch.object(net, "get_settings", lambda: settings(chain)), \
             mock.patch.object(net, "rpc_url", lambda: MAIN):
            return net.network_status(now=NOW)

    def test_all_nodes_up(self):
        r = self.run_status()
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["consensus"], "QBFT")
        self.assertEqual(r["block_number"], 100)
        self.assertEqual(r["bft"], {"n": 4, "f": 1, "quorum": 3, "alive": 4, "spare": 1})
        self.assertEqual([n["name"] for n in r["nodes"]], ["validator1", "validator2", "validator3", "validator4"])
        self.assertEqual(r["validators"][0]["name"], "validator1")
        self.assertEqual(r["validators"][0]["proposed"], 25)
        self.assertEqual(len(r["recent_blocks"]), net.RECENT_BLOCKS)
        self.assertEqual(r["recent_blocks"][0]["proposer_name"], "validator1")
        self.assertEqual(r["block_period_s"], 2)

    def test_one_node_down_is_degraded(self):
        r = self.run_status(down=(4,))
        self.assertEqual(r["status"], "degraded")
        self.assertEqual(r["bft"]["alive"], 3)
        self.assertEqual(r["bft"]["spare"], 0)
        self.assertFalse(next(n for n in r["nodes"] if n["name"] == "validator4")["up"])
        self.assertFalse(next(v for v in r["validators"] if v["name"] == "validator4")["up"])

    def test_two_nodes_down_is_halted(self):
        r = self.run_status(down=(3, 4), age=20)
        self.assertEqual(r["status"], "halted")
        self.assertEqual(r["bft"]["spare"], -1)

    def test_old_head_alone_means_halted(self):
        self.assertEqual(self.run_status(age=60)["status"], "halted")

    def test_validator5_listed_only_when_relevant(self):
        r = self.run_status(validators=V + ["0x95ad7e3e644755106206bf835595a848b167fb98"])
        names = [n["name"] for n in r["nodes"]]
        self.assertIn("validator5", names)  # in the validator set although its RPC is down
        self.assertEqual(r["bft"]["quorum"], 4)
        self.assertEqual(r["status"], "degraded")

    def test_anvil_has_no_validators(self):
        r = self.run_status(chain="anvil", qbft=False, validators=[], age=3600)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["validators"], [])
        self.assertEqual(r["nodes"], [])
        self.assertTrue(r["consensus"].startswith("Anvil"))
        self.assertIsNone(r["recent_blocks"][0]["proposer"])

    def test_rpc_down_is_offline(self):
        def dead(*a, **k):
            raise net.RpcFailure("refused")
        with mock.patch.object(net, "_rpc", dead), mock.patch.object(net, "get_settings", lambda: settings()), \
             mock.patch.object(net, "rpc_url", lambda: MAIN):
            r = net.network_status(now=NOW)
        self.assertEqual(r["status"], "offline")
        self.assertFalse(r["connected"])


class Endpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        app.dependency_overrides.clear()

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_requires_login(self):
        self.assertEqual(self.client.get("/system/network").status_code, 401)

    def test_any_role_can_read(self):
        for role in ("admin", "compliance", "issuer", "investor"):
            app.dependency_overrides[get_current_user] = lambda role=role: SimpleNamespace(
                id=1, role_label=role, address="0x" + "11" * 20, username=role, display_name=role)
            with mock.patch("app.api.system.network_status", lambda: {"status": "ok"}):
                res = self.client.get("/system/network")
            self.assertEqual(res.status_code, 200, role)
            self.assertEqual(res.json(), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
