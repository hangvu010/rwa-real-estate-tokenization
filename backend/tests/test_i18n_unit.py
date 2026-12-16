"""Unit tests for request-scoped VI/EN i18n, plain-language reverts, and notification localization."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.core.i18n import get_lang, parse_accept_language, tr, use_lang
from app.main import app
from app.models.db import Base, Notification, User, get_db
from app.services.auth import create_access_token
from app.services.chain import REVERT_MESSAGES, REVERT_SELECTORS, friendly_revert, revert_detail
from app.services.notify import notify, notify_address, notify_role


class TestAcceptLanguageParsing(unittest.TestCase):
    def test_defaults_to_vi(self):
        self.assertEqual(parse_accept_language(None), "vi")
        self.assertEqual(parse_accept_language(""), "vi")
        self.assertEqual(parse_accept_language("   "), "vi")
        self.assertEqual(parse_accept_language("fr-FR,fr;q=0.9"), "vi")

    def test_detects_en_and_vi_by_quality(self):
        self.assertEqual(parse_accept_language("en"), "en")
        self.assertEqual(parse_accept_language("en-US,en;q=0.9,vi;q=0.8"), "en")
        self.assertEqual(parse_accept_language("vi-VN,vi;q=0.9,en;q=0.8"), "vi")
        self.assertEqual(parse_accept_language("fr-FR,fr;q=0.9,en-GB;q=0.7"), "en")
        self.assertEqual(parse_accept_language("en;q=0.5,vi;q=0.9"), "vi")

    def test_use_lang_context_manager_and_tr(self):
        self.assertEqual(get_lang(), "vi")
        self.assertEqual(tr("Xin chào", "Hello"), "Xin chào")
        with use_lang("en"):
            self.assertEqual(get_lang(), "en")
            self.assertEqual(tr("Xin chào", "Hello"), "Hello")
        self.assertEqual(get_lang(), "vi")


class TestRevertLocalization(unittest.TestCase):
    def test_friendly_revert_vi_and_en_without_hex_selectors(self):
        from web3 import Web3

        sel_cap = "0x" + Web3.keccak(text="ForeignCapExceeded(uint256,uint256)")[:4].hex()
        sel_frozen = "0x" + Web3.keccak(text="BuyerFrozen(address)")[:4].hex()
        self.assertIn(sel_cap, REVERT_SELECTORS)
        self.assertIn(sel_frozen, REVERT_SELECTORS)

        with use_lang("vi"):
            msg_cap_vi = friendly_revert(f"execution reverted: custom error {sel_cap}")
            msg_frozen_vi = revert_detail("BuyerFrozen(address)")
        with use_lang("en"):
            msg_cap_en = friendly_revert(f"execution reverted: custom error {sel_cap}")
            msg_frozen_en = revert_detail("BuyerFrozen(address)")

        self.assertNotEqual(msg_cap_vi, msg_cap_en)
        self.assertNotEqual(msg_frozen_vi, msg_frozen_en)
        for text in (msg_cap_vi, msg_cap_en, msg_frozen_vi, msg_frozen_en):
            self.assertNotIn("[0x", text)
            self.assertNotIn(sel_cap, text)
            self.assertNotIn(sel_frozen, text)

    def test_no_revert_message_contains_hex_selector_or_raw_jargon(self):
        banned = re.compile(
            r"\b(ONCHAINID|EIP-712|ERC-3643|ERC-20|Merkle|AssetToken|OfferingEscrow|DocumentRegistry|"
            r"IdentityRegistry|ClaimIdentityRegistry|RiskAnchor|DividendDistributor|RedemptionVault|"
            r"ValuationOracle|OrderSettlement|ISSUER_ROLE|COMPLIANCE_ROLE|DEFAULT_ADMIN_ROLE|"
            r"forcedTransfer|mintWithLock|keccak256|Anvil|Besu QBFT)\b|\[0x",
            re.IGNORECASE,
        )
        for name, (vi_text, en_text) in REVERT_MESSAGES.items():
            self.assertTrue(vi_text.strip(), f"Empty VI text for {name}")
            self.assertTrue(en_text.strip(), f"Empty EN text for {name}")
            self.assertIsNone(banned.search(vi_text), f"Banned term in VI revert {name}: {vi_text}")
            self.assertIsNone(banned.search(en_text), f"Banned term in EN revert {name}: {en_text}")

    def test_call_failed_inner_selector_decoded_in_both_languages(self):
        from eth_abi import encode
        from web3 import Web3

        inner_sel = Web3.keccak(text="AccountFrozen(address)")[:4]
        outer_sel = Web3.keccak(text="CallFailed(uint256,bytes)")[:4]
        payload = "0x" + (outer_sel + encode(["uint256", "bytes"], [1, inner_sel])).hex()

        with use_lang("vi"):
            vi_msg = friendly_revert(f"execution reverted: {payload}")
        with use_lang("en"):
            en_msg = friendly_revert(f"execution reverted: {payload}")

        self.assertIn("tạm khóa", vi_msg.lower())
        self.assertIn("frozen", en_msg.lower())
        self.assertNotIn("[0x", vi_msg)
        self.assertNotIn("[0x", en_msg)


class TestApiAndNotificationsI18n(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        self.db_path = tmp.name
        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False},
            poolclass=NullPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db = self.Session()

        self.investor = User(
            username="inv_i18n",
            password_hash="not-a-valid-hash",
            display_name="Nhà đầu tư i18n",
            role_label="investor",
            address="0x0000000000000000000000000000000000000a01",
            email="inv_i18n@example.test",
        )
        self.compliance = User(
            username="comp_i18n",
            password_hash="not-a-valid-hash",
            display_name="Tuân thủ i18n",
            role_label="compliance",
            address="0x0000000000000000000000000000000000000a02",
            email="comp_i18n@example.test",
        )
        self.db.add_all([self.investor, self.compliance])
        self.db.commit()
        self.db.refresh(self.investor)
        self.db.refresh(self.compliance)

        def override_get_db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        self._prev_override = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.inv_token = create_access_token(self.investor, self.db)

    def tearDown(self):
        if self._prev_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = self._prev_override
        self.db.close()
        self.engine.dispose()
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_config_network_name_localized_and_plain(self):
        r_vi = self.client.get("/config", headers={"Accept-Language": "vi"})
        r_en = self.client.get("/config", headers={"Accept-Language": "en-US,en;q=0.9"})
        self.assertEqual(r_vi.status_code, 200)
        self.assertEqual(r_en.status_code, 200)
        name_vi = r_vi.json()["network_name"]
        name_en = r_en.json()["network_name"]
        self.assertNotEqual(name_vi, name_en)
        self.assertNotIn("Anvil", name_vi)
        self.assertNotIn("Anvil", name_en)
        self.assertNotIn("Besu QBFT", name_vi)
        self.assertNotIn("Besu QBFT", name_en)

    def test_http_exception_detail_follows_accept_language(self):
        r_vi = self.client.post(
            "/auth/login",
            json={"username": "no_such_user", "password": "wrong"},
            headers={"Accept-Language": "vi"},
        )
        r_en = self.client.post(
            "/auth/login",
            json={"username": "no_such_user", "password": "wrong"},
            headers={"Accept-Language": "en"},
        )
        self.assertEqual(r_vi.status_code, 401)
        self.assertEqual(r_en.status_code, 401)
        self.assertIn("Tên đăng nhập hoặc mật khẩu không đúng", r_vi.json()["detail"])
        self.assertIn("Incorrect username or password", r_en.json()["detail"])

        # Authenticated 404 on notification read
        headers_base = {"Authorization": f"Bearer {self.inv_token}"}
        n_vi = self.client.post("/notifications/999999/read", headers={**headers_base, "Accept-Language": "vi"})
        n_en = self.client.post("/notifications/999999/read", headers={**headers_base, "Accept-Language": "en"})
        self.assertEqual(n_vi.status_code, 404)
        self.assertEqual(n_en.status_code, 404)
        self.assertIn("Không tìm thấy thông báo", n_vi.json()["detail"])
        self.assertIn("Notification not found", n_en.json()["detail"])

    def test_notifications_i18n_and_legacy_fallback(self):
        # Row with full VI/EN
        notify(
            self.db,
            self.investor.id,
            "kyc",
            "Hồ sơ KYC đã được duyệt",
            "Ví của bạn đã được xác minh.",
            title_en="KYC application approved",
            message_en="Your wallet is now verified.",
        )
        # Legacy row with NULL title_en / message_en
        self.db.add(
            Notification(
                user_id=self.investor.id,
                category="info",
                title="Thông báo cũ",
                message="Nội dung cũ chưa có bản tiếng Anh.",
                title_en=None,
                message_en=None,
            )
        )
        self.db.commit()

        # Also test notify_address and notify_role persist English fields
        notify_address(
            self.db,
            self.investor.address,
            "market",
            "Khớp lệnh bán",
            "Bạn đã bán thành công.",
            title_en="Sell order filled",
            message_en="Your sell order completed.",
        )
        notify_role(
            self.db,
            "compliance",
            "kyc",
            "Hồ sơ mới",
            "Có hồ sơ mới chờ duyệt.",
            title_en="New application",
            message_en="A new application awaits review.",
        )

        headers = {"Authorization": f"Bearer {self.inv_token}"}
        res_vi = self.client.get("/notifications", headers={**headers, "Accept-Language": "vi"})
        res_en = self.client.get("/notifications", headers={**headers, "Accept-Language": "en-US"})
        self.assertEqual(res_vi.status_code, 200)
        self.assertEqual(res_en.status_code, 200)

        items_vi = res_vi.json()["items"]
        items_en = res_en.json()["items"]
        self.assertEqual(len(items_vi), 3)
        self.assertEqual(len(items_en), 3)

        # Newest first: market, legacy info, kyc
        self.assertEqual(items_vi[0]["title"], "Khớp lệnh bán")
        self.assertEqual(items_en[0]["title"], "Sell order filled")
        self.assertEqual(items_en[0]["message"], "Your sell order completed.")

        # Legacy fallback when title_en / message_en are None
        self.assertEqual(items_vi[1]["title"], "Thông báo cũ")
        self.assertEqual(items_en[1]["title"], "Thông báo cũ")
        self.assertEqual(items_en[1]["message"], "Nội dung cũ chưa có bản tiếng Anh.")

        self.assertEqual(items_vi[2]["title"], "Hồ sơ KYC đã được duyệt")
        self.assertEqual(items_en[2]["title"], "KYC application approved")
        self.assertEqual(items_en[2]["message"], "Your wallet is now verified.")

        # Check compliance role notification stored English columns
        comp_row = (
            self.db.query(Notification)
            .filter(Notification.user_id == self.compliance.id)
            .first()
        )
        self.assertIsNotNone(comp_row)
        self.assertEqual(comp_row.title_en, "New application")
        self.assertEqual(comp_row.message_en, "A new application awaits review.")


class TestNotificationMigration0027(unittest.TestCase):
    def test_alembic_upgrade_head_adds_notification_i18n_columns(self):
        from app.core.config import get_settings

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        db_path = tmp.name
        backend_dir = Path(__file__).resolve().parents[1]
        prev_db_url = os.environ.get("DATABASE_URL")
        try:
            os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
            get_settings.cache_clear()
            cfg = Config(str(backend_dir / "alembic.ini"))
            cfg.set_main_option("script_location", str(backend_dir / "alembic"))
            cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
            command.upgrade(cfg, "head")

            engine = create_engine(f"sqlite:///{db_path}", poolclass=NullPool)
            try:
                cols = {c["name"] for c in inspect(engine).get_columns("notifications")}
            finally:
                engine.dispose()
            self.assertIn("title_en", cols)
            self.assertIn("message_en", cols)
        finally:
            if prev_db_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_db_url
            get_settings.cache_clear()
            if os.path.exists(db_path):
                os.unlink(db_path)
