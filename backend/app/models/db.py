from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, create_engine, false, text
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
    # Salted PBKDF2-SHA256 hash only (app/services/crypto.py); no plaintext column since migration
    # 0010. A user without a hash cannot log in. Self-registered accounts also keep an email for
    # payment OTP / receipts and the CCCD encrypted with AES-256-GCM.
    password_hash: Mapped[str | None] = mapped_column(String(256), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True, index=True)
    full_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    cccd_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    cccd_last4: Mapped[str | None] = mapped_column(String(8), nullable=True)
    self_registered: Mapped[bool] = mapped_column(Boolean, default=False)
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
    # Masked for display (••••••••1234). The full number is only in id_number_enc (AES-256-GCM);
    # rows from before migration 0003 still hold the plain number here.
    id_number: Mapped[str] = mapped_column(String(64))
    id_number_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="pending")  # pending|approved|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    # Linked OCR extraction (CCCD front/back). Images themselves are not stored (or optional AES).
    ocr_extraction_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ocr_fields_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    ocr_attestation_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_attestation_sig: Mapped[str | None] = mapped_column(String(132), nullable=True)
    ocr_attestation_digest: Mapped[str | None] = mapped_column(String(66), nullable=True)
    # P1-04 onboarding wizard: draft|pending|… ; selfie encrypted at rest; questionnaire JSON.
    selfie_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    selfie_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    selfie_content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    questionnaire_json: Mapped[str | None] = mapped_column(Text, nullable=True)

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
    # draft (off-chain only, may be deleted) | tokenized (AssetToken deployed)
    status: Mapped[str] = mapped_column(String(32), default="tokenized")
    # Cache of AssetToken.valuation (raw mUSDC, 6 decimals); "" = not valued. The chain is the source.
    valuation: Mapped[str] = mapped_column(String(80), default="")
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
    # legal_deed = the .docx deed generated by the system (needs Issuer + Compliance EIP-712
    # signatures before a primary sale); supporting = any uploaded file.
    doc_type: Mapped[str] = mapped_column(String(32), default="supporting")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DocumentSignature(Base):
    """One EIP-712 signature: issuer_attest / compliance_review on a document, or a purchase_ack
    by an investor before a primary buy. The chain (DocumentRegistry) is the source of truth;
    this row keeps the exact typed data and signature so anyone can re-verify them off-chain."""

    __tablename__ = "document_signatures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    real_estate_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("property_documents.id"), nullable=True, index=True)
    signer_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    signer_address: Mapped[str] = mapped_column(String(42))
    purpose: Mapped[str] = mapped_column(String(32))  # issuer_attest|compliance_review|purchase_ack
    document_hash: Mapped[str] = mapped_column(String(66))  # 0x + sha256 of the file bytes
    cid: Mapped[str] = mapped_column(String(128), default="")
    digest: Mapped[str] = mapped_column(String(66), index=True)  # EIP-712 digest that was signed
    signature: Mapped[str] = mapped_column(String(132))  # 0x + r(32) s(32) v(1)
    typed_data_json: Mapped[str] = mapped_column(Text)
    nonce: Mapped[int] = mapped_column(Integer)
    deadline: Mapped[int] = mapped_column(Integer)
    amount: Mapped[str | None] = mapped_column(String(80), nullable=True)  # purchase_ack only
    price_per_token: Mapped[str | None] = mapped_column(String(80), nullable=True)
    signed_via: Mapped[str] = mapped_column(String(16), default="lab")  # lab (server key) | wallet
    # verified (checked off-chain) | onchain (DocumentRegistry tx mined) | used (ack spent by a buy)
    status: Mapped[str] = mapped_column(String(16), default="verified")
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    # Hash of confirmed OCR fields recorded alongside COMPLIANCE_REVIEW (off-chain column;
    # the on-chain DocumentAttestation struct is unchanged).
    ocr_fields_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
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
    # Marketplace fee (bps) fixed for this listing when it was created; taken from the seller's proceeds.
    fee_bps: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    list_tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WalletAction(Base):
    """A transaction an investor must send from their own wallet. The backend prepared it (target +
    calldata); POST /wallet/actions/{public_id}/confirm checks the mined tx matches, then runs the
    finalizer `kind` (indexing, notifications, receipts) with `context_json`."""

    __tablename__ = "wallet_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    contract: Mapped[str] = mapped_column(String(64))
    from_address: Mapped[str] = mapped_column(String(42))
    to_address: Mapped[str] = mapped_column(String(42))
    data: Mapped[str] = mapped_column(Text)
    context_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|done
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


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


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    category: Mapped[str] = mapped_column(String(32), default="system")  # kyc|freeze|trade|dividend|asset|system
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text, default="")
    title_en: Mapped[str | None] = mapped_column(String(160), nullable=True)
    message_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    link: Mapped[str | None] = mapped_column(String(256), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DividendDistribution(Base):
    __tablename__ = "dividend_distributions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    real_estate_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    token_address: Mapped[str] = mapped_column(String(42))
    period_label: Mapped[str] = mapped_column(String(120))
    notes: Mapped[str] = mapped_column(Text, default="")
    total_amount: Mapped[str] = mapped_column(String(80))  # raw mUSDC requested
    distributed_amount: Mapped[str] = mapped_column(String(80), default="0")  # sum of payouts (floor)
    snapshot_block: Mapped[int] = mapped_column(Integer)
    eligible_supply: Mapped[str] = mapped_column(String(80))  # raw token units held by paid holders
    recipients_count: Mapped[int] = mapped_column(Integer, default=0)
    excluded_json: Mapped[str] = mapped_column(Text, default="[]")
    # push: pending|done|partial. merkle: open (claim window) | closed (deadline passed) | reclaimed
    status: Mapped[str] = mapped_column(String(20), default="pending")
    distributed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # push = old per-holder MockUSDC.transfer; merkle = DividendDistributor (pull, Merkle proof)
    mode: Mapped[str] = mapped_column(String(16), default="push", server_default="push")
    onchain_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    distributor_address: Mapped[str | None] = mapped_column(String(42), nullable=True)
    merkle_root: Mapped[str | None] = mapped_column(String(66), nullable=True)
    deadline: Mapped[int | None] = mapped_column(Integer, nullable=True)  # unix seconds
    create_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    create_block: Mapped[int | None] = mapped_column(Integer, nullable=True)
    claimed_amount: Mapped[str] = mapped_column(String(80), default="0", server_default="0")
    reclaimed_amount: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reclaim_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    tree_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # OZ standard-v1 dump
    # P2-06: link to approved period report; withholding tax in bps (configurable, default 0).
    # Unique when set — one Merkle distribution per period report.
    period_report_id: Mapped[int | None] = mapped_column(
        ForeignKey("period_reports.id"), nullable=True, unique=True, index=True
    )
    tax_bps: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class DividendPayout(Base):
    __tablename__ = "dividend_payouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    distribution_id: Mapped[int] = mapped_column(ForeignKey("dividend_distributions.id"), index=True)
    investor_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    investor_address: Mapped[str] = mapped_column(String(42), index=True)
    balance: Mapped[str] = mapped_column(String(80))  # raw token units at the snapshot block
    share_bps: Mapped[int] = mapped_column(Integer, default=0)  # share of eligible supply, 1/10000
    amount: Mapped[str] = mapped_column(String(80))  # raw mUSDC (net for Merkle claim)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    # push: pending|paid|failed. merkle: claimable|claimed (tx_hash = claim tx)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    proof_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # merkle: ["0x..", ...]
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # P2-06 withholding breakdown (gross - tax = net); amount mirrors net_raw for Merkle.
    gross_raw: Mapped[str | None] = mapped_column(String(80), nullable=True)
    tax_raw: Mapped[str | None] = mapped_column(String(80), nullable=True)
    net_raw: Mapped[str | None] = mapped_column(String(80), nullable=True)


class GovernanceAsset(Base):
    """Governor + Timelock + PropertyRecord of one asset (AssetGovernanceFactory.GovernanceCreated)."""

    __tablename__ = "governance_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    real_estate_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), unique=True, index=True)
    token_address: Mapped[str] = mapped_column(String(42))
    governor_address: Mapped[str] = mapped_column(String(42), index=True)
    timelock_address: Mapped[str] = mapped_column(String(42))
    record_address: Mapped[str] = mapped_column(String(42))
    factory_address: Mapped[str] = mapped_column(String(42))
    create_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    create_block: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GovernanceProposal(Base):
    """Cache of a Governor proposal. The chain is the source: state and tallies are re-read live.

    P2-07 also stores off-chain motion workflow (draft → second → discussion → voting) on the same row.
    """

    __tablename__ = "governance_proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    real_estate_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    governor_address: Mapped[str] = mapped_column(String(42), index=True)
    proposal_id: Mapped[str] = mapped_column(String(80))  # uint256 as decimal string; motion:… before on-chain
    proposer: Mapped[str] = mapped_column(String(42))
    description: Mapped[str] = mapped_column(Text)
    targets_json: Mapped[str] = mapped_column(Text)
    values_json: Mapped[str] = mapped_column(Text)
    calldatas_json: Mapped[str] = mapped_column(Text)
    actions_json: Mapped[str] = mapped_column(Text, default="[]")  # decoded, human readable
    vote_start: Mapped[int] = mapped_column(Integer)  # snapshot block
    vote_end: Mapped[int] = mapped_column(Integer)  # last block of voting
    eta: Mapped[int | None] = mapped_column(Integer, nullable=True)  # unix seconds, after queue
    state: Mapped[str] = mapped_column(String(16), default="Pending")
    for_votes: Mapped[str] = mapped_column(String(80), default="0")
    against_votes: Mapped[str] = mapped_column(String(80), default="0")
    abstain_votes: Mapped[str] = mapped_column(String(80), default="0")
    create_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    create_block: Mapped[int | None] = mapped_column(Integer, nullable=True)
    queue_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    execute_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    cancel_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # P2-07 business templates / motion workflow
    template: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    stage: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    author_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    seconded_by: Mapped[str | None] = mapped_column(String(42), nullable=True)
    seconded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    second_deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    discussion_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    similarity_key: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)

    __table_args__ = (UniqueConstraint("governor_address", "proposal_id", name="uq_gov_proposal"),)


