"""Per-trade and per-wallet features. Pure functions: no RPC, no DB."""

from __future__ import annotations

import math
from collections import defaultdict

from app.core.config import get_settings
from app.services.aml.constants import FEATURE_NAMES, USDC_UNIT
from app.services.aml.trades import Trade

HOUR = 3600
DAY = 24 * HOUR
WEEK = 7 * DAY


def _settings():
    return get_settings()


def _log1p(value: float) -> float:
    return math.log1p(max(value, 0.0))


def _near_threshold(trade: Trade, threshold_raw: int, ratio: float) -> bool:
    if not trade.cost:
        return False
    lo = int(threshold_raw * ratio)
    return lo <= int(trade.cost) < threshold_raw


def _cycle2(trade: Trade, history: list[Trade], window: int, tol: float) -> bool:
    """A→B then B→A (this trade is the return leg) within `window`, similar amount, same token."""
    if not trade.from_addr or not trade.to_addr:
        return False
    lo = trade.timestamp - window
    amt = trade.amount
    for prev in history:
        if prev.timestamp < lo or prev.timestamp > trade.timestamp:
            continue
        if prev.tx_hash == trade.tx_hash and prev.log_index == trade.log_index:
            continue
        if prev.token.lower() != trade.token.lower():
            continue
        # Previous: seller=current buyer, buyer=current seller
        if prev.from_addr.lower() == trade.to_addr.lower() and prev.to_addr.lower() == trade.from_addr.lower():
            if amt and abs(prev.amount - amt) / max(amt, 1) <= tol:
                return True
    return False


def _cycle3(trade: Trade, history: list[Trade], window: int, tol: float) -> bool:
    """A→B, B→C, and this trade C→A, same token, similar amounts, within window."""
    import networkx as nx

    if not trade.from_addr or not trade.to_addr:
        return False
    lo = trade.timestamp - window
    token = trade.token.lower()
    edges: list[tuple[str, str]] = []
    for prev in history:
        if prev.timestamp < lo or prev.timestamp >= trade.timestamp:
            continue
        if prev.token.lower() != token:
            continue
        if not prev.from_addr or not prev.to_addr:
            continue
        if trade.amount and abs(prev.amount - trade.amount) / max(trade.amount, 1) > tol * 2:
            continue
        edges.append((prev.from_addr.lower(), prev.to_addr.lower()))
    # This trade closes C→A. Look for a path A→?→C in the recent graph (length 2).
    a = trade.to_addr.lower()
    c = trade.from_addr.lower()
    if a == c:
        return False
    g = nx.DiGraph()
    g.add_edges_from(edges)
    if a not in g or c not in g:
        return False
    # A → B → C exists
    for mid in list(g.successors(a)):
        if mid == c or mid == a:
            continue
        if g.has_edge(mid, c):
            return True
    return False


def _opposite_pair(trade: Trade, history: list[Trade], window: int) -> bool:
    lo = trade.timestamp - window
    for prev in history:
        if prev.timestamp < lo or prev.timestamp >= trade.timestamp:
            continue
        if prev.token.lower() != trade.token.lower():
            continue
        if prev.from_addr.lower() == trade.to_addr.lower() and prev.to_addr.lower() == trade.from_addr.lower():
            return True
    return False


