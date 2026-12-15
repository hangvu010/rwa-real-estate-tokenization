#!/usr/bin/env python3
"""Seed lab users mapped to the operator / investor keys (Anvil accounts 0–4 in lab mode).

Idempotent: a re-run updates the existing row (matched by username, or by
address if that wallet is already stored) instead of inserting another.
This script does not insert KYC applications and does not send transactions,
so running it again cannot duplicate on-chain whitelist entries.
"""

import os

from eth_account import Account
from web3 import Web3

from app.core.config import get_settings
from app.models.db import Base, SessionLocal, User, engine
from app.services.crypto import hash_password

LAB_USERS = [
    ("admin", "Admin Lab", "admin", "admin_private_key"),
    ("issuer", "Issuer Lab", "issuer", "issuer_private_key"),
    ("compliance", "Compliance Lab", "compliance", "compliance_private_key"),
    ("investorA", "Investor A", "investor", "investor_a_private_key"),
    ("investorB", "Investor B", "investor", "investor_b_private_key"),
]


def _app_role_lab_accounts(settings) -> list[tuple[str, str, str, str]]:
    """Return deterministic lab accounts for the 3 P1-08 roles (appraiser, property_manager, auditor)."""
    appraiser_keys = [k.strip() for k in (getattr(settings, "appraiser_private_keys", "") or "").split(",") if k.strip()]
    appraiser_pk = appraiser_keys[0] if appraiser_keys else Web3.keccak(text="dia-so-lab-appraiser").hex()
    pm_pk = Web3.keccak(text="dia-so-lab-property-manager").hex()
    auditor_pk = Web3.keccak(text="dia-so-lab-auditor").hex()
    return [
        ("appraiser", "Thẩm định viên Lab", "appraiser", Account.from_key(appraiser_pk).address),
        ("property_manager", "Quản lý vận hành Lab", "property_manager", Account.from_key(pm_pk).address),
        ("auditor", "Kiểm toán Lab", "auditor", Account.from_key(auditor_pk).address),
    ]


def upsert_lab_user(db, username: str, display: str, role: str, address: str, password: str) -> str:
    """Only a salted hash is stored (no plaintext column since migration 0010)."""
    password_hash = hash_password(password)
    existing = db.query(User).filter(User.username == username).one_or_none()
    if existing is None:
        existing = db.query(User).filter(User.address == address).one_or_none()
    if existing is not None:
        existing.username = username
        existing.display_name = display
        existing.role_label = role
        existing.address = address
        existing.password_hash = password_hash
        return "updated"
    db.add(
        User(
            username=username,
            display_name=display,
            role_label=role,
            address=address,
            password_hash=password_hash,
        )
    )
    return "created"


def seed_lab_users(db, settings, password: str) -> tuple[int, int]:
    created = updated = 0
    accounts: list[tuple[str, str, str, str]] = [
        (username, display, role, Account.from_key(getattr(settings, key_attr)).address)
        for username, display, role, key_attr in LAB_USERS
    ]
    if settings.lab_mode:
        accounts.extend(_app_role_lab_accounts(settings))
    for username, display, role, address in accounts:
        action = upsert_lab_user(db, username, display, role, address, password)
        if action == "created":
            created += 1
        else:
            updated += 1
    db.commit()
    for username, _, _, _ in accounts:
        count = db.query(User).filter(User.username == username).count()
        if count != 1:
            raise SystemExit(f"seed failed: expected 1 row for {username}, found {count}")
    return created, updated


def fund_lab_appraisers(db) -> None:
    """Lab only: give appraiser wallets a little ETH so they can relay signed appraisals from their
    browser wallet (S2: the lab appraiser had 0 ETH and the relay failed). Best effort."""
    try:
        from app.services.chain import top_up_gas

        for u in db.query(User).filter(User.role_label == "appraiser").all():
            if top_up_gas(u.address):
                print(f"  funded gas for appraiser {u.username} {u.address}")
    except Exception as exc:  # noqa: BLE001 - chain may be down; seeding users still succeeds
        print(f"  appraiser gas top-up skipped: {exc}")


def main() -> None:
    Base.metadata.create_all(bind=engine)
    settings = get_settings()
    # Password of the seeded accounts. Lab mode keeps the documented "lab" password; outside lab
    # mode SEED_PASSWORD must be set (at least 12 characters), it is hashed and never printed.
    password = os.environ.get("SEED_PASSWORD", "")
    if not password:
        if not settings.lab_mode:
            raise SystemExit("seed: set SEED_PASSWORD (>= 12 chars) or LAB_MODE=true for the lab demo")
        password = "lab"
    elif not settings.lab_mode and len(password) < 12:
        raise SystemExit("seed: SEED_PASSWORD must be at least 12 characters outside lab mode")
    db = SessionLocal()
    try:
        created, updated = seed_lab_users(db, settings, password)
        if settings.lab_mode:
            fund_lab_appraisers(db)
        print(f"Seeded lab users (created={created} updated={updated}):")
        for u in db.query(User).order_by(User.id):
            print(f"  {u.username:18} {u.role_label:16} {u.address}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