class ProposalComment(Base):
    """Public discussion comments on a governance motion (P2-07)."""

    __tablename__ = "proposal_comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_row_id: Mapped[int] = mapped_column(ForeignKey("governance_proposals.id"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProposalSecond(Base):
    """Token-holder seconds (ủng hộ) for a motion; first second advances the workflow."""

    __tablename__ = "proposal_seconds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_row_id: Mapped[int] = mapped_column(ForeignKey("governance_proposals.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    wallet: Mapped[str] = mapped_column(String(42))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("proposal_row_id", "user_id", name="uq_proposal_second"),)


class GovernanceVote(Base):
    __tablename__ = "governance_votes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_row_id: Mapped[int] = mapped_column(ForeignKey("governance_proposals.id"), index=True)
    voter: Mapped[str] = mapped_column(String(42), index=True)
    support: Mapped[int] = mapped_column(Integer)  # 0 against, 1 for, 2 abstain
    weight: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(Text, default="")
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    block_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("proposal_row_id", "voter", name="uq_gov_vote"),)


class MultisigTransaction(Base):
    """Cache of AdminMultisig.Submitted (+ what the backend meant by it). Confirmations and the
    executed flag are re-read from the chain."""

    __tablename__ = "multisig_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    multisig_address: Mapped[str] = mapped_column(String(42), index=True)
    tx_id: Mapped[int] = mapped_column(Integer)
    to_address: Mapped[str] = mapped_column(String(42))
    value: Mapped[str] = mapped_column(String(80), default="0")
    data: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    proposer: Mapped[str] = mapped_column(String(42))
    # pause | unpause | grant_role | revoke_role | emergency_revoke | cancel_proposal | custom ...
    action: Mapped[str] = mapped_column(String(40), default="custom")
    action_json: Mapped[str] = mapped_column(Text, default="{}")
    # Set when the multisig transaction schedules an operation on the AdminTimelock.
    timelock_op_id: Mapped[str | None] = mapped_column(String(66), nullable=True)
    timelock_call_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed: Mapped[bool] = mapped_column(Boolean, default=False)
    submit_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    execute_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    timelock_execute_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("multisig_address", "tx_id", name="uq_multisig_tx"),)


