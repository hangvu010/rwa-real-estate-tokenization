from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(128))
    role_label: Mapped[str] = mapped_column(String(32))  # admin|issuer|compliance|investor
    address: Mapped[str] = mapped_column(String(42), unique=True)
    password: Mapped[str] = mapped_column(String(128), default="lab")  # lab plaintext ok week1
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    sessions: Mapped[list["Session"]] = relationship(back_populates="user")
    kyc_applications: Mapped[list["KycApplication"]] = relationship(back_populates="user")


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    token_jti: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)

    user: Mapped[User] = relationship(back_populates="sessions")


class KycApplication(Base):
    __tablename__ = "kyc_applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    full_name: Mapped[str] = mapped_column(String(256))
    id_number: Mapped[str] = mapped_column(String(64))
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="pending")  # pending|approved|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)

    user: Mapped[User] = relationship(back_populates="kyc_applications")


class RealEstate(Base):
    __tablename__ = "real_estates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(256))
    subtype: Mapped[str] = mapped_column(String(64))  # apartment|land|building
    location: Mapped[str] = mapped_column(String(512))
    description: Mapped[str] = mapped_column(Text, default="")
    area_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    legal_status: Mapped[str] = mapped_column(String(512), default="")
    metadata_uri: Mapped[str] = mapped_column(String(512), default="")
    metadata_cid: Mapped[str] = mapped_column(String(128), default="")
    metadata_sha256: Mapped[str] = mapped_column(String(80), default="")
    token_address: Mapped[str | None] = mapped_column(String(42), nullable=True)
    symbol: Mapped[str] = mapped_column(String(16))
    issuer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    create_tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PropertyDocument(Base):
    __tablename__ = "property_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    real_estate_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"))
    filename: Mapped[str] = mapped_column(String(256))
    cid: Mapped[str] = mapped_column(String(128))
    sha256: Mapped[str] = mapped_column(String(80))
    content_type: Mapped[str] = mapped_column(String(128), default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PrimarySaleRow(Base):
    __tablename__ = "primary_sales"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    real_estate_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), unique=True)
    seller_address: Mapped[str] = mapped_column(String(42))
    price_per_token: Mapped[str] = mapped_column(String(80))
    inventory: Mapped[str] = mapped_column(String(80))
    proceeds_receiver: Mapped[str] = mapped_column(String(42))
    open: Mapped[bool] = mapped_column(Boolean, default=True)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MarketListing(Base):
    __tablename__ = "market_listings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chain_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    seller_address: Mapped[str] = mapped_column(String(42))
    real_estate_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"))
    token_address: Mapped[str] = mapped_column(String(42))
    amount: Mapped[str] = mapped_column(String(80))
    remaining: Mapped[str] = mapped_column(String(80))
    price_per_token: Mapped[str] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    list_tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AuditSign(Base):
    __tablename__ = "audit_signs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    role_label: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(64))
    contract: Mapped[str] = mapped_column(String(64))
    tx_hash: Mapped[str] = mapped_column(String(66))
    payload: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


def make_engine():
    settings = get_settings()
    connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
    return create_engine(settings.database_url, connect_args=connect_args)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
