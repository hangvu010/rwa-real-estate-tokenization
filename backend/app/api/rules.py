"""On-chain compliance rules per property token (foreign cap, max holders, lock-up, NQ05 foreign-only).

The rules live in AssetToken; this API only reads them and lets compliance
change them. Nationality (foreign / Vietnamese) lives in IdentityRegistry and is
set from the KYC screens (see app.api.kyc).
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3

from app.models.db import RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import asset_token, send_role_tx

router = APIRouter(prefix="/rules", tags=["rules"])

BPS = 10_000
MAX_LOCKUP_SECONDS = 3650 * 24 * 3600


def rule_state(token, address: str | None = None) -> dict:
    """Current rule parameters and counters of one AssetToken (raw units as strings)."""
    f = token.functions
    try:
        foreign_only = bool(f.foreignOnly().call())
    except Exception:  # noqa: BLE001 - pre-P1-05 tokens have no foreignOnly()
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
        raise HTTPException(status_code=404, detail="Không tìm thấy tài sản hoặc token")
    return row


def _payload(row: RealEstate, address: str | None = None) -> dict:
    return {
        "asset_id": row.id,
        "title": row.title,
        "symbol": row.symbol,
        "token_address": row.token_address,
        **rule_state(asset_token(row.token_address), address),
    }


@router.get("")
def list_rules(_: User = Depends(require_role("compliance")), db: Session = Depends(get_db)):
    rows = db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id.desc()).all()
    return [_payload(r) for r in rows]


@router.get("/{asset_id}")
def get_rules(asset_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _payload(_asset_or_404(asset_id, db), user.address)


class RulesBody(BaseModel):
    foreign_cap_bps: int = Field(ge=0, le=BPS)
    max_holders: int = Field(ge=0, le=2**32 - 1)
    lockup_seconds: int = Field(ge=0, le=MAX_LOCKUP_SECONDS)
    foreign_only: bool | None = None


class ForeignOnlyBody(BaseModel):
    foreign_only: bool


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
    if body.foreign_only is not None:
        foreign_only_tx = send_role_tx(
            role="compliance",
            user_id=reviewer.id,
            action="setForeignOnly",
            contract_name="AssetToken",
            fn=token.functions.setForeignOnly(body.foreign_only),
            db=db,
        )
        return {**_payload(row), "tx_hash": tx_hash, "foreign_only_tx_hash": foreign_only_tx}
    return {**_payload(row), "tx_hash": tx_hash}


@router.put("/{asset_id}/foreign-only")
def set_foreign_only(
    asset_id: int,
    body: ForeignOnlyBody,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    row = _asset_or_404(asset_id, db)
    token = asset_token(row.token_address)
    tx_hash = send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action="setForeignOnly",
        contract_name="AssetToken",
        fn=token.functions.setForeignOnly(body.foreign_only),
        db=db,
    )
    return {**_payload(row), "tx_hash": tx_hash}