class EmailLog(Base):
    __tablename__ = "email_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    recipient: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(32))  # otp|receipt
    subject: Mapped[str] = mapped_column(String(255))
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    delivery: Mapped[str] = mapped_column(String(16))  # smtp|lab
    status: Mapped[str] = mapped_column(String(16), default="sent")  # sent|failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PaymentOtp(Base):
    __tablename__ = "payment_otps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    tx_type: Mapped[str] = mapped_column(String(20))  # PRIMARY_BUY|MARKET_BUY
    target_id: Mapped[int] = mapped_column(Integer)  # asset id (primary) or listing chain id (market)
    amount: Mapped[str] = mapped_column(String(80))
    code_hash: Mapped[str] = mapped_column(String(64))  # sha256(salt + code); never the code itself
    salt: Mapped[str] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|used|expired|locked
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ChainEvent(Base):
    """Indexed on-chain log. The chain is the source of truth; this table is a queryable cache."""

    __tablename__ = "chain_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chain_id: Mapped[int] = mapped_column(Integer)
    block_number: Mapped[int] = mapped_column(Integer, index=True)
    block_timestamp: Mapped[int] = mapped_column(Integer)
    tx_hash: Mapped[str] = mapped_column(String(66))
    log_index: Mapped[int] = mapped_column(Integer)
    contract: Mapped[str] = mapped_column(String(42))
    event_name: Mapped[str] = mapped_column(String(64), index=True)
    token_address: Mapped[str | None] = mapped_column(String(42), nullable=True, index=True)
    real_estate_id: Mapped[int | None] = mapped_column(ForeignKey("real_estates.id"), nullable=True, index=True)
    from_addr: Mapped[str | None] = mapped_column(String(42), nullable=True)
    to_addr: Mapped[str | None] = mapped_column(String(42), nullable=True)
    amount: Mapped[str | None] = mapped_column(String(80), nullable=True)
    cost: Mapped[str | None] = mapped_column(String(80), nullable=True)
    price_per_token: Mapped[str | None] = mapped_column(String(80), nullable=True)
    listing_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ChainSyncCursor(Base):
    __tablename__ = "chain_sync_cursors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cursor_key: Mapped[str] = mapped_column(String(96), unique=True)
    contract_address: Mapped[str] = mapped_column(String(42))
    last_block: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AmlAlert(Base):
    """A scored trade that the hybrid detector flagged. Compliance reviews; nothing auto-freezes."""

    __tablename__ = "aml_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("chain_events.id"), nullable=True)
    tx_hash: Mapped[str] = mapped_column(String(66))
    log_index: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))  # primary_buy|market_buy|p2p_transfer
    wallet: Mapped[str] = mapped_column(String(42), index=True)
    counterparty: Mapped[str | None] = mapped_column(String(42), nullable=True)
    real_estate_id: Mapped[int | None] = mapped_column(ForeignKey("real_estates.id"), nullable=True)
    token_address: Mapped[str | None] = mapped_column(String(42), nullable=True)
    amount: Mapped[str | None] = mapped_column(String(80), nullable=True)
    cost: Mapped[str | None] = mapped_column(String(80), nullable=True)
    price_per_token: Mapped[str | None] = mapped_column(String(80), nullable=True)
    block_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    block_timestamp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    risk_score: Mapped[float] = mapped_column(Float)  # 0-100, higher = riskier
    iforest_score: Mapped[float | None] = mapped_column(Float, nullable=True)  # decision_function (higher = more normal)
    rule_flags: Mapped[str] = mapped_column(Text, default="[]")
    feature_vector: Mapped[str] = mapped_column(Text, default="{}")
    contributions: Mapped[str] = mapped_column(Text, default="[]")
    model_version: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|dismissed|escalated|frozen
    reviewer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    anchor_tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AmlModelRun(Base):
    __tablename__ = "aml_model_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    model_version: Mapped[str] = mapped_column(String(64))
    n_train: Mapped[int] = mapped_column(Integer, default=0)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    trained_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)



