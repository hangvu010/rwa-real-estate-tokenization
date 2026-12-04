"""Features ported from the teammate repo, unit part (no chain, temporary SQLite DB):
notifications, self-registration with encrypted CCCD, payment OTP, draft deletion,
CSV export, the .docx deed and the role gates of the new endpoints."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.dividends import pro_rata
from app.main import app
from app.models.db import (
    AuditSign,
    Base,
    EmailLog,
    KycApplication,
    Notification,
    PaymentOtp,
    RealEstate,
    User,
    get_db,
)
from app.services import otp as otp_service
from app.services.auth import get_current_user
from app.services.chain import extra_lab_addresses
from app.services.crypto import decrypt_pii, encrypt_pii, hash_password, verify_password
from app.services.docx_service import docx_bytes_to_html, generate_legal_deed_docx, is_docx_bytes
from app.services.notify import notify


class DbCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db = self.Session()

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)
        self.users = {}
        for i, (name, role) in enumerate(
            [("admin", "admin"), ("issuer", "issuer"), ("compliance", "compliance"), ("investorA", "investor"),
             ("investorB", "investor")]
        ):
            u = User(username=name, display_name=name, role_label=role, address="0x" + f"{i + 1:040x}", password="lab")
            self.db.add(u)
            self.db.commit()
            self.users[name] = u.id

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def as_user(self, name: str):
        uid = self.users[name]

        def _me():
            s = self.Session()
            try:
                return s.get(User, uid)
            finally:
                s.close()

        app.dependency_overrides[get_current_user] = _me


class Notifications(DbCase):
    def test_list_read_and_isolation(self):
        notify(self.db, self.users["investorA"], "kyc", "A1", "m1")
        notify(self.db, self.users["investorA"], "trade", "A2", "m2", tx_hash="0x" + "ab" * 32)
        notify(self.db, self.users["investorB"], "kyc", "B1", "m3")
        self.as_user("investorA")
        body = self.client.get("/notifications").json()
        self.assertEqual(body["unread_count"], 2)
        self.assertEqual([i["title"] for i in body["items"]], ["A2", "A1"])
        first = body["items"][0]["id"]
        self.assertEqual(self.client.post(f"/notifications/{first}/read").status_code, 200)
        self.assertEqual(self.client.get("/notifications").json()["unread_count"], 1)
        # B's notification is invisible to A.
        b_id = self.db.query(Notification).filter(Notification.title == "B1").one().id
        self.assertEqual(self.client.post(f"/notifications/{b_id}/read").status_code, 404)
        self.assertEqual(self.client.post("/notifications/read-all").json()["updated"], 1)
        self.assertEqual(self.client.get("/notifications").json()["unread_count"], 0)

    def test_requires_login(self):
        app.dependency_overrides.pop(get_current_user, None)
        self.assertEqual(self.client.get("/notifications").status_code, 401)


class Crypto(unittest.TestCase):
    def test_aes_gcm_roundtrip_and_tamper(self):
        token = encrypt_pii("012345678901")
        self.assertTrue(token.startswith("v1:"))
        self.assertNotIn("012345678901", token)
        self.assertEqual(decrypt_pii(token), "012345678901")
        self.assertNotEqual(encrypt_pii("012345678901"), token)  # random nonce
        broken = token[:-4] + ("AAAA" if token[-4:] != "AAAA" else "BBBB")
        with self.assertRaises(Exception):
            decrypt_pii(broken)

    def test_password_hash(self):
        h = hash_password("secret-pass")
        self.assertTrue(h.startswith("pbkdf2_sha256$"))
        self.assertTrue(verify_password("secret-pass", h))
        self.assertFalse(verify_password("wrong", h))


class Registration(DbCase):
    BODY = {
        "username": "nguyenvana",
        "password": "matkhau123",
        "display_name": "Nguyễn Văn A",
        "email": "vana@example.com",
        "full_name": "Nguyễn Văn A",
        "cccd": "001203004567",
    }

    def test_register_gets_lab_wallet_and_encrypted_cccd(self):
        res = self.client.post("/auth/register", json=self.BODY)
        self.assertEqual(res.status_code, 200, res.text)
        user = res.json()["user"]
        self.assertEqual(user["role_label"], "investor")
        self.assertEqual(user["address"], extra_lab_addresses()[0])
        self.assertTrue(user["self_registered"])
        row = self.db.query(User).filter(User.username == "nguyenvana").one()
        self.assertNotIn("001203004567", row.cccd_enc)
        self.assertEqual(decrypt_pii(row.cccd_enc), "001203004567")
        self.assertNotEqual(row.password_hash, "matkhau123")
        kyc = self.db.query(KycApplication).filter(KycApplication.user_id == row.id).one()
        self.assertEqual(kyc.status, "pending")
        self.assertTrue(kyc.id_number.endswith("4567"))
        self.assertNotIn("0012030", kyc.id_number)
        self.assertEqual(decrypt_pii(kyc.id_number_enc), "001203004567")
        # compliance got a notification
        self.assertEqual(
            self.db.query(Notification).filter(Notification.user_id == self.users["compliance"]).count(), 1
        )
        # login with the password, not "lab"
        app.dependency_overrides.pop(get_current_user, None)
        self.assertEqual(
            self.client.post("/auth/login", json={"username": "nguyenvana", "password": "lab"}).status_code, 401
        )
        self.assertEqual(
            self.client.post("/auth/login", json={"username": "nguyenvana", "password": "matkhau123"}).status_code,
            200,
        )

    def test_validation_and_duplicates(self):
        for field, bad in [("cccd", "12345"), ("email", "nope"), ("password", "short"), ("username", "A")]:
            with self.subTest(field=field):
                res = self.client.post("/auth/register", json={**self.BODY, field: bad})
                self.assertEqual(res.status_code, 400, res.text)
        self.assertEqual(self.client.post("/auth/register", json=self.BODY).status_code, 200)
        self.assertEqual(self.client.post("/auth/register", json=self.BODY).status_code, 409)
        dup_mail = {**self.BODY, "username": "khac"}
        self.assertEqual(self.client.post("/auth/register", json=dup_mail).status_code, 409)

    def test_slots_run_out_after_five(self):
        for i in range(5):
            body = {**self.BODY, "username": f"user{i}", "email": f"u{i}@example.com"}
            self.assertEqual(self.client.post("/auth/register", json=body).status_code, 200)
        self.assertEqual(self.client.get("/auth/register/slots").json()["free"], 0)
        body = {**self.BODY, "username": "user9", "email": "u9@example.com"}
        res = self.client.post("/auth/register", json=body)
        self.assertEqual(res.status_code, 409)
        self.assertIn("#5–#9", res.json()["detail"])

    def test_reveal_cccd_is_compliance_only_and_audited(self):
        self.client.post("/auth/register", json=self.BODY)
        kyc_id = self.db.query(KycApplication).one().id
        self.as_user("admin")
        self.assertEqual(self.client.get(f"/kyc/{kyc_id}/identity").status_code, 403)
        self.as_user("compliance")
        res = self.client.get(f"/kyc/{kyc_id}/identity")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["id_number"], "001203004567")
        self.assertEqual(self.db.query(AuditSign).filter(AuditSign.action == "revealCccd").count(), 1)


class PaymentOtpFlow(DbCase):
    def _user(self, email: str | None):
        s = self.Session()
        u = s.get(User, self.users["investorA"])
        u.email = email
        s.commit()
        s.refresh(u)
        s.expunge(u)
        s.close()
        return u

    def test_required_modes(self):
        no_mail = SimpleNamespace(email=None)
        with_mail = SimpleNamespace(email="a@b.co")
        settings = otp_service.get_settings()
        old = settings.payment_otp
        try:
            settings.payment_otp = "auto"
            self.assertFalse(otp_service.otp_required(no_mail))
            self.assertTrue(otp_service.otp_required(with_mail))
            settings.payment_otp = "always"
            self.assertTrue(otp_service.otp_required(no_mail))
            settings.payment_otp = "off"
            self.assertFalse(otp_service.otp_required(with_mail))
        finally:
            settings.payment_otp = old

    def test_lab_mode_code_single_use(self):
        user = self._user("vana@example.com")
        out = otp_service.issue_otp(self.db, user, "PRIMARY_BUY", 7, 10, "Mua thử")
        self.assertEqual(out["delivery"], "lab")  # no SMTP in tests
        code = out["lab_code"]
        self.assertRegex(code, r"^\d{6}$")
        row = self.db.query(PaymentOtp).one()
        self.assertNotEqual(row.code_hash, code)
        self.assertEqual(self.db.query(EmailLog).filter(EmailLog.kind == "otp").count(), 1)
        kw = dict(tx_type="PRIMARY_BUY", target_id=7, amount=10, otp_id=out["otp_id"])
        with self.assertRaises(HTTPException) as ctx:
            otp_service.check_otp(self.db, user, **kw, otp_code=None if code == "000000" else "000000")
        self.assertIn("còn 4 lần", ctx.exception.detail)
        with self.assertRaises(HTTPException):  # different amount = different transaction
            otp_service.check_otp(self.db, user, **{**kw, "amount": 11}, otp_code=code)
        self.assertTrue(otp_service.check_otp(self.db, user, **kw, otp_code=code))
        with self.assertRaises(HTTPException) as ctx:
            otp_service.check_otp(self.db, user, **kw, otp_code=code)
        self.assertIn("đã dùng", ctx.exception.detail)

    def test_missing_code_and_lockout_and_expiry(self):
        user = self._user("vana@example.com")
        with self.assertRaises(HTTPException) as ctx:
            otp_service.check_otp(self.db, user, tx_type="MARKET_BUY", target_id=1, amount=1, otp_id=None, otp_code=None)
        self.assertEqual(ctx.exception.status_code, 428)
        out = otp_service.issue_otp(self.db, user, "MARKET_BUY", 1, 1, "x")
        wrong = "111111" if out["lab_code"] != "111111" else "222222"
        for _ in range(5):
            with self.assertRaises(HTTPException):
                otp_service.check_otp(self.db, user, tx_type="MARKET_BUY", target_id=1, amount=1,
                                      otp_id=out["otp_id"], otp_code=wrong)
        self.assertEqual(self.db.query(PaymentOtp).one().status, "locked")
        out = otp_service.issue_otp(self.db, user, "MARKET_BUY", 1, 1, "x")
        row = self.db.query(PaymentOtp).filter(PaymentOtp.public_id == out["otp_id"]).one()
        row.expires_at = datetime.utcnow() - timedelta(seconds=1)
        self.db.commit()
        with self.assertRaises(HTTPException) as ctx:
            otp_service.check_otp(self.db, user, tx_type="MARKET_BUY", target_id=1, amount=1,
                                  otp_id=out["otp_id"], otp_code=out["lab_code"])
        self.assertIn("hết hạn", ctx.exception.detail)

    def test_no_email_no_otp_needed(self):
        user = self._user(None)
        self.assertFalse(otp_service.check_otp(self.db, user, tx_type="PRIMARY_BUY", target_id=1, amount=1,
                                               otp_id=None, otp_code=None))


class Drafts(DbCase):
    def _draft(self, owner="issuer", token=None):
        row = RealEstate(title="Nháp", subtype="apartment", location="Q1", symbol="NHAP",
                         issuer_id=self.users[owner], status="tokenized" if token else "draft", token_address=token)
        self.db.add(row)
        self.db.commit()
        return row.id

    def test_create_and_delete_draft_is_audited(self):
        self.as_user("issuer")
        res = self.client.post("/assets/drafts", json={"title": "Căn hộ nháp", "subtype": "apartment",
                                                       "location": "Q7", "symbol": "CHN", "valuation": "1000000"})
        self.assertEqual(res.status_code, 200, res.text)
        draft = res.json()
        self.assertEqual(draft["status"], "draft")
        self.assertIsNone(draft["token_address"])
        self.assertEqual(draft["valuation"], "1000000")
        res = self.client.put(f"/assets/drafts/{draft['id']}", json={"title": "Sửa", "subtype": "land",
                                                                     "location": "Q7", "symbol": "CHN"})
        self.assertEqual(res.json()["title"], "Sửa")
        res = self.client.delete(f"/assets/{draft['id']}")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIsNone(self.db.get(RealEstate, draft["id"]))
        audit = self.db.query(AuditSign).filter(AuditSign.action == "deleteDraft").one()
        self.assertEqual(audit.contract, "off-chain")
        self.assertIn("Sửa", audit.payload)

    def test_tokenized_asset_cannot_be_deleted(self):
        asset_id = self._draft(token="0x" + "12" * 20)
        self.as_user("issuer")
        res = self.client.delete(f"/assets/{asset_id}")
        self.assertEqual(res.status_code, 409)
        self.assertIsNotNone(self.db.get(RealEstate, asset_id))

    def test_only_owner_issuer_and_drafts_hidden(self):
        asset_id = self._draft()
        self.as_user("investorA")
        self.assertEqual(self.client.delete(f"/assets/{asset_id}").status_code, 403)
        self.assertEqual(self.client.get("/assets").json(), [])
        self.assertEqual(self.client.get(f"/assets/{asset_id}").status_code, 404)
        self.as_user("issuer")
        self.assertEqual([a["id"] for a in self.client.get("/assets").json()], [asset_id])


class Exports(DbCase):
    def test_assets_csv_has_bom_and_header(self):
        self.db.add(RealEstate(title="Nhà phố Đà Nẵng", subtype="house", location="ĐN", symbol="NPDN",
                               issuer_id=self.users["issuer"], status="tokenized", token_address="0x" + "34" * 20,
                               valuation="2500000000"))
        self.db.commit()
        self.as_user("investorA")
        res = self.client.get("/export/assets.csv")
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/csv", res.headers["content-type"])
        self.assertIn("attachment", res.headers["content-disposition"])
        text = res.content.decode("utf-8")
        self.assertTrue(text.startswith("\ufeffid,title,symbol"))
        self.assertIn("Nhà phố Đà Nẵng", text)
        self.assertIn(",2500,", text)  # 2,500,000,000 raw = 2500 mUSDC

    def test_audit_csv_roles(self):
        self.as_user("investorA")
        self.assertEqual(self.client.get("/export/audit.csv").status_code, 403)
        self.as_user("compliance")
        self.assertEqual(self.client.get("/export/audit.csv").status_code, 200)


class NewRoleGates(DbCase):
    def test_refusals(self):
        cases = [
            ("admin", "POST", "/dividends/distribute", {"asset_id": 1, "total_amount": "1", "period_label": "Q4"}),
            ("investorA", "POST", "/dividends/distribute", {"asset_id": 1, "total_amount": "1", "period_label": "Q4"}),
            ("compliance", "POST", "/assets/1/valuation", {"valuation": "1"}),
            ("admin", "POST", "/assets/1/valuation", {"valuation": "1"}),
            ("investorA", "POST", "/assets/drafts", {"title": "x", "location": "x", "symbol": "X"}),
            ("investorA", "POST", "/system/reconcile", None),
            ("investorA", "GET", "/system/audit", None),
            ("admin", "POST", "/payments/otp", {"tx_type": "PRIMARY_BUY", "target_id": 1, "amount": "1"}),
            ("investorA", "POST", "/assets/1/documents/deed", None),
        ]
        for name, method, path, body in cases:
            with self.subTest(role=name, route=f"{method} {path}"):
                self.as_user(name)
                self.assertEqual(self.client.request(method, path, json=body).status_code, 403)


class DividendMath(unittest.TestCase):
    def test_pro_rata_floors_and_keeps_dust(self):
        split = pro_rata(100, {"a": 1, "b": 1, "c": 1})
        self.assertEqual([split[k][0] for k in "abc"], [33, 33, 33])
        self.assertEqual(split["a"][1], 3333)
        split = pro_rata(1_000_000, {"a": 75, "b": 25})
        self.assertEqual(split["a"], (750_000, 7500))
        self.assertEqual(split["b"], (250_000, 2500))
        self.assertLessEqual(sum(v[0] for v in pro_rata(10**9 + 7, {"x": 3, "y": 7, "z": 11}).values()), 10**9 + 7)
        self.assertEqual(pro_rata(5, {}), {})


class DocxDeed(unittest.TestCase):
    def test_deed_is_docx_and_html_is_escaped(self):
        data = generate_legal_deed_docx({"name": "<script>alert(1)</script> Căn hộ", "symbol": "XSS",
                                         "network_label": "Hyperledger Besu QBFT riêng (Chain ID: 2026)"})
        self.assertTrue(is_docx_bytes(data))
        html = docx_bytes_to_html(data)["html"]
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("Chain ID: 2026", html)
        self.assertNotIn("31337", html)


if __name__ == "__main__":
    unittest.main()
