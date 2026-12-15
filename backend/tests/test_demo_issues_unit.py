"""Demo should-fix issues: S6 asset status after sale / liquidation, S2 lab relay gas top-up."""

from __future__ import annotations
import unittest
from types import SimpleNamespace

from app.api import asset_overview as ao


class PropertyStatusDisplay(unittest.TestCase):
    def d(self, state):
        return SimpleNamespace(state=state)

    def test_sold_property_is_sold(self):
        self.assertEqual(ao._with_property_status("trading", "Sold", self.d("operating")), "sold")

    def test_for_sale_property_is_for_sale(self):
        self.assertEqual(ao._with_property_status("trading", "ForSale", self.d("operating")), "for_sale")

    def test_liquidation_states_win(self):
        self.assertEqual(ao._with_property_status("liquidating", "Sold", self.d("liquidating")), "liquidating")
        self.assertEqual(ao._with_property_status("closed", "Sold", self.d("closed")), "closed")

    def test_active_or_unknown_keeps_status(self):
        self.assertEqual(ao._with_property_status("trading", "Active", self.d("operating")), "trading")
        self.assertEqual(ao._with_property_status("trading", None, None), "trading")
        self.assertEqual(ao._with_property_status("offering", "ForSale", self.d("offering")), "offering")

    def test_market_closed_after_sale(self):
        m = {"orderbook_enabled": True, "phase": "live"}
        self.assertFalse(ao._market_after_sale(m, "sold")["orderbook_enabled"])
        self.assertTrue(ao._market_after_sale(m, "trading")["orderbook_enabled"])


if __name__ == "__main__":
    unittest.main()
