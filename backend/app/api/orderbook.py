"""Secondary market off-chain EIP-712 order book API (P2-02 / spec F5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.units import parse_positive_int
from app.core.i18n import tr
from app.models.db import Order, OrderFill, RealEstate, User, get_db
from app.services import eip712, orderbook as svc, wallet
from app.services.auth import get_current_user, require_role

router = APIRouter(prefix="/orderbook", tags=["orderbook"])


def _http_err(exc: svc.OrderbookError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


def _asset_or_404(db: Session, asset_id: int) -> RealEstate:
    asset = db.get(RealEstate, asset_id)
    if asset is None or not asset.token_address:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    return asset


def _parse_uint_or_400(raw: str | int, label: str, *, allow_zero: bool = False) -> int:
    try:
        val = int(str(raw).strip(), 10)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=tr(f"Giá trị {label} không hợp lệ.", f"Invalid {label}.")) from exc
    if val < 0 or (not allow_zero and val == 0):
        raise HTTPException(
            status_code=400,
            detail=(
                tr(f"Giá trị {label} phải lớn hơn 0.", f"{label} must be greater than 0.")
                if not allow_zero
                else tr(f"Giá trị {label} không hợp lệ.", f"Invalid {label}.")
            ),
        )
    if val >= 2**256:
        raise HTTPException(status_code=400, detail=tr(f"Giá trị {label} quá lớn.", f"{label} is too large."))
    return val


class TypedDataBody(BaseModel):
    side: str | int
    amount: str | int
    price: str | int = Field(validation_alias=AliasChoices("price", "price_per_token", "pricePerToken"))
    expiry: int | None = None
    salt: str | int | None = None
    wallet: str | None = None


class OrderPayload(BaseModel):
    maker: str
    assetToken: str = Field(validation_alias=AliasChoices("assetToken", "asset_token"))
    side: str | int
    amount: str | int
    pricePerToken: str | int = Field(validation_alias=AliasChoices("pricePerToken", "price_per_token", "price"))
    expiry: str | int
    nonce: str | int
    salt: str | int


class SubmitOrderBody(BaseModel):
    order: OrderPayload
    signature: str
    asset_id: int | None = None


class CancelOrderBody(BaseModel):
    signature: str | None = None


class HaltBody(BaseModel):
    reason: str = Field(default="", max_length=2000)


def _typed_data_response(
    db: Session,
    *,
    asset_id: int,
    user: User,
    side: str | int,
    amount_raw: str | int,
    price_raw: str | int,
    expiry: int | None,
    salt_raw: str | int | None,
    wallet_addr: str | None,
) -> dict:
    asset = _asset_or_404(db, asset_id)
    amount = parse_positive_int(str(amount_raw), "amount")
    price = parse_positive_int(str(price_raw), "price_per_token")
    salt = _parse_uint_or_400(salt_raw, "salt", allow_zero=True) if salt_raw is not None else None
    try:
        built = svc.build_order_typed_data(
            db,
            asset=asset,
            user=user,
            side=side,
            amount=amount,
            price=price,
            expiry=expiry,
            salt=salt,
            wallet_addr=wallet_addr,
        )
    except svc.OrderbookError as exc:
        raise _http_err(exc) from exc
    typed = built["typed"]
    safe_typed = wallet.wallet_safe_typed(typed)
    return {
        "typed_data": safe_typed,
        **eip712.parts(typed),
        "signer": built["maker"],
        "maker": built["maker"],
        "asset_token": built["token"],
        "nonce": built["nonce"],
        "order": safe_typed["message"],
    }


@router.get("/assets/{asset_id}/typed-data")
def get_order_typed_data(
    asset_id: int,
    side: str,
    amount: str,
    price: str,
    expiry: int | None = None,
    salt: str | None = None,
    wallet_addr: str | None = Query(default=None, alias="wallet"),
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    return _typed_data_response(
        db,
        asset_id=asset_id,
        user=user,
        side=side,
        amount_raw=amount,
        price_raw=price,
        expiry=expiry,
        salt_raw=salt,
        wallet_addr=wallet_addr,
    )


@router.post("/assets/{asset_id}/typed-data")
def post_order_typed_data(
    asset_id: int,
    body: TypedDataBody,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    return _typed_data_response(
        db,
        asset_id=asset_id,
        user=user,
        side=body.side,
        amount_raw=body.amount,
        price_raw=body.price,
        expiry=body.expiry,
        salt_raw=body.salt,
        wallet_addr=body.wallet,
    )


@router.post("/orders")
def create_order(
    body: SubmitOrderBody,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    try:
        order_dict = {
            "maker": body.order.maker,
            "assetToken": body.order.assetToken,
            "side": body.order.side,
            "amount": _parse_uint_or_400(body.order.amount, "amount", allow_zero=True),
            "pricePerToken": _parse_uint_or_400(body.order.pricePerToken, "price_per_token", allow_zero=True),
            "expiry": _parse_uint_or_400(body.order.expiry, "expiry", allow_zero=True),
            "nonce": _parse_uint_or_400(body.order.nonce, "nonce", allow_zero=True),
            "salt": _parse_uint_or_400(body.order.salt, "salt", allow_zero=True),
        }
        order, fills = svc.submit_order(
            db,
            user=user,
            order_msg=order_dict,
            signature=body.signature,
            asset_id=body.asset_id,
        )
    except svc.OrderbookError as exc:
        raise _http_err(exc) from exc
    asset = db.get(RealEstate, order.asset_id)
    return {
        "order": svc.serialize_order(order, asset),
        "fills": [svc.serialize_fill(f) for f in fills],
    }


@router.get("/assets/{asset_id}/book")
def get_orderbook(
    asset_id: int,
    depth: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    asset = _asset_or_404(db, asset_id)
    return svc.get_orderbook_snapshot(
        db,
        asset,
        mutate=user.role_label != "auditor",
        depth=depth,
    )


@router.get("/my-orders")
def get_my_orders(
    asset_id: int | None = None,
    status: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role_label != "auditor":
        svc.expire_stale_orders(db, asset_id)

    approved_wallets_lower = [w.lower() for w in svc.user_wallets(db, user, include_unlinked=False)]
    q = db.query(Order).filter(
        (Order.user_id == user.id)
        | (Order.user_id.is_(None) & func.lower(Order.maker).in_(approved_wallets_lower or [""]))
    )
    if asset_id is not None:
        q = q.filter(Order.asset_id == asset_id)
    if status:
        q = q.filter(Order.status == status)
    rows = q.order_by(Order.created_at.desc(), Order.id.desc()).all()
    assets = {a.id: a for a in db.query(RealEstate).filter(RealEstate.id.in_({r.asset_id for r in rows} or {0})).all()}
    return {"items": [svc.serialize_order(r, assets.get(r.asset_id)) for r in rows]}


@router.get("/orders/{order_id}/cancel-typed-data")
def get_cancel_typed_data(
    order_id: int,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy lệnh giao dịch.", "Order not found."))
    if not svc.is_order_owner(db, order, user):
        raise HTTPException(status_code=403, detail=tr("Chỉ người đặt lệnh mới được quyền hủy lệnh này.", "Only the order owner can cancel this order."))
    typed = svc.build_cancel_typed_data(order)
    return {"typed_data": wallet.wallet_safe_typed(typed), **eip712.parts(typed), "signer": order.maker}


@router.post("/orders/{order_id}/cancel")
def cancel_order(
    order_id: int,
    body: CancelOrderBody | None = None,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy lệnh giao dịch.", "Order not found."))
    if not svc.is_order_owner(db, order, user):
        raise HTTPException(status_code=403, detail=tr("Chỉ người đặt lệnh mới được quyền hủy lệnh này.", "Only the order owner can cancel this order."))
    sig = body.signature if body is not None and body.signature is not None else wallet.submitted_signature()[0]
    if sig is None:
        wallet.require_typed_signature(svc.build_cancel_typed_data(order), order.maker)
    try:
        updated = svc.cancel_order_by_signature(db, order=order, user=user, signature=sig)
    except svc.OrderbookError as exc:
        raise _http_err(exc) from exc
    return svc.serialize_order(updated, db.get(RealEstate, updated.asset_id))


@router.get("/orders/{order_id}/fills")
def get_order_fills(
    order_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy lệnh giao dịch.", "Order not found."))
    is_owner = svc.is_order_owner(db, order, user)
    if not is_owner and user.role_label not in ("admin", "compliance", "auditor", "issuer"):
        raise HTTPException(
            status_code=403,
            detail=tr("Bạn không có quyền xem lịch sử khớp của lệnh này.", "You do not have permission to view fills for this order."),
        )
    fills = (
        db.query(OrderFill)
        .filter((OrderFill.buy_order_id == order_id) | (OrderFill.sell_order_id == order_id))
        .order_by(OrderFill.id.desc())
        .all()
    )
    return [svc.serialize_fill(f) for f in fills]


@router.post("/sync")
def sync_orderbook(
    _user: User = Depends(require_role("admin", "compliance", "issuer", "investor")),
    db: Session = Depends(get_db),
):
    return svc.sync_events(db)


@router.post("/assets/{asset_id}/halt")
def halt_asset_trading(
    asset_id: int,
    body: HaltBody,
    user: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    asset = _asset_or_404(db, asset_id)
    try:
        row = svc.set_asset_halt(db, asset=asset, halted=True, reason=body.reason, user=user)
    except svc.OrderbookError as exc:
        raise _http_err(exc) from exc
    return {
        "asset_id": asset.id,
        "halted": row.halted,
        "reason": row.reason,
        "actor": row.actor,
        "tx_hash": row.tx_hash,
        "updated_at": row.updated_at.isoformat() + "Z" if row.updated_at else None,
    }


@router.post("/assets/{asset_id}/resume")
def resume_asset_trading(
    asset_id: int,
    body: HaltBody | None = None,
    user: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    asset = _asset_or_404(db, asset_id)
    try:
        row = svc.set_asset_halt(
            db,
            asset=asset,
            halted=False,
            reason=body.reason if body else "",
            user=user,
        )
    except svc.OrderbookError as exc:
        raise _http_err(exc) from exc
    return {
        "asset_id": asset.id,
        "halted": row.halted,
        "reason": row.reason,
        "actor": row.actor,
        "tx_hash": row.tx_hash,
        "updated_at": row.updated_at.isoformat() + "Z" if row.updated_at else None,
    }
