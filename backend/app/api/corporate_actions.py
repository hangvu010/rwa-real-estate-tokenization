"""P3-02: Corporate actions API — buyback / liquidation via RedemptionVault."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models.db import User, get_db
from app.services import corporate_actions as svc
from app.services import workflow as wf
from app.services.auth import require_role

router = APIRouter(prefix="/corporate-actions", tags=["corporate-actions"])


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except svc.CorporateActionError as exc:
        svc.raise_http(exc)
    except wf.TransitionError as exc:
        raise HTTPException(status_code=409, detail=exc.as_detail()) from exc


# ------------------------------------------------------------------ bodies

class BuybackCreateBody(BaseModel):
    price_per_token_raw: str
    max_amount_raw: str
    start: int | str
    end: int | str
    proposal_row_id: int | None = None


class FundBody(BaseModel):
    amount_raw: str


class TenderBody(BaseModel):
    amount_raw: str


class LiquidationCreateBody(BaseModel):
    property_record: str
    spv_wallet: str
    deadline: int | str
    proceeds_raw: str
    sale_price_raw: str = Field(..., min_length=1)  # required — F8 gate must not be skipped with "0"
    proposal_row_id: int | None = None


class RedeemBody(BaseModel):
    amount_raw: str


class SaleContractBody(BaseModel):
    file_sha256: str = Field(..., min_length=64, max_length=64)
    file_uri: str = ""


class CloseAssetBody(BaseModel):
    reason: str = Field(..., min_length=1)


# ------------------------------------------------------------------ reads

@router.get("/assets/{asset_id}")
def get_asset_actions(
    asset_id: int,
    user: User = Depends(require_role("issuer", "admin", "investor", "compliance", "auditor")),
    db: Session = Depends(get_db),
):
    return _call(svc.list_for_asset, db, asset_id, user)


@router.get("/mine")
def get_mine(
    user: User = Depends(require_role("investor", "issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(svc.list_mine, db, user)


@router.get("/{action_id}")
def get_one(
    action_id: int,
    user: User = Depends(require_role("issuer", "admin", "investor", "compliance", "auditor")),
    db: Session = Depends(get_db),
):
    return _call(svc.get_action, db, action_id, user)


# ------------------------------------------------------------------ buyback

@router.post("/assets/{asset_id}/buybacks")
def post_buyback(
    asset_id: int,
    body: BuybackCreateBody,
    user: User = Depends(require_role("issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(
        svc.create_buyback,
        db,
        user,
        asset_id,
        price_per_token_raw=body.price_per_token_raw,
        max_amount_raw=body.max_amount_raw,
        start=body.start,
        end=body.end,
        proposal_row_id=body.proposal_row_id,
    )


@router.post("/{action_id}/fund")
def post_fund(
    action_id: int,
    body: FundBody,
    user: User = Depends(require_role("issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(svc.fund_action, db, user, action_id, body.amount_raw)


@router.post("/{action_id}/finalize")
def post_finalize(
    action_id: int,
    user: User = Depends(require_role("issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(svc.finalize_buyback, db, user, action_id)


@router.post("/{action_id}/tender")
def post_tender(
    action_id: int,
    body: TenderBody,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    return _call(svc.tender, db, user, action_id, body.amount_raw)


@router.post("/{action_id}/claim")
def post_claim(
    action_id: int,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    return _call(svc.claim_buyback, db, user, action_id)


# ------------------------------------------------------------------ liquidation

@router.post("/assets/{asset_id}/liquidations")
def post_liquidation(
    asset_id: int,
    body: LiquidationCreateBody,
    user: User = Depends(require_role("issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(
        svc.create_liquidation,
        db,
        user,
        asset_id,
        property_record=body.property_record,
        spv_wallet=body.spv_wallet,
        deadline=body.deadline,
        proceeds_raw=body.proceeds_raw,
        sale_price_raw=body.sale_price_raw,
        proposal_row_id=body.proposal_row_id,
    )


@router.post("/{action_id}/redeem")
def post_redeem(
    action_id: int,
    body: RedeemBody,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    return _call(svc.redeem, db, user, action_id, body.amount_raw)


@router.post("/{action_id}/sweep")
def post_sweep(
    action_id: int,
    user: User = Depends(require_role("issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(svc.sweep, db, user, action_id)


@router.post("/{action_id}/sale-contract")
def post_sale_contract(
    action_id: int,
    body: SaleContractBody,
    user: User = Depends(require_role("issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(
        svc.attach_sale_contract,
        db,
        user,
        action_id,
        file_sha256=body.file_sha256,
        file_uri=body.file_uri,
    )


@router.post("/assets/{asset_id}/close")
def post_close_asset(
    asset_id: int,
    body: CloseAssetBody,
    user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    return _call(svc.close_asset_after_settlement, db, user, asset_id, reason=body.reason)


@router.post("/sync")
def post_sync(
    _user: User = Depends(require_role("admin", "compliance", "issuer", "investor")),
    db: Session = Depends(get_db),
):
    return _call(svc.sync_vault_events, db)
