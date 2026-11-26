"""keccak256 report hash that RiskAnchor stores. Same encoding as documented in the AML doc."""

from __future__ import annotations

import json

from eth_abi import encode
from web3 import Web3


def _b32(hexstr: str) -> bytes:
    h = (hexstr or "").removeprefix("0x")
    raw = bytes.fromhex(h) if h else b""
    if len(raw) > 32:
        raw = raw[:32]
    return raw.rjust(32, b"\x00")


def compute_report_hash(
    *,
    tx_hash: str,
    log_index: int,
    risk_score: float,
    rule_codes: list[str],
    features: dict,
    model_version: str,
    created_at_ts: int,
) -> str:
    rules_hash = Web3.keccak(text=",".join(sorted(rule_codes)))
    feat_canon = json.dumps(features, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    feat_hash = Web3.keccak(text=feat_canon)
    payload = encode(
        ["bytes32", "uint256", "int256", "bytes32", "bytes32", "string", "uint256"],
        [
            _b32(tx_hash),
            int(log_index),
            int(round(float(risk_score) * 100)),
            bytes(rules_hash),
            bytes(feat_hash),
            model_version or "",
            int(created_at_ts),
        ],
    )
    digest = Web3.keccak(payload)
    return "0x" + digest.hex().removeprefix("0x")
