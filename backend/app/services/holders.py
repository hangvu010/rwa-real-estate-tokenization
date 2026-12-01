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


# ------------------------------------------------------------------ snapshot for Merkle dividends

LOG_CHUNK = 2_000  # Besu caps eth_getLogs ranges (rpc-max-logs-range); stay well below it.


class SnapshotError(Exception):
    """The two independent ways of reading balances at the snapshot block disagree."""


def replay_transfers(transfers) -> dict[str, int]:
    """Balances after applying (from, to, value) Transfer records in chain order.

    Mint = from 0x0, burn = to 0x0. forcedTransfer also goes through ERC20._update, so it
    emits a normal Transfer and is covered. Only addresses with a positive balance are returned.
    """
    bal: dict[str, int] = {}
    for frm, to, value in transfers:
        value = int(value)
        if frm != ZERO:
            f = Web3.to_checksum_address(frm)
            bal[f] = bal.get(f, 0) - value
            if bal[f] < 0:
                raise SnapshotError(f"negative balance for {f}: Transfer log is incomplete")
        if to != ZERO:
            t = Web3.to_checksum_address(to)
            bal[t] = bal.get(t, 0) + value
    return {a: b for a, b in sorted(bal.items()) if b > 0}


def token_start_block(w3, create_tx_hash: str | None) -> int:
    """Block that deployed the AssetToken (from the stored createAsset tx), else 0."""
    if not create_tx_hash:
        return 0
    try:
        return int(w3.eth.get_transaction_receipt(create_tx_hash)["blockNumber"])
    except Exception:  # noqa: BLE001
        return 0


def balances_from_events(token, block: int, start: int = 0) -> dict[str, int]:
    """Rebuild every balance at `block` from Transfer logs only (no historical state needed)."""
    records = []
    for lo in range(start, block + 1, LOG_CHUNK):
        hi = min(lo + LOG_CHUNK - 1, block)
        for ev in token.events.Transfer().get_logs(from_block=lo, to_block=hi):
            records.append(
                (int(ev["blockNumber"]), int(ev["logIndex"]), ev["args"]["from"], ev["args"]["to"], ev["args"]["value"])
            )
    records.sort(key=lambda r: (r[0], r[1]))
    return replay_transfers((f, t, v) for _, _, f, t, v in records)


def snapshot_balances(token, block: int, start: int = 0) -> tuple[dict[str, int], str]:
    """Balances at `block`, and how they were checked.

    Source of truth = replay of Transfer events: logs are kept forever by every node, while
    historical state (eth_call at an old block) is not: Besu Bonsai keeps ~512 blocks of state and
    an Anvil restarted from --state forgets the history. So:
    1. replay Transfer logs up to `block`;
    2. if the node still has the state of `block`, cross-check every balance and totalSupply with
       eth_call at that block and refuse on any mismatch ("events+eth_call");
    3. if the node has pruned that state, keep the replay ("events").
    """
    balances = balances_from_events(token, block, start)
    try:
        supply = int(token.functions.totalSupply().call(block_identifier=block))
        onchain = {a: int(token.functions.balanceOf(a).call(block_identifier=block)) for a in balances}
    except Exception:  # noqa: BLE001 - pruned/missing historical state
        return balances, "events"
    if onchain != balances or supply != sum(balances.values()):
        raise SnapshotError(
            f"Snapshot không khớp tại khối #{block}: số dư dựng lại từ sự kiện Transfer khác balanceOf on-chain"
        )
    return balances, "events+eth_call"