def features_for(trade: Trade, history: list[Trade], *, now: int | None = None) -> dict[str, float]:
    """Feature vector for `trade`. `history` is every trade at or before this one (may include it)."""
    s = _settings()
    ts = trade.timestamp
    wallet = trade.subject.lower()
    past = [
        t
        for t in history
        if not (t.tx_hash == trade.tx_hash and t.log_index == trade.log_index)
        and t.timestamp <= ts
        and (t.subject.lower() == wallet or t.counterparty.lower() == wallet)
    ]
    own = [t for t in past if t.subject.lower() == wallet or t.from_addr.lower() == wallet or t.to_addr.lower() == wallet]

    def in_window(window: int) -> list[Trade]:
        return [t for t in own if t.timestamp >= ts - window]

    w1 = in_window(HOUR)
    w24 = in_window(DAY)
    w7 = in_window(WEEK)

    # Valuation deviation (0 when unknown or P2P).
    dev = 0.0
    if trade.price_per_token and trade.valuation_per_token:
        dev = abs(trade.price_per_token - trade.valuation_per_token) / max(trade.valuation_per_token, 1)

    first_ts = trade.wallet_first_ts
    if first_ts is None:
        stamps = [t.timestamp for t in own] + [ts]
        first_ts = min(stamps) if stamps else ts
    age_hours = max((ts - first_ts) / HOUR, 0.0)
    is_new = 1.0 if age_hours <= s.aml_new_wallet_hours else 0.0

    counterparts = set()
    for t in w7:
        other = t.counterparty if t.subject.lower() == wallet else t.subject
        if other:
            counterparts.add(other.lower())

    p2p_n = sum(1 for t in w7 if t.kind == "p2p_transfer")
    p2p_ratio = p2p_n / len(w7) if w7 else 0.0

    threshold_raw = int(s.aml_structuring_usdc) * USDC_UNIT
    near = sum(1 for t in w24 if _near_threshold(t, threshold_raw, s.aml_structuring_ratio))
    if _near_threshold(trade, threshold_raw, s.aml_structuring_ratio):
        near += 1

    value_24 = sum((t.cost or 0) for t in w24) + (trade.cost or 0)
    cap = max(int(trade.foreign_cap_bps or 3000), 1)
    share = int(trade.foreign_share_bps or 0)
    headroom = max(cap - share, 0)

    vec = {
        "price_deviation": float(dev),
        "log_amount": _log1p(trade.amount / 10**18),
        "log_cost": _log1p((trade.cost or 0) / USDC_UNIT),
        "hour_of_day": float((ts % DAY) // HOUR),
        "day_of_week": float((ts // DAY) % 7),
        "tx_count_1h": float(len(w1) + 1),
        "tx_count_24h": float(len(w24) + 1),
        "value_24h_log": _log1p(value_24 / USDC_UNIT),
        "unique_counterparties_7d": float(len(counterparts)),
        "wallet_age_hours": min(age_hours, 24 * 90),
        "is_new_wallet": is_new,
        "p2p_ratio_7d": float(p2p_ratio),
        "near_threshold_count_24h": float(near),
        "foreign_share_bps": float(share),
        "foreign_headroom_bps": float(headroom),
        "is_market": 1.0 if trade.kind == "market_buy" else 0.0,
        "is_p2p": 1.0 if trade.kind == "p2p_transfer" else 0.0,
        "cycle2": 1.0 if _cycle2(trade, history, s.aml_wash_window_seconds, s.aml_wash_amount_tol) else 0.0,
        "cycle3": 1.0 if _cycle3(trade, history, s.aml_wash_window_seconds, s.aml_wash_amount_tol) else 0.0,
        "opposite_pair_24h": 1.0 if _opposite_pair(trade, history, DAY) else 0.0,
    }
    # Keep a stable order.
    return {name: float(vec[name]) for name in FEATURE_NAMES}


def vector_row(feat: dict[str, float]) -> list[float]:
    return [float(feat[name]) for name in FEATURE_NAMES]


def zscores(feat: dict[str, float], means: dict[str, float], stds: dict[str, float], top_k: int = 5) -> list[dict]:
    rows = []
    for name, value in feat.items():
        std = float(stds.get(name) or 0.0)
        mean = float(means.get(name) or 0.0)
        z = (value - mean) / std if std > 1e-9 else 0.0
        rows.append({"feature": name, "value": value, "mean": mean, "std": std, "z": z})
    rows.sort(key=lambda r: abs(r["z"]), reverse=True)
    return rows[:top_k]
