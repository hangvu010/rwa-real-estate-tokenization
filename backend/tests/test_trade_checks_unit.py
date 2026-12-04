"""Unit tests for shared fail-fast trade prechecks (paused, inventory, freeze, KYC, USDC)."""

from __future__ import annotations

import types
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.services.trade_checks import validate_market_buy, validate_primary_buy

TOKEN = 10**18
USDC = 10**6
SELLER = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
BUYER = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
ASSET_ADDR = "0x1111111111111111111111111111111111111111"


def _fn(ret):
    m = MagicMock()
    m.call.return_value = ret
    return m


class TradeChecksUnit(unittest.TestCase):
    def _mock_env(
        self,
        *,
        is_open=True,
        inventory=100 * TOKEN,
        price=100 * USDC,
        paused=False,
        seller_frozen=False,
        buyer_frozen=False,
        verified=True,
        usdc_bal=100000 * USDC,
        seller_free=100 * TOKEN,
    ):
        sale = MagicMock()
        sale.functions.sales.return_value = _fn((SELLER, price, SELLER, inventory, is_open))
        sale.functions.quote.side_effect = lambda amt, prc: _fn((amt * prc) // TOKEN)

        market = MagicMock()
        market.functions.listings.return_value = _fn((SELLER, ASSET_ADDR, inventory, price, is_open))
        market.functions.quote.side_effect = lambda amt, prc: _fn((amt * prc) // TOKEN)

        registry = MagicMock()
        registry.functions.isVerified.return_value = _fn(verified)

        usdc = MagicMock()
        usdc.functions.balanceOf.return_value = _fn(usdc_bal)

        token = MagicMock()
        token.functions.paused.return_value = _fn(paused)
        token.functions.isFrozen.side_effect = lambda addr: _fn(
            seller_frozen if addr.lower() == SELLER.lower() else buyer_frozen
        )
        token.functions.transferableBalanceOf.return_value = _fn(seller_free)

        contracts = {
            "PrimarySale": sale,
            "Marketplace": market,
            "IdentityRegistry": registry,
            "MockUSDC": usdc,
        }
        return contracts, token

    def _run_primary(self, amount=10 * TOKEN, **kw):
        contracts, token = self._mock_env(**kw)
        asset = types.SimpleNamespace(token_address=ASSET_ADDR, symbol="CH2")
        user = types.SimpleNamespace(address=BUYER)
        with (
            patch("app.services.trade_checks.contract", side_effect=lambda name: contracts[name]),
            patch("app.services.trade_checks.asset_token", return_value=token),
        ):
            return validate_primary_buy(asset, user, amount)

    def _run_market(self, amount=10 * TOKEN, **kw):
        contracts, token = self._mock_env(**kw)
        user = types.SimpleNamespace(address=BUYER)
        with (
            patch("app.services.trade_checks.contract", side_effect=lambda name: contracts[name]),
            patch("app.services.trade_checks.asset_token", return_value=token),
        ):
            return validate_market_buy(1, "CH2", user, amount)

    def test_primary_ok(self):
        seller, price, cost = self._run_primary(amount=5 * TOKEN)
        self.assertEqual(seller, SELLER)
        self.assertEqual(price, 100 * USDC)
        self.assertEqual(cost, 500 * USDC)

    def test_primary_rejects_paused(self):
        with self.assertRaises(HTTPException) as ctx:
            self._run_primary(paused=True)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("tạm dừng", ctx.exception.detail)

    def test_primary_rejects_over_inventory(self):
        with self.assertRaises(HTTPException) as ctx:
            self._run_primary(amount=101 * TOKEN, inventory=100 * TOKEN)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("100 CH2", ctx.exception.detail)

    def test_primary_rejects_unverified_kyc(self):
        with self.assertRaises(HTTPException) as ctx:
            self._run_primary(verified=False)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("KYC", ctx.exception.detail)

    def test_primary_rejects_low_usdc(self):
        with self.assertRaises(HTTPException) as ctx:
            self._run_primary(amount=10 * TOKEN, usdc_bal=50 * USDC)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("mUSDC", ctx.exception.detail)

    def test_market_rejects_paused(self):
        with self.assertRaises(HTTPException) as ctx:
            self._run_market(paused=True)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("tạm dừng", ctx.exception.detail)

    def test_market_rejects_unverified_kyc(self):
        with self.assertRaises(HTTPException) as ctx:
            self._run_market(verified=False)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("KYC", ctx.exception.detail)

    def test_market_ok(self):
        seller, tok, price, cost = self._run_market(amount=2 * TOKEN)
        self.assertEqual(seller, SELLER)
        self.assertEqual(tok, ASSET_ADDR)
        self.assertEqual(price, 100 * USDC)
        self.assertEqual(cost, 200 * USDC)


if __name__ == "__main__":
    unittest.main()
