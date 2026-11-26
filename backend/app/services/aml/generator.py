"""Synthetic trades with labeled injected anomalies, for training and evaluation."""

from __future__ import annotations

import random
from dataclasses import replace

from app.services.aml.constants import USDC_UNIT
from app.services.aml.features import features_for, vector_row
from app.services.aml.trades import Trade

TOKEN = 10**18
BASE_TS = 1_700_000_000
VALUATION = 50 * USDC_UNIT  # 50 mUSDC per whole token
HOUR = 3600


def _addr(n: int) -> str:
    return "0x" + f"{n+1:040x}"


def _trade(**kw) -> Trade:
    amount = kw.get("amount", 5 * TOKEN)
    price = kw.get("price_per_token", VALUATION)
    kind = kw.get("kind", "market_buy")
    cost = kw.get("cost")
    if cost is None and kind != "p2p_transfer" and price and amount:
        cost = (amount * price + TOKEN - 1) // TOKEN
    return Trade(
        kind=kind,
        tx_hash=kw.get("tx_hash", "0x" + f"{kw.get('i', 0):064x}"),
        log_index=kw.get("log_index", 0),
        block_number=kw.get("block_number", kw.get("i", 0)),
        timestamp=kw["timestamp"],
        token=kw.get("token", _addr(1000)),
        real_estate_id=kw.get("real_estate_id", 1),
        from_addr=kw["from_addr"],
        to_addr=kw["to_addr"],
        amount=amount,
        cost=None if kind == "p2p_transfer" else cost,
        price_per_token=None if kind == "p2p_transfer" else price,
        listing_id=kw.get("listing_id"),
        valuation_per_token=kw.get("valuation_per_token", VALUATION),
        foreign_share_bps=kw.get("foreign_share_bps", 800),
        foreign_cap_bps=kw.get("foreign_cap_bps", 3000),
        wallet_first_ts=kw.get("wallet_first_ts"),
    )


