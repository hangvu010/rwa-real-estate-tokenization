"""Unit tests for Group 1 showcase features:
- Public featured properties endpoint (GET /assets/public)
- Cover image URL sanitization & subtype fallbacks
- Issuer cover image upload validation (POST /assets/{id}/cover) & public serving (GET /assets/{id}/cover)
- Demo seeder import & endpoint wiring (POST /system/demo-seed)
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.assets import _sanitize_cover_image, cover_url_for
from app.main import app
from app.models.db import Base, RealEstate, User, get_db
from app.services.auth import create_access_token


class CoverSanitizationTests(unittest.TestCase):
    def test_sanitize_cover_image_allows_only_known_bundled_paths(self):
        self.assertEqual(_sanitize_cover_image("/properties/apartment.jpg"), "/properties/apartment.jpg")
        self.assertEqual(_sanitize_cover_image("/properties/house.jpg"), "/properties/house.jpg")
        self.assertEqual(_sanitize_cover_image("/properties/land.jpg"), "/properties/land.jpg")
        self.assertEqual(_sanitize_cover_image("/properties/building.jpg"), "/properties/building.jpg")
        with self.assertRaises(HTTPException):
            _sanitize_cover_image("https://evil.example/a.jpg")
        with self.assertRaises(HTTPException):
            _sanitize_cover_image("/properties/../secret.txt")
        self.assertEqual(_sanitize_cover_image(""), "")
        self.assertEqual(_sanitize_cover_image(None), "")

    def test_cover_url_priority(self):
        row = RealEstate(id=7, title="A", subtype="house", location="HN", symbol="AAA", issuer_id=1)
        self.assertEqual(cover_url_for(row), "/properties/house.jpg")

        row.cover_image = "/properties/building.jpg"
        self.assertEqual(cover_url_for(row), "/properties/building.jpg")

        row.cover_cid = "QmTestCid1234567890abcdef"
        self.assertEqual(cover_url_for(row), "/assets/7/cover?v=QmTestCid123")


class PublicAssetsAndCoverUploadTests(unittest.TestCase):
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
            display_name="Issuer",
            role_label="issuer",
            address="0x70997970C51812dc3A010C7d01b50e0d17dc79C8",
        )
        self.investor = User(
            username="investorA",
            password_hash="x",
            display_name="Investor A",
            role_label="investor",
            address="0x90F79bf6EB2c4f870365E785982E1f101E93b906",
        )
        db.add_all([self.issuer, self.investor])
        db.commit()
        db.refresh(self.issuer)
        db.refresh(self.investor)

        self.tokenized = RealEstate(
            title="Landmark Riverside Penthouse",
            subtype="apartment",
            location="Binh Thanh, TP.HCM",
            description="Luxury riverfront apartment",
            symbol="LMR",
            area_m2=245.0,
            legal_status="So hong rieng",
            issuer_id=self.issuer.id,
            status="tokenized",
            token_address="0x0000000000000000000000000000000000001234",
            valuation="2500000000000",
            cover_image="/properties/apartment.jpg",
        )
        self.draft = RealEstate(
            title="Hidden Draft Villa",
            subtype="house",
            location="Long Bien, Ha Noi",
            symbol="VHR",
            issuer_id=self.issuer.id,
            status="draft",
            token_address=None,
            valuation="3200000000000",
            cover_image="/properties/house.jpg",
        )
        db.add_all([self.tokenized, self.draft])
        db.commit()
        db.refresh(self.tokenized)
        db.refresh(self.draft)
        self.tokenized_id = self.tokenized.id
        self.issuer_token = create_access_token(self.issuer, db)
        self.investor_token = create_access_token(self.investor, db)
        db.close()

    def tearDown(self):
        app.dependency_overrides.clear()
        self.engine.dispose()
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def test_public_assets_hides_drafts_and_requires_no_auth(self):
        res = self.client.get("/assets/public")
        self.assertEqual(res.status_code, 200)
        items = res.json()
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["symbol"], "LMR")
        self.assertEqual(item["cover_url"], "/properties/apartment.jpg")
        self.assertEqual(item["valuation"], "2500000000000")
        self.assertNotIn("issuer_id", item)

    def test_cover_upload_validation_and_public_serving(self):
        # Investor cannot upload cover
        res = self.client.post(
            f"/assets/{self.tokenized_id}/cover",
            headers={"Authorization": f"Bearer {self.investor_token}"},
            files={"file": ("cover.jpg", b"\xff\xd8\xff\xe0test", "image/jpeg")},
        )
        self.assertEqual(res.status_code, 403)

        # Reject unsupported MIME
        res = self.client.post(
            f"/assets/{self.tokenized_id}/cover",
            headers={"Authorization": f"Bearer {self.issuer_token}"},
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        self.assertEqual(res.status_code, 400)

        # Reject > 5MB
        res = self.client.post(
            f"/assets/{self.tokenized_id}/cover",
            headers={"Authorization": f"Bearer {self.issuer_token}"},
            files={"file": ("huge.jpg", b"x" * (5 * 1024 * 1024 + 1), "image/jpeg")},
        )
        self.assertEqual(res.status_code, 400)

        # Valid JPEG upload pins to IPFS and serves publicly
        fake_jpeg = b"\xff\xd8\xff\xe0FAKEJPEGDATA"
        with (
            patch("app.api.assets.add_bytes", return_value="QmFakeCoverCid123456"),
            patch("app.api.assets.cat", return_value=fake_jpeg),
        ):
            res = self.client.post(
                f"/assets/{self.tokenized_id}/cover",
                headers={"Authorization": f"Bearer {self.issuer_token}"},
                files={"file": ("penthouse.jpg", fake_jpeg, "image/jpeg")},
            )
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["cover_cid"], "QmFakeCoverCid123456")
            self.assertEqual(body["cover_url"], f"/assets/{self.tokenized_id}/cover?v=QmFakeCoverC")

            # Public GET /assets/{id}/cover works without Authorization
            img_res = self.client.get(f"/assets/{self.tokenized_id}/cover")
            self.assertEqual(img_res.status_code, 200)
            self.assertEqual(img_res.content, fake_jpeg)
            self.assertEqual(img_res.headers["content-type"], "image/jpeg")

            # Public list now returns the custom cover URL
            pub_res = self.client.get("/assets/public")
            self.assertEqual(pub_res.json()[0]["cover_url"], f"/assets/{self.tokenized_id}/cover?v=QmFakeCoverC")

    def test_demo_seed_route_wiring(self):
        fake = {"ok": True, "already_seeded": False, "created": ["LMR", "TTM", "VHR"], "counts": {"properties": 3}}
        with patch("app.services.demo_seed.seed_demo_scenario", return_value=fake):
            res = self.client.post("/system/demo-seed")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["created"], ["LMR", "TTM", "VHR"])


if __name__ == "__main__":
    unittest.main()
