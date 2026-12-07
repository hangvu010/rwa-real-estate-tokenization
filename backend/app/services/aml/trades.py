"""Build a list of scored trades from indexed chain_events (pure: no RPC)."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.aml.constants import ZERO


@dataclass
class Trade:
    kind: str
    tx_hash: str
    log_index: int
    block_number: int
    timestamp: int
    token: str
    real_estate_id: int | None
    from_addr: str  # seller / sender
    to_addr: str  # buyer / receiver
    amount: int
    cost: int | None = None
    price_per_token: int | None = None
    listing_id: int | None = None
    event_id: int | None = None
    # Optional context filled by the scorer (live) or the generator (synthetic).
    valuation_per_token: int | None = None
    foreign_share_bps: int = 0
    foreign_cap_bps: int = 3000
    wallet_first_ts: int | None = None
    extra: dict = field(default_factory=dict)

    @property
    def subject(self) -> str:
        """The wallet the alert is about: the buyer, or the sender of a P2P transfer."""
        return self.to_addr if self.kind in ("primary_buy", "market_buy") else self.from_addr

    @property
    def counterparty(self) -> str:
        return self.from_addr if self.kind in ("primary_buy", "market_buy") else self.to_addr


def _i(value) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def _addr(value) -> str:
    return (value or "").lower()


def events_to_trades(rows: list) -> list[Trade]:
    """`rows` are ChainEvent-like (attributes) already ordered or not; we sort them."""
    evs = sorted(rows, key=lambda r: (r.block_number, r.log_index, r.id if getattr(r, "id", None) else 0))
    listed: dict[int, dict] = {}
    sale_state: dict[str, dict] = {}
    settlement_keys: set[tuple[str, str]] = set()  # (tx, token) already represented as a purchase/forced
    trades: list[Trade] = []

    def mark(tx: str, token: str) -> None:
        if token:
            settlement_keys.add((tx.lower(), token.lower()))

    for ev in evs:
        name = ev.event_name
        tx = ev.tx_hash
        token = ev.token_address or ""
        if name == "Listed" and ev.listing_id is not None:
            listed[int(ev.listing_id)] = {
                "seller": ev.from_addr,
                "token": ev.token_address,
                "price": _i(ev.price_per_token),
                "real_estate_id": ev.real_estate_id,
            }
            # Escrow leg (seller -> Marketplace): not a trade; the fill is scored as market_buy.
            mark(tx, ev.token_address or "")
        elif name == "Cancelled" and ev.listing_id is not None:
            # Escrow returned to the seller: not a trade either.
            mark(tx, (listed.get(int(ev.listing_id)) or {}).get("token") or ev.token_address or "")
        elif name == "SaleOpened" and ev.token_address:
            sale_state[ev.token_address.lower()] = {
                "seller": ev.from_addr,
                "price": _i(ev.price_per_token),
                "real_estate_id": ev.real_estate_id,
            }
        elif name == "PrimaryPurchased":
            sale = sale_state.get(_addr(ev.token_address), {})
            amount = _i(ev.amount) or 0
            cost = _i(ev.cost)
            price = _i(ev.price_per_token) or sale.get("price")
            if price is None and cost and amount:
                price = (cost * 10**18 + amount - 1) // amount
            trades.append(
                Trade(
                    kind="primary_buy",
                    tx_hash=tx,
                    log_index=ev.log_index,
                    block_number=ev.block_number,
                    timestamp=ev.block_timestamp,
                    token=ev.token_address or "",
                    real_estate_id=ev.real_estate_id or sale.get("real_estate_id"),
                    from_addr=ev.from_addr or sale.get("seller") or "",
                    to_addr=ev.to_addr or "",
                    amount=amount,
                    cost=cost,
                    price_per_token=price,
                    event_id=getattr(ev, "id", None),
                )
            )
            mark(tx, ev.token_address or "")
        elif name == "MarketPurchased":
            info = listed.get(int(ev.listing_id) if ev.listing_id is not None else -1, {})
            amount = _i(ev.amount) or 0
            cost = _i(ev.cost)
            price = _i(ev.price_per_token) or info.get("price")
            if price is None and cost and amount:
                price = (cost * 10**18 + amount - 1) // amount
            token_addr = ev.token_address or info.get("token") or ""
            trades.append(
                Trade(
                    kind="market_buy",
                    tx_hash=tx,
                    log_index=ev.log_index,
                    block_number=ev.block_number,
                    timestamp=ev.block_timestamp,
                    token=token_addr,
                    real_estate_id=ev.real_estate_id or info.get("real_estate_id"),
                    from_addr=ev.from_addr or info.get("seller") or "",
                    to_addr=ev.to_addr or "",
                    amount=amount,
                    cost=cost,
                    price_per_token=price,
                    listing_id=ev.listing_id,
                    event_id=getattr(ev, "id", None),
                )
            )
            mark(tx, token_addr)
        elif name == "ForcedTransfer":
            mark(tx, ev.token_address or "")
            # Compliance-initiated: indexed but not scored as a market trade.

    for ev in evs:
        if ev.event_name != "Transfer":
            continue
        if _addr(ev.from_addr) == ZERO.lower():
            continue  # mint
        token = ev.token_address or ""
        if (ev.tx_hash.lower(), token.lower()) in settlement_keys:
            continue
        amount = _i(ev.amount) or 0
        trades.append(
            Trade(
                kind="p2p_transfer",
                tx_hash=ev.tx_hash,
                log_index=ev.log_index,
                block_number=ev.block_number,
                timestamp=ev.block_timestamp,
                token=token,
                real_estate_id=ev.real_estate_id,
                from_addr=ev.from_addr or "",
                to_addr=ev.to_addr or "",
                amount=amount,
                event_id=getattr(ev, "id", None),
            )
        )
    trades.sort(key=lambda t: (t.timestamp, t.block_number, t.log_index))
    return trades