def generate(n_normal: int = 8000, n_each: int = 250, seed: int = 7) -> list[tuple[Trade, str]]:
    """Return (trade, label) in chronological order. label is 'normal' or an anomaly type."""
    rng = random.Random(seed)
    wallets = [_addr(i) for i in range(80)]
    tokens = [_addr(1000 + i) for i in range(12)]
    first_ts = {w: BASE_TS - rng.randint(30, 120) * 24 * HOUR for w in wallets}
    rows: list[tuple[Trade, str]] = []
    i = 1

    def push(tr: Trade, label: str) -> None:
        nonlocal i
        if not tr.tx_hash or tr.tx_hash == "0x" + f"{0:064x}":
            tr = replace(tr, tx_hash="0x" + f"{i:064x}", block_number=i)
        if tr.wallet_first_ts is None:
            tr = replace(tr, wallet_first_ts=first_ts.get(tr.subject, tr.timestamp - 60 * 24 * HOUR))
        rows.append((tr, label))
        i += 1

    # --- normal ---
    t = BASE_TS
    made = 0
    while made < n_normal:
        seller, buyer = rng.sample(wallets, 2)
        token = rng.choice(tokens)
        kind = rng.choices(["market_buy", "primary_buy", "p2p_transfer"], weights=[0.55, 0.3, 0.15])[0]
        # Daytime, 1-18h gaps, price noise ±8%
        t += rng.randint(20 * 60, 6 * HOUR)
        # Snap to business hours (08-19 UTC) most of the time
        tod = (t % (24 * HOUR)) // HOUR
        if tod < 8 or tod > 19:
            t += (8 + rng.randint(0, 8) - tod) * HOUR
            if t % (24 * HOUR) // HOUR < 8:
                t += 8 * HOUR
        noise = 1.0 + rng.uniform(-0.08, 0.08)
        price = int(VALUATION * noise)
        amount = int(rng.choice([1, 2, 3, 5, 8, 10, 15]) * TOKEN)
        share = rng.randint(200, 1800)
        push(
            _trade(
                i=i,
                timestamp=t,
                kind=kind,
                from_addr=seller,
                to_addr=buyer,
                token=token,
                amount=amount,
                price_per_token=price,
                foreign_share_bps=share,
                wallet_first_ts=first_ts[buyer if kind != "p2p_transfer" else seller],
            ),
            "normal",
        )
        made += 1

    # --- 1. off-price ---
    for k in range(n_each):
        seller, buyer = rng.sample(wallets, 2)
        t += rng.randint(HOUR, 5 * HOUR)
        factor = rng.choice([0.25, 0.35, 2.5, 3.0, 4.0])
        push(
            _trade(
                i=i,
                timestamp=t,
                kind="market_buy",
                from_addr=seller,
                to_addr=buyer,
                token=rng.choice(tokens),
                amount=5 * TOKEN,
                price_per_token=int(VALUATION * factor),
                wallet_first_ts=first_ts[buyer],
            ),
            "price_deviation",
        )

    # --- 2. wash A→B→A ---
    for k in range(n_each):
        a, b = rng.sample(wallets, 2)
        token = rng.choice(tokens)
        amount = int(rng.choice([4, 5, 6, 8]) * TOKEN)
        t += rng.randint(HOUR, 4 * HOUR)
        push(
            _trade(
                i=i,
                timestamp=t,
                kind="market_buy",
                from_addr=a,
                to_addr=b,
                token=token,
                amount=amount,
                wallet_first_ts=first_ts[b],
            ),
            "normal",  # first leg looks ordinary; the return is the flag
        )
        t += rng.randint(5 * 60, 40 * 60)
        push(
            _trade(
                i=i,
                timestamp=t,
                kind="market_buy",
                from_addr=b,
                to_addr=a,
                token=token,
                amount=int(amount * rng.uniform(0.92, 1.08)),
                wallet_first_ts=first_ts[a],
            ),
            "wash",
        )

    # --- 3. new-wallet burst ---
    for k in range(n_each):
        newbie = _addr(9000 + k)
        first = t + rng.randint(60, 600)
        first_ts[newbie] = first
        seller = rng.choice(wallets)
        token = rng.choice(tokens)
        burst_n = rng.randint(5, 8)
        for j in range(burst_n):
            first += rng.randint(4 * 60, 20 * 60)
            push(
                _trade(
                    i=i,
                    timestamp=first,
                    kind=rng.choice(["market_buy", "primary_buy"]),
                    from_addr=seller,
                    to_addr=newbie,
                    token=token,
                    amount=int(rng.choice([1, 2, 3]) * TOKEN),
                    wallet_first_ts=first_ts[newbie],
                ),
                # The first trades of a new wallet are not yet a "burst".
                "new_wallet_burst" if j >= 3 else "normal",
            )
        t = first + HOUR

    # --- 4. structuring (just below 10_000 mUSDC) ---
    threshold = 10_000 * USDC_UNIT
    for k in range(n_each):
        buyer = rng.choice(wallets)
        seller = rng.choice([w for w in wallets if w != buyer])
        token = rng.choice(tokens)
        t += rng.randint(HOUR, 3 * HOUR)
        for j in range(4):
            # cost in [0.91, 0.97] * threshold; derive amount from price=valuation
            cost = int(threshold * rng.uniform(0.91, 0.97))
            amount = (cost * TOKEN) // VALUATION
            t += rng.randint(20 * 60, 3 * HOUR)
            push(
                _trade(
                    i=i,
                    timestamp=t,
                    kind="market_buy",
                    from_addr=seller,
                    to_addr=buyer,
                    token=token,
                    amount=amount,
                    cost=cost,
                    price_per_token=VALUATION,
                    wallet_first_ts=first_ts[buyer],
                ),
                # Rule fires from the 3rd near-threshold trade in 24h.
                "structuring" if j >= 2 else "normal",
            )

    # --- 5. 3-cycle A→B→C→A ---
    for k in range(n_each):
        a, b, c = rng.sample(wallets, 3)
        token = rng.choice(tokens)
        amount = int(rng.choice([3, 4, 5]) * TOKEN)
        t += rng.randint(HOUR, 4 * HOUR)
        # A→B, B→C as p2p (no price), C→A closes the cycle
        push(
            _trade(i=i, timestamp=t, kind="p2p_transfer", from_addr=a, to_addr=b, token=token, amount=amount, wallet_first_ts=first_ts[a]),
            "normal",
        )
        t += rng.randint(8 * 60, 30 * 60)
        push(
            _trade(i=i, timestamp=t, kind="p2p_transfer", from_addr=b, to_addr=c, token=token, amount=amount, wallet_first_ts=first_ts[b]),
            "normal",
        )
        t += rng.randint(8 * 60, 30 * 60)
        push(
            _trade(i=i, timestamp=t, kind="p2p_transfer", from_addr=c, to_addr=a, token=token, amount=amount, wallet_first_ts=first_ts[c]),
            "cycle3",
        )

    rows.sort(key=lambda r: (r[0].timestamp, r[0].block_number, r[0].log_index))
    return rows


def featurize(rows: list[tuple[Trade, str]]) -> tuple[list[list[float]], list[int], list[str], list[dict], list[Trade]]:
    """Walk the timeline, compute features with full history, return X, y, types, feat dicts, trades."""
    history: list[Trade] = []
    X, y, types, feats, trades = [], [], [], [], []
    for tr, label in rows:
        history.append(tr)
        feat = features_for(tr, history)
        X.append(vector_row(feat))
        y.append(0 if label == "normal" else 1)
        types.append(label)
        feats.append(feat)
        trades.append(tr)
    return X, y, types, feats, trades
