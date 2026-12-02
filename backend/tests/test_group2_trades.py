"""Unit tests for Group 2 per-property trade history API (GET /assets/{id}/trades)."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import Base, ChainEvent, MarketListing, Notification, PrimarySaleRow, RealEstate, User, get_db
from app.services.auth import create_access_token


class AssetTradesApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)

        def override_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        self.client = TestClient(app)

        db = self.Session()
        self.issuer = User(
            username="issuer",
            password_hash="x",
            display_name="Issuer Secret Name",
            role_label="issuer",
            address="0x70997970C51812dc3A010C7d01b50e0d17dc79C8",
        )
        self.investor_a = User(
            username="investorA",
            password_hash="x",
            display_name="Alice Private Name",
            role_label="investor",
            address="0x90F79bf6EB2c4f870365E785982E1f101E93b906",
        )
        self.investor_b = User(
            username="investorB",
            password_hash="x",
            display_name="Bob Private Name",
            role_label="investor",
            address="0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65",
        )
        db.add_all([self.issuer, self.investor_a, self.investor_b])
        db.commit()
        db.refresh(self.issuer)
        db.refresh(self.investor_a)
        db.refresh(self.investor_b)

        self.lmr = RealEstate(
            title="Landmark Riverside Penthouse",
            subtype="apartment",
            location="TP.HCM",
            symbol="LMR",
            issuer_id=self.issuer.id,
            status="tokenized",
            token_address="0x0000000000000000000000000000000000001111",
            valuation="2500000000000",
        )
        self.other = RealEstate(
            title="Other Property",
            subtype="land",
            location="HN",
            symbol="OTH",
            issuer_id=self.issuer.id,
            status="tokenized",
            token_address="0x0000000000000000000000000000000000002222",
            valuation="1000000000000",
        )
        self.draft = RealEstate(
            title="Draft Villa",
            subtype="house",
            location="HN",
            symbol="VHR",
            issuer_id=self.issuer.id,
            status="draft",
            token_address=None,
        )
        db.add_all([self.lmr, self.other, self.draft])
        db.commit()
        db.refresh(self.lmr)
        db.refresh(self.other)
        db.refresh(self.draft)

        # Primary sale + Marketplace listing for LMR, plus another listing for OTH
        db.add(
            PrimarySaleRow(
                real_estate_id=self.lmr.id,
                seller_address=self.issuer.address,
                price_per_token=str(250 * 10**6),
                inventory=str(4800 * 10**18),
                proceeds_receiver=self.issuer.address,
                open=True,
            )
        )
        db.add(
            MarketListing(
                chain_id=10,
                seller_address=self.investor_a.address,
                real_estate_id=self.lmr.id,
                token_address=self.lmr.token_address,
                amount=str(10 * 10**18),
                remaining="0",
                price_per_token=str(260 * 10**6),
                active=False,
            )
        )
        db.add(
            MarketListing(
                chain_id=20,
                seller_address=self.investor_b.address,
                real_estate_id=self.other.id,
                token_address=self.other.token_address,
                amount=str(5 * 10**18),
                remaining="0",
                price_per_token=str(100 * 10**6),
                active=False,
            )
        )

        # Seed ChainEvent rows: 1 PrimaryPurchased on LMR, 1 MarketPurchased on LMR, 1 on OTH, 1 P2P Transfer
        db.add_all(
            [
                ChainEvent(
                    chain_id=31337,
                    block_number=10,
                    block_timestamp=1700000100,
                    tx_hash="0x" + "a" * 64,
                    log_index=0,
                    contract="0x0000000000000000000000000000000000009999",
                    event_name="PrimaryPurchased",
                    token_address=self.lmr.token_address,
                    real_estate_id=self.lmr.id,
                    to_addr=self.investor_a.address,
                    amount=str(20 * 10**18),
                    cost=str(5000 * 10**6),
                ),
                ChainEvent(
                    chain_id=31337,
                    block_number=15,
                    block_timestamp=1700000200,
                    tx_hash="0x" + "b" * 64,
                    log_index=1,
                    contract="0x0000000000000000000000000000000000008888",
                    event_name="MarketPurchased",
                    to_addr=self.investor_b.address,
                    amount=str(10 * 10**18),
                    cost=str(2600 * 10**6),
                    listing_id=10,
                ),
                ChainEvent(
                    chain_id=31337,
                    block_number=16,
                    block_timestamp=1700000300,
                    tx_hash="0x" + "c" * 64,
                    log_index=0,
                    contract="0x0000000000000000000000000000000000008888",
                    event_name="MarketPurchased",
                    to_addr=self.investor_a.address,
                    amount=str(5 * 10**18),
                    cost=str(500 * 10**6),
                    listing_id=20,
                ),
                ChainEvent(
                    chain_id=31337,
                    block_number=18,
                    block_timestamp=1700000400,
                    tx_hash="0x" + "d" * 64,
                    log_index=0,
                    contract=self.lmr.token_address,
                    event_name="Transfer",
                    token_address=self.lmr.token_address,
                    real_estate_id=self.lmr.id,
                    from_addr=self.investor_a.address,
                    to_addr=self.investor_b.address,
                    amount=str(1 * 10**18),
                ),
            ]
        )
        db.commit()
        self.lmr_id = self.lmr.id
        self.draft_id = self.draft.id
        self.issuer_addr = self.issuer.address
        self.investor_a_addr = self.investor_a.address
        self.investor_b_addr = self.investor_b.address
        self.token = create_access_token(self.investor_a, db)
        db.close()

    def tearDown(self):
        app.dependency_overrides.clear()
        self.engine.dispose()
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def test_requires_auth_and_rejects_drafts(self):
        self.assertEqual(self.client.get(f"/assets/{self.lmr_id}/trades").status_code, 401)
        res = self.client.get(
            f"/assets/{self.draft_id}/trades",
            headers={"Authorization": f"Bearer {self.token}"},
        )
        self.assertEqual(res.status_code, 404)

    def test_returns_only_asset_primary_and_market_trades_anonymized(self):
        with patch("app.services.aml.indexer.index_from_chain", return_value={}):
            res = self.client.get(
                f"/assets/{self.lmr_id}/trades",
                headers={"Authorization": f"Bearer {self.token}"},
            )
        self.assertEqual(res.status_code, 200)
        items = res.json()
        # Only LMR's MarketPurchased + PrimaryPurchased (excludes OTH listing #20 and P2P Transfer)
        self.assertEqual(len(items), 2)
        # Newest first
        self.assertEqual(items[0]["kind"], "market")
        self.assertEqual(items[0]["price_per_token"], str(260 * 10**6))
        self.assertEqual(items[0]["buyer"], self.investor_b_addr)
        self.assertEqual(items[0]["seller"], self.investor_a_addr)
        self.assertEqual(items[0]["listing_id"], 10)

        self.assertEqual(items[1]["kind"], "primary")
        self.assertEqual(items[1]["price_per_token"], str(250 * 10**6))
        self.assertEqual(items[1]["buyer"], self.investor_a_addr)
        self.assertEqual(items[1]["seller"], self.issuer_addr)

        # Privacy: no display names or personal identifiers leaked
        serialized = res.text
        self.assertNotIn("Alice Private Name", serialized)
        self.assertNotIn("Bob Private Name", serialized)
        self.assertNotIn("Issuer Secret Name", serialized)

    def test_clear_notifications_deletes_only_own_rows(self):
        db = self.Session()
        u_a = db.query(User).filter(User.username == "investorA").one()
        u_b = db.query(User).filter(User.username == "investorB").one()
        db.add_all(
            [
                Notification(user_id=u_a.id, category="trade", title="T1", message="M1"),
                Notification(user_id=u_a.id, category="dividend", title="T2", message="M2"),
                Notification(user_id=u_b.id, category="trade", title="Other", message="Keep"),
            ]
        )
        db.commit()
        token_b = create_access_token(u_b, db)
        db.close()

        res = self.client.delete("/notifications", headers={"Authorization": f"Bearer {self.token}"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"ok": True, "deleted": 2})

        # Investor A now has 0 notifications; Investor B still has 1
        a_list = self.client.get("/notifications", headers={"Authorization": f"Bearer {self.token}"}).json()
        b_list = self.client.get("/notifications", headers={"Authorization": f"Bearer {token_b}"}).json()
        self.assertEqual(len(a_list["items"]), 0)
        self.assertEqual(len(b_list["items"]), 1)


if __name__ == "__main__":
    unittest.main()