class OcrExtraction(Base):
    """One OCR run on a CCCD image pair or a legal document.

    CCCD image bytes never go to IPFS or the chain. By default they are discarded after
    extraction; only SHA-256 of the file and the extracted fields (PII encrypted) remain.
    """

    __tablename__ = "ocr_extractions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))  # cccd | legal
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    kyc_application_id: Mapped[int | None] = mapped_column(ForeignKey("kyc_applications.id"), nullable=True, index=True)
    real_estate_id: Mapped[int | None] = mapped_column(ForeignKey("real_estates.id"), nullable=True, index=True)
    property_document_id: Mapped[int | None] = mapped_column(ForeignKey("property_documents.id"), nullable=True, index=True)
    image_sha256: Mapped[str] = mapped_column(String(80), default="")
    back_image_sha256: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Optional AES-256-GCM of the original image(s); empty when discarded after extraction.
    image_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    back_image_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_json: Mapped[str] = mapped_column(Text, default="{}")
    extracted_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # full PII JSON
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    raw_text: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    fields_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    engine: Mapped[str] = mapped_column(String(64), default="tesseract-vie")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|confirmed|discarded
    confirmed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)



class AiValuation(Base):
    """One run of the offline valuation model (0009)."""

    __tablename__ = "ai_valuations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    real_estate_id: Mapped[int | None] = mapped_column(ForeignKey("real_estates.id"), nullable=True, index=True)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    inputs_json: Mapped[str] = mapped_column(Text)
    estimate_vnd: Mapped[str] = mapped_column(String(40))
    low_vnd: Mapped[str] = mapped_column(String(40))
    high_vnd: Mapped[str] = mapped_column(String(40))
    estimate_usdc: Mapped[str] = mapped_column(String(80))
    low_usdc: Mapped[str] = mapped_column(String(80))
    high_usdc: Mapped[str] = mapped_column(String(80))
    vnd_per_usdc: Mapped[int] = mapped_column(Integer)
    contributions_json: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(String(64))
    model_hash: Mapped[str] = mapped_column(String(66))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Appraisal(Base):
    """EIP-712 Appraisal signed by a licensed appraiser (0009). Recorded ones are re-read from the chain."""

    __tablename__ = "appraisals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    real_estate_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    ai_valuation_id: Mapped[int | None] = mapped_column(ForeignKey("ai_valuations.id"), nullable=True)
    oracle_address: Mapped[str] = mapped_column(String(42))
    asset_address: Mapped[str] = mapped_column(String(42))
    appraiser: Mapped[str] = mapped_column(String(42))
    value_usdc: Mapped[str] = mapped_column(String(80))
    ai_estimate_usdc: Mapped[str] = mapped_column(String(80))
    ai_low_usdc: Mapped[str] = mapped_column(String(80))
    ai_high_usdc: Mapped[str] = mapped_column(String(80))
    model_hash: Mapped[str] = mapped_column(String(66))
    report_hash: Mapped[str] = mapped_column(String(66))
    report_cid: Mapped[str] = mapped_column(String(128), default="")
    issued_at: Mapped[int] = mapped_column(Integer)
    valid_until: Mapped[int] = mapped_column(Integer)
    nonce: Mapped[str] = mapped_column(String(80))
    signature: Mapped[str] = mapped_column(String(140))
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    relay_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    relayed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ---------------------------------------------------------------- P0 domain workflow (spec F2/F4/F1)
# State machines live in app/services/workflow.py; every state change writes a StateTransition row.


