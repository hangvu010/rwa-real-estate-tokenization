"""Holder snapshot of an AssetToken from its Transfer events (no off-chain list needed)."""

from __future__ import annotations

from web3 import Web3

from app.core.i18n import tr

ZERO = "0x0000000000000000000000000000000000000000"


def holders_at(token, block: int) -> dict[str, int]:
    """Every address that ever received the token -> balanceOf at `block` (only > 0)."""
    seen: set[str] = set()
    for lo in range(0, block + 1, LOG_CHUNK):
        hi = min(lo + LOG_CHUNK - 1, block)
        for ev in token.events.Transfer().get_logs(from_block=lo, to_block=hi):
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
            tr(
                f"Bảng chốt số dư tại khối #{block} không khớp với dữ liệu hệ thống.",
                f"Holder snapshot at block #{block} does not match current network balances.",
            )
        )
    return balances, "events+eth_call"


# ------------------------------------------------------------------ Marketplace escrow

def replay_escrow(events, token: str) -> dict[str, int]:
    """Seller -> tokens still escrowed in the Marketplace for `token`, from its events in chain order.

    `events` are (kind, listing_id, seller, asset_token, amount): kind "Listed" carries the seller
    and the asset; "Purchased" (amount bought) and "Cancelled" (remaining returned) only the id.
    """
    target = token.lower()
    owner: dict[int, str] = {}
    out: dict[str, int] = {}
    for kind, listing_id, seller, asset, amount in events:
        lid, amount = int(listing_id), int(amount)
        if kind == "Listed":
            if (asset or "").lower() != target:
                continue
            s = Web3.to_checksum_address(seller)
            owner[lid] = s
            out[s] = out.get(s, 0) + amount
        elif lid in owner:
            s = owner[lid]
            out[s] = out.get(s, 0) - amount
            if out[s] < 0:
                raise SnapshotError(f"negative escrow for {s}: Marketplace log is incomplete")
    return {a: b for a, b in sorted(out.items()) if b > 0}


def attribute_escrow(balances: dict[str, int], escrow: dict[str, int], market_address: str) -> dict[str, int]:
    """Replace the Marketplace's balance with the sellers it holds tokens for (they still own them)."""
    market = Web3.to_checksum_address(market_address)
    held = int(balances.get(market, 0))
    if sum(escrow.values()) != held:
        raise SnapshotError(
            tr(
                f"Số dư đang ký quỹ trên sàn không khớp: hệ thống đang giữ {held}, tổng các lệnh mở là {sum(escrow.values())}.",
                f"Escrow balance mismatch: the marketplace holds {held}, while open listings total {sum(escrow.values())}.",
            )
        )
    if held == 0:
        return dict(balances)
    out = {a: b for a, b in balances.items() if a != market}
    for seller, amount in escrow.items():
        out[seller] = out.get(seller, 0) + amount
    return dict(sorted(out.items()))


def _marketplace():
    from app.services.chain import contract, load_deployments

    if not load_deployments().get("Marketplace"):
        return None
    return contract("Marketplace")


def marketplace_escrow(market, token_address: str, block: int, start: int = 0) -> dict[str, int]:
    """Escrow per seller for one asset at `block`, rebuilt from Marketplace logs."""
    records = []
    for lo in range(start, block + 1, LOG_CHUNK):
        hi = min(lo + LOG_CHUNK - 1, block)
        for ev in market.events.Listed().get_logs(from_block=lo, to_block=hi):
            a = ev["args"]
            records.append((int(ev["blockNumber"]), int(ev["logIndex"]),
                            ("Listed", a["listingId"], a["seller"], a["assetToken"], a["amount"])))
        for ev in market.events.Purchased().get_logs(from_block=lo, to_block=hi):
            a = ev["args"]
            records.append((int(ev["blockNumber"]), int(ev["logIndex"]),
                            ("Purchased", a["listingId"], None, None, a["amount"])))
        for ev in market.events.Cancelled().get_logs(from_block=lo, to_block=hi):
            a = ev["args"]
            records.append((int(ev["blockNumber"]), int(ev["logIndex"]),
                            ("Cancelled", a["listingId"], None, None, a["remaining"])))
    records.sort(key=lambda r: (r[0], r[1]))
    return replay_escrow((r[2] for r in records), token_address)


def with_escrow_owners(balances: dict[str, int], token_address: str, block: int) -> dict[str, int]:
    """Balances where tokens listed on the Marketplace count for their seller.

    Escrowed tokens are still the seller's (cancel returns them), so dividends and holder lists
    credit the seller, not the contract. Listings start after the token exists, so replaying the
    Marketplace logs from block 0 is complete.
    """
    market = _marketplace()
    if market is None:
        return balances
    addr = Web3.to_checksum_address(market.address)
    if not balances.get(addr):
        return balances
    return attribute_escrow(balances, marketplace_escrow(market, token_address, block), addr)
