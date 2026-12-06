"""Read-only view of the lab chain for the "Mạng" panel: block height, last block time, peers,
the QBFT validator set (from the block headers), who proposed recent blocks, and, on Besu,
the state of every lab node (validator1..5) so the fault-tolerance demo is visible in the UI.

Plain JSON-RPC over urllib with short timeouts: a stopped node must answer "down" in about a
second instead of holding the API worker (web3's provider retries)."""

from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

from app.core.config import ROOT, get_settings
from app.services.chain import rpc_url

NODES_DIR = ROOT / "besu" / "nodes"
GENESIS = ROOT / "besu" / "genesis.json"
RECENT_BLOCKS = 8
METRICS_WINDOW = 100


class RpcFailure(Exception):
    pass


def _rpc(url: str, method: str, params: list | None = None, timeout: float = 1.5):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode()
    req = urllib.request.Request(url, body, {"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except Exception as exc:  # noqa: BLE001 - connection refused, timeout, bad JSON
        raise RpcFailure(str(exc)) from exc
    if "error" in data:
        raise RpcFailure(str(data["error"].get("message", data["error"])))
    return data.get("result")


def bft_numbers(n: int) -> dict:
    """QBFT with n validators tolerates f = floor((n-1)/3) faulty nodes and needs
    quorum = ceil(2n/3) commit seals per block."""
    if n <= 0:
        return {"n": 0, "f": 0, "quorum": 0}
    return {"n": n, "f": (n - 1) // 3, "quorum": -(-2 * n // 3)}


def _node_names() -> dict[str, str]:
    names: dict[str, str] = {}
    for f in sorted(NODES_DIR.glob("validator*/address")):
        try:
            names[f.read_text().strip().lower()] = f.parent.name
        except OSError:
            continue
    return names


def _block_period() -> int | None:
    try:
        return int(json.loads(GENESIS.read_text())["config"]["qbft"]["blockperiodseconds"])
    except Exception:  # noqa: BLE001
        return None


def _hex(v) -> int:
    return int(v, 16) if isinstance(v, str) else int(v or 0)


def network_status(now: float | None = None) -> dict:
    s = get_settings()
    now = time.time() if now is None else now
    url = rpc_url()
    names = _node_names()
    out: dict = {
        "chain": s.chain,
        "rpc_url": url,
        "connected": False,
        "chain_id": None,
        "block_number": None,
        "last_block_time": None,
        "last_block_age_s": None,
        "peer_count": None,
        "block_period_s": _block_period() if s.chain == "besu" else None,
        "consensus": None,
        "validators": [],
        "bft": bft_numbers(0),
        "nodes": [],
        "recent_blocks": [],
        "status": "offline",
        "checked_at": now,
    }
    try:
        out["chain_id"] = _hex(_rpc(url, "eth_chainId"))
        head = _rpc(url, "eth_getBlockByNumber", ["latest", False])
    except RpcFailure as exc:
        out["error"] = str(exc)
        return out
    out["connected"] = True
    number = _hex(head["number"])
    out["block_number"] = number
    out["last_block_time"] = _hex(head["timestamp"])
    out["last_block_age_s"] = max(0, round(now - out["last_block_time"], 1))
    try:
        out["peer_count"] = _hex(_rpc(url, "net_peerCount"))
    except RpcFailure:
        pass

    # Validator set straight from the QBFT block headers (Anvil has no such method).
    proposed: dict[str, dict] = {}
    try:
        validators = [a.lower() for a in _rpc(url, "qbft_getValidatorsByBlockNumber", ["latest"]) or []]
        out["consensus"] = "QBFT"
    except RpcFailure:
        validators = []
        out["consensus"] = "Anvil (1 node, automine)" if s.chain == "anvil" else None
    if validators:
        try:
            start = max(0, number - METRICS_WINDOW + 1)
            for m in _rpc(url, "qbft_getSignerMetrics", [hex(start), "latest"]) or []:
                proposed[m["address"].lower()] = {
                    "proposed": _hex(m.get("proposedBlockCount")),
                    "last_proposed_block": _hex(m.get("lastProposedBlockNumber")),
                }
        except RpcFailure:
            pass

    # Each lab node (Besu only): up/down, its own height and peers.
    nodes = []
    if s.chain == "besu":
        for i, node_url in enumerate(u.strip() for u in s.besu_node_rpc_urls.split(",") if u.strip()):
            name = f"validator{i + 1}"
            addr_file = NODES_DIR / name / "address"
            address = addr_file.read_text().strip().lower() if addr_file.exists() else None
            node = {"name": name, "rpc_url": node_url, "address": address, "up": False,
                    "block_number": None, "peer_count": None,
                    "is_validator": bool(address and address in validators)}
            try:
                node["block_number"] = _hex(_rpc(node_url, "eth_blockNumber", timeout=1.0))
                node["up"] = True
                node["peer_count"] = _hex(_rpc(node_url, "net_peerCount", timeout=1.0))
            except RpcFailure:
                pass
            # validator5 is optional: list it only while it runs or is in the validator set.
            if name == "validator5" and not node["up"] and not node["is_validator"]:
                continue
            nodes.append(node)
    out["nodes"] = nodes
    up_by_addr = {n["address"]: n["up"] for n in nodes if n["address"]}

    out["validators"] = [
        {
            "address": a,
            "name": names.get(a),
            "up": up_by_addr.get(a),
            **proposed.get(a, {"proposed": 0, "last_proposed_block": None}),
        }
        for a in validators
    ]
    bft = bft_numbers(len(validators))
    if validators and nodes:
        alive = sum(1 for v in out["validators"] if v["up"])
        bft["alive"] = alive
        bft["spare"] = alive - bft["quorum"]  # how many more validators may fail before the chain halts
    out["bft"] = bft

    for b in range(number, max(-1, number - RECENT_BLOCKS), -1):
        try:
            blk = head if b == number else _rpc(url, "eth_getBlockByNumber", [hex(b), False])
        except RpcFailure:
            break
        miner = (blk.get("miner") or "").lower()
        out["recent_blocks"].append({
            "number": _hex(blk["number"]),
            "timestamp": _hex(blk["timestamp"]),
            "tx_count": len(blk.get("transactions") or []),
            "gas_used": _hex(blk.get("gasUsed")),
            "proposer": miner if validators else None,
            "proposer_name": names.get(miner) if validators else None,
        })

    if not validators:
        out["status"] = "ok"
    else:
        period = out["block_period_s"] or 2
        if "alive" in bft and bft["alive"] < bft["quorum"]:
            out["status"] = "halted"
        elif out["last_block_age_s"] is not None and out["last_block_age_s"] > max(15, 6 * period):
            out["status"] = "halted"
        elif "alive" in bft and bft["alive"] < bft["n"]:
            out["status"] = "degraded"
        else:
            out["status"] = "ok"
    return out
