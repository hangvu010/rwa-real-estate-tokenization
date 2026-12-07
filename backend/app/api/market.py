from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc, parse_positive_int
from app.models.db import MarketListing, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import asset_token, contract, ensure_allowance, get_web3, revert_detail, send_address_tx
from app.services.notify import notify, notify_address
from app.services.otp import check_otp, send_receipt
from app.services.wallet import finalizer

router = APIRouter(prefix="/market", tags=["market"])


class ListBody(BaseModel):
    asset_id: int
    amount: str
    price_per_token: str


class BuyBody(BaseModel):
    amount: str
    otp_id: str | None = None
    otp_code: str | None = None


def _user_for(db: Session, address: str) -> User | None:
    target = address.lower()
    for user in db.query(User).all():
        if user.address.lower() == target:
            return user
    return None


def _names(db: Session, address: str) -> tuple[str | None, str | None]:
    user = _user_for(db, address)
    return (user.username, user.display_name) if user else (None, None)


def _committed(db: Session, seller: str, asset_id: int, exclude_chain_id: int | None = None) -> int:
    """Tokens the seller already promised in other active listings of this asset."""
    rows = (
        db.query(MarketListing)
        .filter(MarketListing.real_estate_id == asset_id, MarketListing.active.is_(True))
        .all()
    )
    return sum(
        int(r.remaining)
        for r in rows
        if r.seller_address.lower() == seller.lower() and r.chain_id != exclude_chain_id
    )


def _asset_for_token(db: Session, token_address: str) -> RealEstate | None:
    target = token_address.lower()
    for row in db.query(RealEstate).all():
        if row.token_address and row.token_address.lower() == target:
            return row
    return None


def _payload(
    row: MarketListing, asset: RealEstate | None, seller_name: str | None, seller_display: str | None = None
) -> dict:
    return {
        "id": row.id,
        "chain_id": row.chain_id,
        "asset_id": asset.id if asset else row.real_estate_id,
        "title": asset.title if asset else "",
        "symbol": asset.symbol if asset else "",
        "subtype": asset.subtype if asset else "",
        "token_address": row.token_address,
        "seller": row.seller_address,
        "seller_username": seller_name,
        "seller_display_name": seller_display,
        "amount": row.amount,
        "remaining": row.remaining,
        "price_per_token": row.price_per_token,
        "active": row.active,
        "list_tx_hash": row.list_tx_hash,
    }


def _refresh(row: MarketListing, market) -> None:
    seller, _asset, remaining, price, active = market.functions.listings(row.chain_id).call()
    row.seller_address = seller
    row.remaining = str(remaining)
    row.price_per_token = str(price)
    row.active = bool(active)
    row.updated_at = datetime.utcnow()


@router.get("/listings")
def list_listings(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.query(MarketListing).order_by(MarketListing.chain_id.desc()).all()
    market = contract("Marketplace")
    out = []
    for row in rows:
        try:
            _refresh(row, market)
        except Exception:
            pass
        asset = db.get(RealEstate, row.real_estate_id)
        out.append(_payload(row, asset, *_names(db, row.seller_address)))
    db.commit()
    return out


@router.post("/listings")
def create_listing(
    body: ListBody,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    asset = db.get(RealEstate, body.asset_id)
    if not asset or not asset.token_address:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài sản hoặc token")
    amount = parse_positive_int(body.amount, "amount")
    price = parse_positive_int(body.price_per_token, "price_per_token")
    token = asset_token(asset.token_address)
    balance = int(token.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
    if balance < amount:
        raise HTTPException(
            status_code=400,
            detail=f"Ví chỉ có {fmt_tokens(balance, asset.symbol)}, ít hơn số niêm yết {fmt_tokens(amount, asset.symbol)}",
        )
    # Lock-up: the token would only refuse at fill time; refuse the listing up front.
    free = int(token.functions.transferableBalanceOf(Web3.to_checksum_address(user.address)).call())
    if free < amount:
        raise HTTPException(status_code=400, detail=revert_detail("TokensLocked(address,uint256)"))
    # Listings are allowance based (no escrow): do not promise the same tokens twice.
    committed = _committed(db, user.address, asset.id)
    if committed + amount > free:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Bạn đã niêm yết {fmt_tokens(committed, asset.symbol)} ở lệnh khác; chỉ còn "
                f"{fmt_tokens(max(free - committed, 0), asset.symbol)} có thể niêm yết thêm"
            ),
        )
    market = contract("Marketplace")
    ensure_allowance(
        token=token,
        owner=user.address,
        spender=market.address,
        amount=amount,
        role_label=user.role_label,
        user_id=user.id,
        action="approveMarketplace",
        contract_name="AssetToken",
        db=db,
    )
    ctx = {"asset_id": asset.id, "amount": str(amount), "price": str(price)}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="list",
        contract_name="Marketplace",
        fn=market.functions.list(Web3.to_checksum_address(asset.token_address), amount, price),
        db=db,
        wallet_action=("market.list", ctx),
    )
    return finish_listing(db, user, tx_hash, ctx)