class AssetDossier(Base):
    """Asset onboarding dossier (hồ sơ tài sản). `state` follows the asset lifecycle machine:
    draft -> submitted -> legal_review (-> needs_info -> submitted) -> listing_review -> approved
    -> offering -> operating | offering_failed; operating -> liquidating -> closed; rejected."""

    __tablename__ = "asset_dossiers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    issuer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    state: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    title: Mapped[str] = mapped_column(String(256))
    subtype: Mapped[str] = mapped_column(String(64), default="")  # apartment|townhouse|land|office|building|…
    address: Mapped[str] = mapped_column(String(512), default="")
    area_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    # Step 1 extras (P1-03 wizard).
    province: Mapped[str] = mapped_column(String(128), default="")
    commune: Mapped[str] = mapped_column(String(128), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    land_area_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    floor_area_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    year_built: Mapped[int | None] = mapped_column(Integer, nullable=True)
    floors: Mapped[int | None] = mapped_column(Integer, nullable=True)
    condition: Mapped[str] = mapped_column(String(256), default="")
    # Giấy chứng nhận quyền sử dụng đất (GCN): number + SHA-256 of the scanned original.
    certificate_no: Mapped[str] = mapped_column(String(64), default="")
    certificate_sha256: Mapped[str] = mapped_column(String(64), default="")
    certificate_issue_no: Mapped[str] = mapped_column(String(64), default="")
    parcel_no: Mapped[str] = mapped_column(String(64), default="")
    map_sheet: Mapped[str] = mapped_column(String(64), default="")
    land_purpose: Mapped[str] = mapped_column(String(128), default="")
    land_term: Mapped[str] = mapped_column(String(128), default="")
    ownership_form: Mapped[str] = mapped_column(String(128), default="")
    owner_name: Mapped[str] = mapped_column(String(256), default="")
    # Issuer-side legal papers of the owner (step 3); separate from compliance LEGAL_CHECKLIST.
    owner_legal: Mapped[dict] = mapped_column(JSON, default=dict)
    # Compliance legal checklist: {item: {"passed": bool, "note": str}} (items in workflow.LEGAL_CHECKLIST).
    legal_checklist: Mapped[dict] = mapped_column(JSON, default=dict)
    # Independent valuation (raw mUSDC, 6 decimals) and its validity; "" = not valued yet.
    valuation_raw: Mapped[str] = mapped_column(String(80), default="")
    valuation_valid_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Step 5: ≥2 appraisers [{appraiser, value_raw, report_sha256, valid_until, signature}, …]
    appraisals_json: Mapped[list] = mapped_column(JSON, default=list)
    ai_valuation_raw: Mapped[str] = mapped_column(String(80), default="")
    max_supply_tokens: Mapped[int] = mapped_column(Integer, default=0)
    # Step 7 draft terms (collected before approval); Offering row is created after tokenize.
    terms_draft: Mapped[dict] = mapped_column(JSON, default=dict)
    expected_yield_bps: Mapped[int] = mapped_column(Integer, default=0)
    # Set when the approved dossier is tokenized (legacy real_estates row / AssetToken).
    real_estate_id: Mapped[int | None] = mapped_column(ForeignKey("real_estates.id"), nullable=True)
    token_address: Mapped[str | None] = mapped_column(String(42), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    spv: Mapped["Spv | None"] = relationship(back_populates="dossier", uselist=False)
    offerings: Mapped[list["Offering"]] = relationship(back_populates="dossier", order_by="Offering.id")
    documents: Mapped[list["DossierDocument"]] = relationship(
        back_populates="dossier", order_by="DossierDocument.id", cascade="all, delete-orphan",
    )


class DossierDocument(Base):
    """Files attached to a dossier before tokenization (PropertyDocument needs real_estate_id)."""

    __tablename__ = "dossier_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dossier_id: Mapped[int] = mapped_column(ForeignKey("asset_dossiers.id"), index=True)
    # photo | inspection | certificate | legal | other
    kind: Mapped[str] = mapped_column(String(32), default="other", index=True)
    filename: Mapped[str] = mapped_column(String(256))
    cid: Mapped[str] = mapped_column(String(128), default="")
    sha256: Mapped[str] = mapped_column(String(64))
    content_type: Mapped[str] = mapped_column(String(128), default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    dossier: Mapped[AssetDossier] = relationship(back_populates="documents")


class Spv(Base):
    """Special purpose vehicle that holds the title for one asset (GCN đứng tên SPV)."""

    __tablename__ = "spvs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dossier_id: Mapped[int] = mapped_column(ForeignKey("asset_dossiers.id"), unique=True)
    name: Mapped[str] = mapped_column(String(256))
    enterprise_code: Mapped[str] = mapped_column(String(32), default="")  # mã số doanh nghiệp
    registered_address: Mapped[str] = mapped_column(String(512), default="")
    charter_sha256: Mapped[str] = mapped_column(String(64), default="")
    wallet_address: Mapped[str | None] = mapped_column(String(42), nullable=True)  # proceeds receiver
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|registered
    charter_capital_raw: Mapped[str] = mapped_column(String(80), default="")
    representative_name: Mapped[str] = mapped_column(String(256), default="")
    transfer_contract_sha256: Mapped[str] = mapped_column(String(64), default="")
    spv_certificate_sha256: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    dossier: Mapped[AssetDossier] = relationship(back_populates="spv")


class Offering(Base):
    """Primary offering terms (mirror of OfferingEscrow.Terms) and its lifecycle:
    draft -> scheduled -> open (<-> paused) -> succeeded -> settled | failed; cancelled."""

    __tablename__ = "offerings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dossier_id: Mapped[int] = mapped_column(ForeignKey("asset_dossiers.id"), index=True)
    state: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    chain_offering_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price_raw: Mapped[str] = mapped_column(String(80), default="50000000")  # mUSDC per token, 6 decimals
    soft_cap_tokens: Mapped[int] = mapped_column(Integer)
    hard_cap_tokens: Mapped[int] = mapped_column(Integer)
    min_purchase_tokens: Mapped[int] = mapped_column(Integer, default=1)
    tier1_max_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tier2_max_tokens: Mapped[int] = mapped_column(Integer, default=0)
    opens_at: Mapped[datetime] = mapped_column(DateTime)
    closes_at: Mapped[datetime] = mapped_column(DateTime)
    announced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    foreign_only: Mapped[bool] = mapped_column(Boolean, default=False)  # NQ05 toggle, off by default
    fee_bps: Mapped[int] = mapped_column(Integer, default=0)
    retained_tokens: Mapped[int] = mapped_column(Integer, default=0)
    retained_lockup_days: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    dossier: Mapped[AssetDossier] = relationship(back_populates="offerings")


class InvestorProfile(Base):
    """Investor KYC tier and status (off-chain source for the ONCHAINID claims).
    kyc_status: none -> pending -> approved | rejected; approved -> expired | revoked; re-KYC -> pending.
    tier: 0 none, 1 phổ thông, 2 chuyên nghiệp. residency_country: ISO 3166 numeric (704 = VN)."""

    __tablename__ = "investor_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    kyc_status: Mapped[str] = mapped_column(String(16), default="none")
    tier: Mapped[int] = mapped_column(Integer, default=0)
    residency_country: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kyc_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rejection_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    onchain_identity: Mapped[str | None] = mapped_column(String(42), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class LinkedWallet(Base):
    """Secondary wallet linked (or requested to be linked) to an investor's ONCHAINID.

    Only Compliance can approve (registers on ClaimIdentityRegistry with the investor's existing
    Identity) or unlink (removes from ClaimIdentityRegistry). Historical rejected/unlinked rows
    are kept for auditability; a DB partial unique index enforces uniqueness for active rows
    (status IN ('pending', 'approving', 'approved', 'unlinking')).
    """

    __tablename__ = "linked_wallets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    address: Mapped[str] = mapped_column(String(42), index=True)
    address_lower: Mapped[str] = mapped_column(String(42))
    identity: Mapped[str | None] = mapped_column(String(42), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|approving|approved|unlinking|rejected|unlinked
    message: Mapped[str] = mapped_column(Text)
    signature: Mapped[str] = mapped_column(String(140))
    label: Mapped[str] = mapped_column(String(128), default="")
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    unlink_tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    unlinked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        Index(
            "uq_linked_wallets_active_address",
            "address_lower",
            unique=True,
            sqlite_where=text("status IN ('pending', 'approving', 'approved', 'unlinking')"),
            postgresql_where=text("status IN ('pending', 'approving', 'approved', 'unlinking')"),
        ),
    )


class LinkedWalletChallenge(Base):
    """Single-use, time-bounded EIP-191 ownership challenge for linking a secondary wallet."""

    __tablename__ = "linked_wallet_challenges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    address: Mapped[str] = mapped_column(String(42), index=True)
    identity: Mapped[str] = mapped_column(String(42))
    nonce: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    chain_id: Mapped[int] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StateTransition(Base):
    """Append-only audit log of state changes, hash-chained: entry_hash = sha256 over the row's
    fields and prev_hash (the previous row's entry_hash, "0"*64 for the first row)."""

    __tablename__ = "state_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(16), index=True)  # asset|offering|kyc|kyc_tier
    entity_id: Mapped[int] = mapped_column(Integer, index=True)
    from_state: Mapped[str] = mapped_column(String(32))
    to_state: Mapped[str] = mapped_column(String(32))
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor_role: Mapped[str] = mapped_column(String(16))  # user role, or "system" for chain outcomes
    reason: Mapped[str] = mapped_column(Text, default="")
    reason_code: Mapped[str] = mapped_column(String(64), default="")
    attachment_sha256: Mapped[str] = mapped_column(String(64), default="")
    tx_hash: Mapped[str] = mapped_column(String(66), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    prev_hash: Mapped[str] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64), unique=True)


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


class AuditAnchor(Base):
    """Head of the state-transition log anchored on RiskAnchor.anchorAudit (covers rows 1..entries)."""

    __tablename__ = "audit_anchors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    head: Mapped[str] = mapped_column(String(64))  # entry_hash of row #entries
    entries: Mapped[int] = mapped_column(Integer)
    last_transition_id: Mapped[int] = mapped_column(Integer)
    tx_hash: Mapped[str] = mapped_column(String(66), default="")
    contract_address: Mapped[str] = mapped_column(String(42), default="")
    anchored_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Order(Base):
    """Off-chain EIP-712 limit order for OrderSettlement (P2-02)."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    maker: Mapped[str] = mapped_column(String(42), index=True)
    maker_identity: Mapped[str | None] = mapped_column(String(42), nullable=True, index=True)
    asset_token: Mapped[str] = mapped_column(String(42), index=True)
    side: Mapped[str] = mapped_column(String(8))  # buy|sell
    amount_raw: Mapped[str] = mapped_column(String(80))
    filled_raw: Mapped[str] = mapped_column(String(80), default="0", server_default="0")
    price_raw: Mapped[str] = mapped_column(String(80))
    expiry: Mapped[int] = mapped_column(BigInteger)
    nonce: Mapped[int] = mapped_column(BigInteger)
    salt: Mapped[str] = mapped_column(String(80))
    order_hash: Mapped[str] = mapped_column(String(66), unique=True, index=True)
    signature: Mapped[str] = mapped_column(String(140))
    # open -> partially_filled -> filled | cancelled | expired | halted | failed
    status: Mapped[str] = mapped_column(String(24), default="open", server_default="open", index=True)
    pre_halt_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class OrderFill(Base):
    """Matched fill between one buy order and one sell order settled on OrderSettlement."""

    __tablename__ = "order_fills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    buy_order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    sell_order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    fill_amount_raw: Mapped[str] = mapped_column(String(80))
    price_raw: Mapped[str] = mapped_column(String(80))
    cost_raw: Mapped[str] = mapped_column(String(80), default="0", server_default="0")
    # pending -> submitted -> settled | reverted
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending", index=True)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True, index=True)
    fee_raw: Mapped[str] = mapped_column(String(80), default="0", server_default="0")
    tax_raw: Mapped[str] = mapped_column(String(80), default="0", server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AssetTradingHalt(Base):
    """Per-asset secondary order book trading halt synced with OrderSettlement.tradingPaused."""

    __tablename__ = "asset_trading_halts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), unique=True, index=True)
    halted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    actor: Mapped[str] = mapped_column(String(128), default="", server_default="")
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Lease(Base):
    """Property lease contract tracked by the property manager (P2-05)."""

    __tablename__ = "leases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    tenant_name: Mapped[str] = mapped_column(String(256))
    tenant_tax_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rent_raw: Mapped[str] = mapped_column(String(80))  # mUSDC, 6 decimals
    deposit_raw: Mapped[str] = mapped_column(String(80), default="0")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    payment_period: Mapped[str] = mapped_column(String(16))  # month|quarter
    escalation_json: Mapped[str] = mapped_column(Text, default="")
    file_sha256: Mapped[str] = mapped_column(String(64), default="")
    file_uri: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)  # draft|active|ended|terminated
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class LedgerEntry(Base):
    """Operating income/expense line with supporting document hash (P2-05). Soft-void only."""

    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    lease_id: Mapped[int | None] = mapped_column(ForeignKey("leases.id"), nullable=True, index=True)
    period: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    kind: Mapped[str] = mapped_column(String(16))  # income|expense
    category: Mapped[str] = mapped_column(String(32))  # rent|management_fee|maintenance|land_tax|insurance|spv_fee|other
    amount_raw: Mapped[str] = mapped_column(String(80))  # mUSDC
    currency_note: Mapped[str] = mapped_column(Text, default="")
    doc_sha256: Mapped[str] = mapped_column(String(64), default="")
    doc_uri: Mapped[str] = mapped_column(String(512), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    voided: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    void_reason: Mapped[str] = mapped_column(Text, default="")


class ReservePolicy(Base):
    """Per-asset vacancy and maintenance reserve rates in basis points (P2-05)."""

    __tablename__ = "reserve_policies"

    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), primary_key=True)
    vacancy_bps: Mapped[int] = mapped_column(Integer)  # 300–500 (3–5%)
    maintenance_bps: Mapped[int] = mapped_column(Integer)  # 100–300 (1–3%)
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Incident(Base):
    """Maintenance incident / work order; proposal_ref reserved for P2-07 governance."""

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text, default="")
    photo_sha256_json: Mapped[str] = mapped_column(Text, default="[]")
    quote_raw: Mapped[str] = mapped_column(String(80), default="0")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open|in_progress|resolved
    proposal_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PeriodReport(Base):
    """P2-06 period P&L report: numbers from the operations ledger, dual EIP-712 signatures,
    then Merkle distribution. Status: draft → pending_signatures → approved → distributed."""

    __tablename__ = "period_reports"
    __table_args__ = (UniqueConstraint("asset_id", "period", name="uq_period_reports_asset_period"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    period: Mapped[str] = mapped_column(String(16), index=True)  # YYYY-MM or YYYY-Qn
    income_raw: Mapped[str] = mapped_column(String(80))
    expense_raw: Mapped[str] = mapped_column(String(80))
    reserve_raw: Mapped[str] = mapped_column(String(80))
    distributable_raw: Mapped[str] = mapped_column(String(80))
    report_sha256: Mapped[str] = mapped_column(String(64), default="")
    report_uri: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    issuer_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    issuer_signed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    auditor_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    auditor_signed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    registry_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    zero_reason: Mapped[str] = mapped_column(Text, default="")
    summary_json: Mapped[str] = mapped_column(Text, default="{}")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CorporateAction(Base):
    """P3-02 issuer buyback or liquidation window backed by RedemptionVault."""

    __tablename__ = "corporate_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)  # buyback | liquidation
    onchain_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    proposal_row_id: Mapped[int | None] = mapped_column(ForeignKey("governance_proposals.id"), nullable=True)
    price_per_token_raw: Mapped[str] = mapped_column(String(80), default="0")
    max_amount_raw: Mapped[str] = mapped_column(String(80), default="0")
    funded_raw: Mapped[str] = mapped_column(String(80), default="0")
    total_tendered_raw: Mapped[str] = mapped_column(String(80), default="0")
    accepted_ratio_x18: Mapped[str] = mapped_column(String(80), default="0")
    start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    contract_hash: Mapped[str] = mapped_column(String(64), default="")
    contract_uri: Mapped[str] = mapped_column(String(512), default="")
    sale_price_raw: Mapped[str] = mapped_column(String(80), default="0")
    spv_address: Mapped[str | None] = mapped_column(String(42), nullable=True)
    property_record: Mapped[str | None] = mapped_column(String(42), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    positions: Mapped[list["CorporateActionPosition"]] = relationship(
        back_populates="action", cascade="all, delete-orphan"
    )


class CorporateActionPosition(Base):
    """Per-holder tender / redeem position for a corporate action."""

    __tablename__ = "corporate_action_positions"
    __table_args__ = (
        UniqueConstraint("corporate_action_id", "holder", name="uq_corporate_action_positions_action_holder"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    corporate_action_id: Mapped[int] = mapped_column(ForeignKey("corporate_actions.id"), index=True)
    holder: Mapped[str] = mapped_column(String(42), index=True)
    tendered_raw: Mapped[str] = mapped_column(String(80), default="0")
    accepted_raw: Mapped[str] = mapped_column(String(80), default="0")
    paid_raw: Mapped[str] = mapped_column(String(80), default="0")
    claimed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    action: Mapped[CorporateAction] = relationship(back_populates="positions")


class Disclosure(Base):
    """P3-03 periodic / extraordinary issuer disclosure with optional trading halt."""

    __tablename__ = "disclosures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("real_estates.id"), index=True)
    category: Mapped[str] = mapped_column(String(32), index=True)  # periodic | extraordinary
    kind: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(256))
    body: Mapped[str] = mapped_column(Text, default="")
    period: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    file_sha256: Mapped[str] = mapped_column(String(64), default="")
    file_uri: Mapped[str] = mapped_column(String(512), default="")
    halt_trading: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)  # draft | published
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    registry_tx: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Ticket(Base):
    """P3-04 investor complaint ticket with SLA and compliance queue."""

    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("real_estates.id"), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(32), index=True)
    subject: Mapped[str] = mapped_column(String(256))
    body: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(String(32), default="new", index=True)
    priority: Mapped[str] = mapped_column(String(16), default="normal")
    sla_due_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    messages: Mapped[list["TicketMessage"]] = relationship(back_populates="ticket")


class TicketMessage(Base):
    """Thread message on a complaint ticket; internal notes are compliance-only."""

    __tablename__ = "ticket_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    body: Mapped[str] = mapped_column(Text, default="")
    attachment_sha256: Mapped[str] = mapped_column(String(64), default="")
    attachment_uri: Mapped[str] = mapped_column(String(512), default="")
    internal: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    ticket: Mapped["Ticket"] = relationship(back_populates="messages")


# P3-05: freeze / unfreeze / forced transfer / claim revoke with coded reasons.
ENFORCEMENT_REASON_CODES: dict[str, dict[str, str]] = {
    "COURT_ORDER": {"vi": "Lệnh tòa án", "en": "Court order"},
    "AUTHORITY_DECISION": {"vi": "Quyết định cơ quan", "en": "Authority decision"},
    "AML_SUSPICION": {"vi": "Nghi ngờ AML", "en": "AML suspicion"},
    "KYC_EXPIRED": {"vi": "KYC hết hạn", "en": "KYC expired"},
    "LOST_WALLET_RECOVERY": {"vi": "Khôi phục ví mất khóa", "en": "Lost wallet recovery"},
    "ERROR_CORRECTION": {"vi": "Sửa sai", "en": "Error correction"},
    "OTHER": {"vi": "Khác", "en": "Other"},
}
ENFORCEMENT_BASIS_EXEMPT = frozenset({"ERROR_CORRECTION", "KYC_EXPIRED"})
ENFORCEMENT_KINDS = frozenset({"freeze", "unfreeze", "forced_transfer", "claim_revoke"})
OTHER_REASON_MIN = 20


class EnforcementAction(Base):
    """Off-chain record of compliance freeze / forced transfer with coded reason + basis hash."""

    __tablename__ = "enforcement_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)  # freeze|unfreeze|forced_transfer|claim_revoke
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("real_estates.id"), nullable=True, index=True)
    target_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    reason_code: Mapped[str] = mapped_column(String(64), index=True)
    reason_text: Mapped[str] = mapped_column(Text, default="")
    basis_doc_sha256: Mapped[str] = mapped_column(String(64), default="")
    basis_doc_uri: Mapped[str] = mapped_column(String(512), default="")
    tx_hash: Mapped[str] = mapped_column(String(66), default="")
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
