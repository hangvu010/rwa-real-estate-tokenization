"""Default secrets and password storage (no chain, temporary SQLite DB).

Outside lab mode the backend must refuse to start with a missing or public secret; in lab mode
it fills the public Anvil keys so the demo still runs. Passwords exist only as salted hashes."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import ANVIL_PUBLIC_KEYS, Settings, get_settings
from app.main import app
from app.models.db import Base, User, get_db
from app.services.crypto import verify_password

STRONG = {
    "jwt_secret": "x" * 48,
    "pii_enc_key": "11" * 32,
    "admin_private_key": "0x" + "a1" * 32,
    "issuer_private_key": "0x" + "a2" * 32,
    "compliance_private_key": "0x" + "a3" * 32,
}


def _prod(**over):
    return Settings(_env_file=None, lab_mode=False, **{**STRONG, **over})


class ProductionSecretsTest(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.pop(k) for k in list(os.environ) if k in {
            "LAB_MODE", "JWT_SECRET", "ADMIN_PRIVATE_KEY", "ISSUER_PRIVATE_KEY", "COMPLIANCE_PRIVATE_KEY",
            "PII_ENC_KEY", "INVESTOR_A_PRIVATE_KEY", "INVESTOR_B_PRIVATE_KEY", "EXTRA_LAB_KEYS"}}

    def tearDown(self):
        os.environ.update(self._saved)

    def test_missing_jwt_secret_fails_fast(self):
        with self.assertRaises(ValidationError) as cm:
            Settings(_env_file=None, lab_mode=False, **{k: v for k, v in STRONG.items() if k != "jwt_secret"})
        self.assertIn("JWT_SECRET", str(cm.exception))

    def test_lab_jwt_secret_rejected(self):
        with self.assertRaises(ValidationError):
            _prod(jwt_secret="lab-only-change-me")

    def test_short_jwt_secret_rejected(self):
        with self.assertRaises(ValidationError):
            _prod(jwt_secret="short")

    def test_missing_operator_key_fails_fast(self):
        with self.assertRaises(ValidationError) as cm:
            Settings(_env_file=None, lab_mode=False, **{k: v for k, v in STRONG.items() if k != "issuer_private_key"})
        self.assertIn("ISSUER_PRIVATE_KEY", str(cm.exception))

    def test_public_anvil_key_rejected(self):
        with self.assertRaises(ValidationError):
            _prod(admin_private_key=ANVIL_PUBLIC_KEYS[0])

    def test_missing_pii_key_fails_fast(self):
        with self.assertRaises(ValidationError):
            _prod(pii_enc_key="")

    def test_strong_settings_load_without_lab_keys(self):
        s = _prod()
        self.assertFalse(s.lab_mode)
        self.assertEqual(s.investor_a_private_key, "")
        self.assertEqual(s.extra_lab_keys, "")
        self.assertEqual(s.board_private_keys, "")
        self.assertFalse(s.lab_show_otp)


class LabModeTest(unittest.TestCase):
    def test_lab_mode_fills_public_defaults(self):
        s = Settings(_env_file=None, lab_mode=True)
        self.assertEqual(s.admin_private_key, ANVIL_PUBLIC_KEYS[0])
        self.assertTrue(s.jwt_secret)
        self.assertTrue(s.extra_lab_keys)

    def test_lab_mode_keeps_explicit_values(self):
        s = Settings(_env_file=None, lab_mode=True, jwt_secret="y" * 40)
        self.assertEqual(s.jwt_secret, "y" * 40)


class PasswordStorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        os.unlink(self.tmp.name)

    def test_user_table_has_no_plaintext_column(self):
        self.assertNotIn("password", User.__table__.columns)

    def test_seeded_lab_user_stores_only_a_hash(self):
        import seed

        db = self.Session()
        seed.upsert_lab_user(db, "admin", "Admin", "admin", "0x" + "01" * 20, "lab")
        db.commit()
        u = db.query(User).filter_by(username="admin").one()
        self.assertNotEqual(u.password_hash, "lab")
        self.assertTrue(verify_password("lab", u.password_hash))
        db.close()
        r = self.client.post("/auth/login", json={"username": "admin", "password": "lab"})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        self.assertEqual(r.status_code, 401)

    def test_user_without_hash_cannot_log_in(self):
        db = self.Session()
        db.add(User(username="nohash", display_name="n", role_label="investor", address="0x" + "02" * 20))
        db.commit()
        db.close()
        r = self.client.post("/auth/login", json={"username": "nohash", "password": ""})
        self.assertEqual(r.status_code, 401)

    def test_login_requires_a_password(self):
        r = self.client.post("/auth/login", json={"username": "admin"})
        self.assertEqual(r.status_code, 422)


class AccountListTest(unittest.TestCase):
    def test_account_list_hidden_outside_lab_mode(self):
        get_settings.cache_clear()
        old = os.environ.get("LAB_MODE")
        # A developer's local .env may hold the public lab keys; env vars outrank it, so blank them.
        lab_only = ("INVESTOR_A_PRIVATE_KEY", "INVESTOR_B_PRIVATE_KEY", "EXTRA_LAB_KEYS",
                    "BOARD_PRIVATE_KEYS", "APPRAISER_PRIVATE_KEYS")
        env = {k: os.environ.get(k) for k in ("JWT_SECRET", "PII_ENC_KEY", "ADMIN_PRIVATE_KEY",
                                              "ISSUER_PRIVATE_KEY", "COMPLIANCE_PRIVATE_KEY", *lab_only)}
        os.environ["LAB_MODE"] = "false"
        for k, v in STRONG.items():
            os.environ[k.upper()] = v
        for k in lab_only:
            os.environ[k] = ""
        try:
            r = TestClient(app).get("/auth/accounts")
            self.assertEqual(r.status_code, 404)
        finally:
            os.environ["LAB_MODE"] = old or "true"
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            get_settings.cache_clear()


class PlaintextMigrationTest(unittest.TestCase):
    def test_0010_hashes_and_drops_plaintext(self):
        from alembic import command
        from alembic.config import Config

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        old = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = f"sqlite:///{tmp.name}"
        get_settings.cache_clear()
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cfg = Config(os.path.join(here, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(here, "alembic"))
        try:
            command.upgrade(cfg, "0009")
            con = sqlite3.connect(tmp.name)
            con.execute(
                "INSERT INTO users (username, display_name, role_label, address, password, created_at) "
                "VALUES ('investorA', 'A', 'investor', '0x90F79bf6EB2c4f870365E785982E1f101E93b906', 'lab', "
                "'2026-12-01 00:00:00')"
            )
            con.commit()
            con.close()
            command.upgrade(cfg, "head")
            con = sqlite3.connect(tmp.name)
            cols = [r[1] for r in con.execute("PRAGMA table_info(users)")]
            (stored,) = con.execute("SELECT password_hash FROM users WHERE username='investorA'").fetchone()
            con.close()
            self.assertNotIn("password", cols)
            self.assertTrue(verify_password("lab", stored))
        finally:
            if old is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = old
            get_settings.cache_clear()
            os.unlink(tmp.name)


if __name__ == "__main__":
    unittest.main()