@finalizer("market.list")
def finish_listing(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    """After Marketplace.list is mined: the listing id comes from this receipt's Listed event."""
    asset = db.get(RealEstate, int(ctx["asset_id"]))
    amount, price = int(ctx["amount"]), int(ctx["price"])
    market = contract("Marketplace")
    receipt = get_web3().eth.get_transaction_receipt(tx_hash)
    listed = [e for e in market.events.Listed().process_receipt(receipt)]
    if not listed:
        raise HTTPException(status_code=500, detail="Không tạo được lệnh bán")
    chain_id = int(listed[0]["args"]["listingId"])
    now = datetime.utcnow()
    row = MarketListing(
        chain_id=chain_id,
        seller_address=user.address,
        real_estate_id=asset.id,
        token_address=asset.token_address,
        amount=str(amount),
        remaining=str(amount),
        price_per_token=str(price),
        active=True,
        list_tx_hash=tx_hash,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    # Secondary market between verified holders: the appraisal is shown as a warning, never a block.
    valuation_check = None
    try:
        from app.api.valuation import _price_check
        from app.core.config import get_settings

        valuation_check = _price_check(asset, price, get_settings().valuation_market_band)
    except Exception:  # noqa: BLE001
        valuation_check = None
    return _payload(row, asset, user.username, user.display_name) | {"tx_hash": tx_hash, "valuation_check": valuation_check}


@router.post("/listings/{chain_id}/buy")
def buy_listing(
    chain_id: int,
    body: BuyBody,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    row = db.query(MarketListing).filter(MarketListing.chain_id == chain_id).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lệnh bán")
    amount = parse_positive_int(body.amount, "amount")
    market = contract("Marketplace")
    seller, token_addr, remaining, price, active = market.functions.listings(chain_id).call()
    row_asset = _asset_for_token(db, str(token_addr))
    row_symbol = row_asset.symbol if row_asset else ""
    if not active:
        raise HTTPException(status_code=400, detail="Lệnh bán đã kết thúc")
    if amount > int(remaining):
        raise HTTPException(status_code=400, detail=f"Lệnh bán chỉ còn {fmt_tokens(remaining, row_symbol)}")
    if user.address.lower() == str(seller).lower():
        raise HTTPException(status_code=400, detail="Không thể mua lệnh bán của chính mình")
    cost = int(market.functions.quote(amount, int(price)).call())
    usdc = contract("MockUSDC")
    usdc_bal = int(usdc.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
    if usdc_bal < cost:
        raise HTTPException(
            status_code=400,
            detail=f"Cần {fmt_usdc(cost)}, ví chỉ có {fmt_usdc(usdc_bal)}. Hãy nhận thêm mUSDC trước.",
        )
    # The seller may have moved tokens away since listing: say so before any payment.
    seller_token = asset_token(str(token_addr))
    seller_free = int(seller_token.functions.transferableBalanceOf(Web3.to_checksum_address(str(seller))).call())
    if seller_free < amount:
        raise HTTPException(
            status_code=400,
            detail=f"Người bán hiện chỉ còn {fmt_tokens(seller_free, row_symbol)} có thể chuyển, không đủ cho lệnh này",
        )
    # Approval first (a wallet sends it as its own transaction and retries); then the one-time OTP.
    ensure_allowance(
        token=usdc,
        owner=user.address,
        spender=market.address,
        amount=cost,
        role_label=user.role_label,
        user_id=user.id,
        action="approveMarketPayment",
        contract_name="MockUSDC",
        db=db,
    )
    check_otp(db, user, tx_type="MARKET_BUY", target_id=chain_id, amount=amount, otp_id=body.otp_id, otp_code=body.otp_code)
    ctx = {"chain_id": chain_id, "amount": str(amount), "cost": str(cost), "seller": str(seller),
           "token": str(token_addr)}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="buyListing",
        contract_name="Marketplace",
        fn=market.functions.buy(chain_id, amount),
        db=db,
        wallet_action=("market.buy", ctx),
    )
    return finish_market_buy(db, user, tx_hash, ctx)


@finalizer("market.buy")
def finish_market_buy(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    """After Marketplace.buy is mined (server or the investor's wallet)."""
    chain_id, amount, cost, seller, token_addr = (
        int(ctx["chain_id"]), int(ctx["amount"]), int(ctx["cost"]), ctx["seller"], ctx["token"])
    row = db.query(MarketListing).filter(MarketListing.chain_id == chain_id).one()
    market = contract("Marketplace")
    usdc = contract("MockUSDC")
    row_asset = _asset_for_token(db, str(token_addr))
    row_symbol = row_asset.symbol if row_asset else ""
    _refresh(row, market)
    db.commit()
    asset = _asset_for_token(db, str(token_addr))
    token = asset_token(str(token_addr))
    bought = f"{fmt_tokens(amount, row_symbol)} (lệnh #{chain_id}) với giá {fmt_usdc(cost)}"
    notify(db, user.id, "trade", f"Mua thứ cấp {row_symbol} thành công", f"Bạn đã mua {bought}.", tx_hash=tx_hash,
           link="/dashboard/market")
    notify_address(db, str(seller), "trade", f"Lệnh bán {row_symbol} đã được khớp",
                   f"{user.display_name} đã mua {bought}.", tx_hash=tx_hash, link="/dashboard/market")
    send_receipt(
        db,
        user,
        title=f"Mua thứ cấp {row_symbol}",
        lines=[f"Lệnh niêm yết: #{chain_id}", f"Số lượng: {fmt_tokens(amount, row_symbol)}", f"Thanh toán: {fmt_usdc(cost)}"],
        tx_hash=tx_hash,
    )
    return {
        "chain_id": chain_id,
        "amount": str(amount),
        "cost": str(cost),
        "remaining": row.remaining,
        "active": row.active,
        "tx_hash": tx_hash,
        "token_balance": str(token.functions.balanceOf(Web3.to_checksum_address(user.address)).call()),
        "usdc_balance": str(usdc.functions.balanceOf(Web3.to_checksum_address(user.address)).call()),
        "listing": _payload(row, asset, *_names(db, row.seller_address)),
    }


@router.post("/listings/{chain_id}/cancel")
def cancel_listing(
    chain_id: int,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    row = db.query(MarketListing).filter(MarketListing.chain_id == chain_id).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lệnh bán")
    if row.seller_address.lower() != user.address.lower():
        raise HTTPException(status_code=403, detail="Chỉ người bán mới được hủy lệnh")
    market = contract("Marketplace")
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="cancelListing",
        contract_name="Marketplace",
        fn=market.functions.cancel(chain_id),
        db=db,
    )
    _refresh(row, market)
    db.commit()
    asset = db.get(RealEstate, row.real_estate_id)
    return _payload(row, asset, user.username, user.display_name) | {"tx_hash": tx_hash}
