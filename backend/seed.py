#!/usr/bin/env python3
"""Seed lab users mapped to Anvil accounts 0–4."""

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


def main() -> None:
    Base.metadata.create_all(bind=engine)
    settings = get_settings()
    db = SessionLocal()
    try:
        for username, display, role, key_attr in LAB_USERS:
            pk = getattr(settings, key_attr)
            address = Account.from_key(pk).address
            existing = db.query(User).filter(User.username == username).first()
            if existing:
                existing.address = address
                existing.role_label = role
                existing.display_name = display
                existing.password = "lab"
            else:
                db.add(
                    User(
                        username=username,
                        display_name=display,
                        role_label=role,
                        address=address,
                        password="lab",
                    )
                )
        db.commit()
        print("Seeded lab users:")
        for u in db.query(User).order_by(User.id):
            print(f"  {u.username:12} {u.role_label:12} {u.address}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
