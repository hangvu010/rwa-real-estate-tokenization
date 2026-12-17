"""On-chain compliance rules per property token (foreign cap, max holders, lock-up, NQ05 foreign-only).

The rules live in AssetToken; this API only reads them and lets compliance
change them. Nationality (foreign / Vietnamese) lives in IdentityRegistry and is
set from the KYC screens (see app.api.kyc).
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3
from web3.exceptions import BadFunctionCallOutput, ContractLogicError

from app.core.i18n import tr
from app.models.db import RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import asset_token, load_deployments, send_role_tx

router = APIRouter(prefix="/rules", tags=["rules"])

BPS = 10_000
MAX_LOCKUP_SECONDS = 3650 * 24 * 3600


def _escrow_addr(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned or not Web3.is_address(cleaned):
        raise HTTPException(status_code=400, detail=tr("Địa chỉ ví ký quỹ không hợp lệ.", "Invalid escrow address."))
    addr = Web3.to_checksum_address(cleaned)
    if int(addr, 16) == 0:
        raise HTTPException(status_code=400, detail=tr("Địa chỉ ví ký quỹ không được để trống.", "Escrow address cannot be the zero address."))
    return addr


def _default_marketplace() -> str | None:
    addr = load_deployments().get("Marketplace")
    return Web3.to_checksum_address(addr) if addr and Web3.is_address(addr) else None


def rule_state(token, address: str | None = None, escrow: str | None = None) -> dict:
    """Current rule parameters and counters of one AssetToken (raw units as strings)."""
    f = token.functions
    try:
        foreign_only = bool(f.foreignOnly().call())
    except (AttributeError, BadFunctionCallOutput, ContractLogicError):
        foreign_only = False
    state = {
        "foreign_cap_bps": int(f.foreignCapBps().call()),
        "max_holders": int(f.maxHolders().call()),
        "lockup_seconds": int(f.lockupPeriod().call()),
        "foreign_only": foreign_only,
        "holder_count": int(f.holderCount().call()),
        "total_supply": str(f.totalSupply().call()),
        "foreign_held": str(f.foreignHeld().call()),
        "foreign_cap": str(f.foreignCap().call()),
        "foreign_share_bps": int(f.foreignShareBps().call()),
    }
    if escrow:
        escrow_cs = Web3.to_checksum_address(escrow)
        try:
            allowed = bool(f.trustedEscrow(escrow_cs).call())
        except (AttributeError, BadFunctionCallOutput, ContractLogicError):
            allowed = False
        state["trusted_escrow"] = {"address": escrow_cs, "allowed": allowed}
    if address:
        addr = Web3.to_checksum_address(address)
        state["mine"] = {
            "locked": str(f.lockedBalanceOf(addr).call()),
            "locked_until": int(f.lockedUntil(addr).call()),
            "transferable": str(f.transferableBalanceOf(addr).call()),
        }
    return state


def _asset_or_404(asset_id: int, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    return row


def _payload(row: RealEstate, address: str | None = None, escrow: str | None = None) -> dict:
    return {
        "asset_id": row.id,
        "title": row.title,
        "symbol": row.symbol,
        "token_address": row.token_address,
        **rule_state(asset_token(row.token_address), address, escrow=escrow),
    }


@router.get("")
def list_rules(_: User = Depends(require_role("compliance", "auditor")), db: Session = Depends(get_db)):
    rows = db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id.desc()).all()
    market = _default_marketplace()
    return [_payload(r, escrow=market) for r in rows]


@router.get("/{asset_id}")
def get_rules(
    asset_id: int,
    escrow: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_escrow = _escrow_addr(escrow) if escrow is not None else _default_marketplace()
    return _payload(_asset_or_404(asset_id, db), user.address, escrow=target_escrow)


class RulesBody(BaseModel):
    foreign_cap_bps: int = Field(ge=0, le=BPS)
    max_holders: int = Field(ge=0, le=2**32 - 1)
    lockup_seconds: int = Field(ge=0, le=MAX_LOCKUP_SECONDS)


class ForeignOnlyBody(BaseModel):
    foreign_only: bool


class TrustedEscrowBody(BaseModel):
    escrow: str
    allowed: bool


@router.put("/{asset_id}")
def set_rules(
    asset_id: int,
    body: RulesBody,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    row = _asset_or_404(asset_id, db)
    token = asset_token(row.token_address)
    tx_hash = send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action="setComplianceRules",
        contract_name="AssetToken",
        fn=token.functions.setComplianceRules(body.foreign_cap_bps, body.max_holders, body.lockup_seconds),
        db=db,
    )
    return {**_payload(row, escrow=_default_marketplace()), "tx_hash": tx_hash}


@router.put("/{asset_id}/foreign-only")
def set_foreign_only(
    asset_id: int,
    body: ForeignOnlyBody,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    row = _asset_or_404(asset_id, db)
    token = asset_token(row.token_address)
    try:
        current = bool(token.functions.foreignOnly().call())
    except (AttributeError, BadFunctionCallOutput, ContractLogicError) as exc:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Tài sản phiên bản cũ chưa hỗ trợ chế độ Dành cho NĐT nước ngoài.",
                "This legacy property token does not support Foreign Investors Only mode.",
            ),
        ) from exc
    market = _default_marketplace()
    if current == body.foreign_only:
        return {**_payload(row, escrow=market), "tx_hash": None}
    if body.foreign_only and int(token.functions.foreignCapBps().call()) < BPS:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Chế độ Dành cho NĐT nước ngoài yêu cầu nâng hạn mức sở hữu nước ngoài lên 100% trước khi bật.",
                "Foreign Investors Only mode requires setting the foreign ownership cap to 100% first.",
            ),
        )
    tx_hash = send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action="setForeignOnly",
        contract_name="AssetToken",
        fn=token.functions.setForeignOnly(body.foreign_only),
        db=db,
    )
    return {**_payload(row, escrow=market), "tx_hash": tx_hash}


@router.put("/{asset_id}/trusted-escrow")
def set_trusted_escrow(
    asset_id: int,
    body: TrustedEscrowBody,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    addr = _escrow_addr(body.escrow)
    row = _asset_or_404(asset_id, db)
    token = asset_token(row.token_address)
    try:
        current = bool(token.functions.trustedEscrow(addr).call())
    except (AttributeError, BadFunctionCallOutput, ContractLogicError) as exc:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Tài sản phiên bản cũ chưa hỗ trợ cấu hình ví ký quỹ tin cậy.",
                "This legacy property token does not support trusted escrow configuration.",
            ),
        ) from exc
    if current == body.allowed:
        return {**_payload(row, escrow=addr), "escrow": addr, "allowed": body.allowed, "tx_hash": None}
    tx_hash = send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action="setTrustedEscrow",
        contract_name="AssetToken",
        fn=token.functions.setTrustedEscrow(addr, body.allowed),
        db=db,
    )
    return {**_payload(row, escrow=addr), "escrow": addr, "allowed": body.allowed, "tx_hash": tx_hash}
