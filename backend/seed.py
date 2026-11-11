#!/usr/bin/env python3
"""Seed lab users mapped to Anvil accounts 0–4.

Idempotent: a re-run updates the existing row (matched by username, or by
address if that wallet is already stored) instead of inserting another.
This script does not insert KYC applications and does not send transactions,
so running it again cannot duplicate on-chain whitelist entries.
"""

from eth_account import Account

from app.core.config import get_settings
from app.models.db import Base, SessionLocal, User, engine

LAB_USERS = [
    ("admin", "Admin Lab", "admin", "admin_private_key"),
    ("issuer", "Issuer Lab", "issuer", "issuer_private_key"),
    ("compliance", "Compliance Lab", "compliance", "compliance_private_key"),
    ("investorA", "Investor A", "investor", "investor_a_private_key"),
    ("investorB", "Investor B", "investor", "investor_b_private_key"),
]


def upsert_lab_user(db, username: str, display: str, role: str, address: str) -> str:
    existing = db.query(User).filter(User.username == username).one_or_none()
    if existing is None:
        existing = db.query(User).filter(User.address == address).one_or_none()
    if existing is not None:
        existing.username = username
        existing.display_name = display
        existing.role_label = role
        existing.address = address
        existing.password = "lab"
        return "updated"
    db.add(
        User(
            username=username,
            display_name=display,
            role_label=role,
            address=address,
            password="lab",
        )
    )
    return "created"


def main() -> None:
    Base.metadata.create_all(bind=engine)
    settings = get_settings()
    db = SessionLocal()
    created = updated = 0
    try:
        for username, display, role, key_attr in LAB_USERS:
            pk = getattr(settings, key_attr)
            address = Account.from_key(pk).address
            action = upsert_lab_user(db, username, display, role, address)
            if action == "created":
                created += 1
            else:
                updated += 1
        db.commit()
        for username, _, _, _ in LAB_USERS:
            count = db.query(User).filter(User.username == username).count()
            if count != 1:
                raise SystemExit(f"seed failed: expected 1 row for {username}, found {count}")
        print(f"Seeded lab users (created={created} updated={updated}):")
        for u in db.query(User).order_by(User.id):
            print(f"  {u.username:12} {u.role_label:12} {u.address}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
