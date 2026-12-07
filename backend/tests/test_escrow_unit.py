"""Marketplace escrow seen from the backend (no chain).

Listed tokens sit in the Marketplace contract. Dividend snapshots and holder exports must still
credit them to the seller, and the AML scorer must not mistake the escrow legs (seller -> market on
list, market -> seller on cancel) for peer-to-peer transfers."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.api import market as market_api
from app.services.aml.trades import events_to_trades
from app.services.holders import SnapshotError, attribute_escrow, replay_escrow

TOKEN = "0x" + "11" * 20
OTHER = "0x" + "22" * 20
MARKET = "0x" + "33" * 20
SELLER = "0x" + "aa" * 20
SELLER2 = "0x" + "bb" * 20
BUYER = "0x" + "cc" * 20
E = 10**18


def ck(a: str) -> str:
    from web3 import Web3

    return Web3.to_checksum_address(a)


class ReplayEscrow(unittest.TestCase):
    def test_listed_minus_fills_and_cancels(self):
        events = [
            ("Listed", 1, SELLER, TOKEN, 10 * E),
            ("Listed", 2, SELLER2, TOKEN, 5 * E),
            ("Listed", 3, SELLER, OTHER, 7 * E),  # other asset: ignored
            ("Purchased", 1, None, None, 4 * E),
            ("Cancelled", 2, None, None, 5 * E),
            ("Purchased", 3, None, None, 7 * E),
        ]
        self.assertEqual(replay_escrow(events, TOKEN), {ck(SELLER): 6 * E})

    def test_token_match_is_case_insensitive(self):
        events = [("Listed", 1, SELLER, TOKEN.upper().replace("0X", "0x"), 3 * E)]
        self.assertEqual(replay_escrow(events, TOKEN.lower()), {ck(SELLER): 3 * E})

    def test_negative_escrow_is_an_incomplete_log(self):
        with self.assertRaises(SnapshotError):
            replay_escrow([("Listed", 1, SELLER, TOKEN, E), ("Purchased", 1, None, None, 2 * E)], TOKEN)


class AttributeEscrow(unittest.TestCase):
    def test_market_balance_goes_back_to_sellers(self):
        balances = {ck(MARKET): 6 * E, ck(SELLER): 4 * E, ck(BUYER): 4 * E}
        out = attribute_escrow(balances, {ck(SELLER): 6 * E}, MARKET)
        self.assertEqual(out, {ck(SELLER): 10 * E, ck(BUYER): 4 * E})
        self.assertEqual(sum(out.values()), sum(balances.values()))

    def test_seller_with_everything_listed_still_counts(self):
        out = attribute_escrow({ck(MARKET): 3 * E}, {ck(SELLER2): 3 * E}, MARKET)
        self.assertEqual(out, {ck(SELLER2): 3 * E})

    def test_mismatch_is_refused(self):
        with self.assertRaises(SnapshotError):
            attribute_escrow({ck(MARKET): 5 * E}, {ck(SELLER): 6 * E}, MARKET)

    def test_no_escrow_is_unchanged(self):
        balances = {ck(SELLER): E}
        self.assertEqual(attribute_escrow(balances, {}, MARKET), balances)


def _ev(i, name, **kw):
    base = dict(id=i, event_name=name, tx_hash=kw.pop("tx", f"0x{i:064x}"), log_index=kw.pop("li", 0),
                block_number=i, block_timestamp=1_700_000_000 + i, token_address=TOKEN, real_estate_id=1,
                from_addr=None, to_addr=None, amount=None, cost=None, price_per_token=None, listing_id=None)
    base.update(kw)
    return SimpleNamespace(**base)


class AmlIgnoresEscrowLegs(unittest.TestCase):
    def test_list_fill_cancel(self):
        rows = [
            _ev(1, "Listed", tx="0xa", li=1, from_addr=SELLER, amount=str(10 * E), price_per_token="1", listing_id=7),
            _ev(2, "Transfer", tx="0xa", li=0, from_addr=SELLER, to_addr=MARKET, amount=str(10 * E)),
            _ev(3, "MarketPurchased", tx="0xb", li=2, to_addr=BUYER, amount=str(4 * E), cost="4", listing_id=7,
                token_address=None),
            _ev(4, "Transfer", tx="0xb", li=1, from_addr=MARKET, to_addr=BUYER, amount=str(4 * E)),
            _ev(5, "Cancelled", tx="0xc", li=1, from_addr=SELLER, amount=str(6 * E), listing_id=7,
                token_address=None),
            _ev(6, "Transfer", tx="0xc", li=0, from_addr=MARKET, to_addr=SELLER, amount=str(6 * E)),
        ]
        trades = events_to_trades(rows)
        self.assertEqual([t.kind for t in trades], ["market_buy"])
        self.assertEqual(trades[0].from_addr, SELLER)
        self.assertEqual(trades[0].to_addr, BUYER)


class ListingTuple(unittest.TestCase):
    def test_refresh_reads_fee_and_active(self):
        call = SimpleNamespace(call=lambda: (SELLER, TOKEN, 6 * E, 50_000_000, True, 50))
        market = SimpleNamespace(functions=SimpleNamespace(listings=lambda _id: call))
        row = SimpleNamespace(chain_id=1)
        market_api._refresh(row, market)
        self.assertEqual((row.remaining, row.price_per_token, row.active, row.fee_bps), (str(6 * E), "50000000", True, 50))

    def test_payload_shows_fee(self):
        row = SimpleNamespace(id=1, chain_id=1, real_estate_id=1, token_address=TOKEN, seller_address=SELLER,
                              amount="1", remaining="1", price_per_token="1", active=True, list_tx_hash=None, fee_bps=50)
        self.assertEqual(market_api._payload(row, None, None)["fee_bps"], 50)


if __name__ == "__main__":
    unittest.main()
