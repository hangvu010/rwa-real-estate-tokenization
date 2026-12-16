"""Primary sale with a frozen seller or buyer: refused up front, in Vietnamese.

Unit part runs without a chain. The live part needs a running demo-up lab
deployed from this commit (PrimarySale with SellerFrozen / BuyerFrozen).
"""

from __future__ import annotations

import unittest

from tests.lab_seed import mint_legacy

from app.services.chain import REVERT_SELECTORS, revert_detail
from doc_signing_helpers import ack_and_buy, sign_deed
from test_compliance_rules import TOKEN, USDC, _call

SEL_SELLER_FROZEN = "0xd9a8a00a"
SEL_SELLER_NOT_VERIFIED = "0xbc15cc62"
SEL_BUYER_FROZEN = "0x56fb86b9"


class SaleRevertMapping(unittest.TestCase):
    def test_new_selectors_are_mapped(self):
        for sel in (SEL_SELLER_FROZEN, SEL_SELLER_NOT_VERIFIED, SEL_BUYER_FROZEN):
            self.assertIn(sel, REVERT_SELECTORS)

    def test_details_are_vietnamese_and_omit_raw_selector(self):
        text = revert_detail("SellerFrozen(address)")
        self.assertIn("bên bán", text)
        self.assertNotIn(SEL_SELLER_FROZEN, text)
        self.assertIn("tạm khóa", revert_detail("BuyerFrozen(address)"))


class LiveFrozenSeller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        cls.t = {}
        for name in ("compliance", "issuer", "investorA"):
            status, body = _call("POST", "/auth/login", {"username": name, "password": "lab"})
            if status != 200:
                raise unittest.SkipTest("lab users not seeded")
            cls.t[name] = body["access_token"]
        _, accounts = _call("GET", "/auth/accounts")
        cls.acc = {a["username"]: a for a in accounts}
        comp = cls.t["compliance"]
        for name in ("issuer", "investorA"):
            status, body = _call("POST", f"/kyc/whitelist/{cls.acc[name]['id']}?foreign=false", token=comp)
            assert status == 200, body
        status, asset = _call(
            "POST",
            "/assets",
            {"title": "Frozen seller test", "subtype": "apartment", "location": "Q1", "symbol": "FRZ"},
            cls.t["issuer"],
        )
        assert status == 200, asset
        cls.asset_id = asset["id"]
        mint_legacy(asset["token_address"], cls.acc["issuer"]["address"], 100 * TOKEN)
        sign_deed(_call, cls.asset_id, cls.t["issuer"], cls.t["compliance"])
        _call("POST", "/usdc/faucet", {"amount": str(1000 * USDC)}, cls.t["investorA"])

    def _freeze(self, name: str, frozen: bool):
        status, body = _call(
            "POST",
            "/kyc/freeze",
            {"asset_id": self.asset_id, "user_id": self.acc[name]["id"], "frozen": frozen,
             "reason_code": "OTHER", "reason_text": "Live test freeze or unfreeze reason", "basis_doc_sha256": "beac364c8ed8065c8654a45da61400dd92a951bd36bf3c6a7adbaa3688ba89d2"},
            self.t["compliance"],
        )
        self.assertEqual(status, 200, body)

    def _open(self):
        return _call(
            "POST",
            "/sales",
            {"asset_id": self.asset_id, "amount": str(50 * TOKEN), "price_per_token": str(USDC)},
            self.t["issuer"],
        )

    def _buy(self):
        return ack_and_buy(_call, self.asset_id, {"amount": str(TOKEN)}, self.t["investorA"])

    def test_frozen_seller_open_and_buy(self):
        self._freeze("issuer", True)
        try:
            status, body = self._open()
            self.assertEqual(status, 400, body)
            self.assertIn(SEL_SELLER_FROZEN, body["detail"])
        finally:
            self._freeze("issuer", False)

        status, body = self._open()
        self.assertEqual(status, 200, body)
        self.assertFalse(body["seller_frozen"])

        self._freeze("issuer", True)
        try:
            _, sales = _call("GET", "/sales", token=self.t["investorA"])
            row = next(s for s in sales if s["asset_id"] == self.asset_id)
            self.assertTrue(row["seller_frozen"])
            status, body = self._buy()
            self.assertEqual(status, 400, body)
            self.assertIn(SEL_SELLER_FROZEN, body["detail"])
        finally:
            self._freeze("issuer", False)

        self._freeze("investorA", True)
        try:
            status, body = self._buy()
            self.assertEqual(status, 400, body)
            self.assertIn(SEL_BUYER_FROZEN, body["detail"])
        finally:
            self._freeze("investorA", False)

        status, body = self._buy()
        self.assertEqual(status, 200, body)


if __name__ == "__main__":
    unittest.main()
