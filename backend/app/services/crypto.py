"""Password hashing and AES-256-GCM for personal data kept off-chain (CCCD numbers)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings

_PBKDF2_ROUNDS = 210_000
_AAD = b"ttcs-rwa:cccd:v1"


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, rounds, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds))
    return hmac.compare_digest(digest.hex(), digest_hex)


def _key() -> bytes:
    raw = get_settings().pii_enc_key.strip()
    if raw:
        try:
            key = bytes.fromhex(raw.removeprefix("0x"))
        except ValueError:
            key = base64.b64decode(raw)
        if len(key) != 32:
            raise ValueError("PII_ENC_KEY phải là 32 byte (64 ký tự hex hoặc base64)")
        return key
    # Lab fallback: derive a stable key from JWT_SECRET so a restart can still decrypt.
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"ttcs-rwa-pii", info=b"aes-256-gcm").derive(
        get_settings().jwt_secret.encode("utf-8")
    )


def encrypt_pii(plaintext: str) -> str:
    """AES-256-GCM; returns 'v1:' + base64(nonce12 || ciphertext+tag)."""
    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, plaintext.encode("utf-8"), _AAD)
    return "v1:" + base64.b64encode(nonce + ct).decode("ascii")


def decrypt_pii(token: str) -> str:
    if not token.startswith("v1:"):
        raise ValueError("unknown PII format")
    blob = base64.b64decode(token[3:])
    return AESGCM(_key()).decrypt(blob[:12], blob[12:], _AAD).decode("utf-8")


def mask_tail(value: str, keep: int = 4) -> str:
    value = value.strip()
    return "•" * max(len(value) - keep, 0) + value[-keep:]


_AAD_BLOB = b"ttcs-rwa:blob:v1"


def encrypt_bytes(data: bytes, *, aad: bytes = _AAD_BLOB) -> str:
    """AES-256-GCM over raw bytes (optional at-rest image). Same key as CCCD numbers."""
    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, data, aad)
    return "v1:" + base64.b64encode(nonce + ct).decode("ascii")


def decrypt_bytes(token: str, *, aad: bytes = _AAD_BLOB) -> bytes:
    if not token.startswith("v1:"):
        raise ValueError("unknown PII format")
    blob = base64.b64decode(token[3:])
    return AESGCM(_key()).decrypt(blob[:12], blob[12:], aad)
