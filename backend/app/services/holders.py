"""Holder snapshot of an AssetToken from its Transfer events (no off-chain list needed)."""

from __future__ import annotations

from web3 import Web3

ZERO = "0x0000000000000000000000000000000000000000"


def holders_at(token, block: int) -> dict[str, int]:
    """Every address that ever received the token -> balanceOf at `block` (only > 0)."""
    seen: set[str] = set()
    for ev in token.events.Transfer().get_logs(from_block=0, to_block=block):
        to = ev["args"]["to"]
        if to != ZERO:
            seen.add(Web3.to_checksum_address(to))
    out: dict[str, int] = {}
    for addr in sorted(seen):
        bal = int(token.functions.balanceOf(addr).call(block_identifier=block))
        if bal > 0:
            out[addr] = bal
    return out
