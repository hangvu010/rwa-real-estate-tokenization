from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc, parse_positive_int
from app.core.i18n import tr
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
        "fee_bps": int(getattr(row, "fee_bps", 0) or 0),
        "escrow": True,
        "list_tx_hash": row.list_tx_hash,
    }


def _refresh(row: MarketListing, market) -> None:
    seller, _asset, remaining, price, active, fee_bps = market.functions.listings(row.chain_id).call()
    row.seller_address = seller
    row.remaining = str(remaining)
    row.price_per_token = str(price)
    row.active = bool(active)
    row.fee_bps = int(fee_bps)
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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    amount = parse_positive_int(body.amount, "amount")
    price = parse_positive_int(body.price_per_token, "price_per_token")
    token = asset_token(asset.token_address)
    balance = int(token.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
    if balance < amount:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Ví của bạn chỉ có {fmt_tokens(balance, asset.symbol)}, ít hơn số lượng đăng bán {fmt_tokens(amount, asset.symbol)}.",
                f"Your wallet holds {fmt_tokens(balance, asset.symbol)}, which is less than the listing amount {fmt_tokens(amount, asset.symbol)}.",
            ),
        )
    # Lock-up: the token would only refuse at fill time; refuse the listing up front.
    free = int(token.functions.transferableBalanceOf(Web3.to_checksum_address(user.address)).call())
    if free < amount:
        raise HTTPException(status_code=400, detail=revert_detail("TokensLocked(address,uint256)"))
    market = contract("Marketplace")
    # Escrow: list() moves the tokens into the Marketplace, which AssetToken only allows for a
    # whitelisted address. Say so plainly instead of a NotVerified revert.
    if not contract("IdentityRegistry").functions.isVerified(market.address).call():
        raise HTTPException(
            status_code=503,
            detail=tr(
                "Sàn giao dịch chưa được bộ phận tuân thủ xác minh để nhận ký quỹ token. Vui lòng liên hệ bộ phận tuân thủ.",
                "The marketplace escrow is not yet verified by compliance to hold tokens. Please contact compliance.",
            ),
        )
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
        raise HTTPException(status_code=500, detail=tr("Không thể tạo lệnh bán. Vui lòng thử lại.", "Could not create the sell listing. Please try again."))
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
        fee_bps=int(market.functions.listings(chain_id).call()[5]),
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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy lệnh bán.", "Sell listing not found."))
    amount = parse_positive_int(body.amount, "amount")
    market = contract("Marketplace")
    seller, token_addr, remaining, price, active, _fee_bps = market.functions.listings(chain_id).call()
    row_asset = _asset_for_token(db, str(token_addr))
    row_symbol = row_asset.symbol if row_asset else ""
    if not active:
        raise HTTPException(status_code=400, detail=tr("Lệnh bán này đã kết thúc.", "This sell listing is no longer active."))
    if amount > int(remaining):
        raise HTTPException(
            status_code=400,
            detail=tr(f"Lệnh bán chỉ còn {fmt_tokens(remaining, row_symbol)}.", f"Only {fmt_tokens(remaining, row_symbol)} remaining in this listing."),
        )
    if user.address.lower() == str(seller).lower():
        raise HTTPException(status_code=400, detail=tr("Bạn không thể tự mua lệnh bán của chính mình.", "You cannot buy your own listing."))
    cost = int(market.functions.quote(amount, int(price)).call())
    usdc = contract("MockUSDC")
    usdc_bal = int(usdc.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
    if usdc_bal < cost:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Cần {fmt_usdc(cost)}, nhưng ví của bạn chỉ có {fmt_usdc(usdc_bal)}. Vui lòng nạp thêm mUSDC trước.",
                f"Requires {fmt_usdc(cost)}, but your wallet only has {fmt_usdc(usdc_bal)}. Please top up mUSDC first.",
            ),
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
    fee = int(market.functions.feeOf(cost, int(row.fee_bps or 0)).call())
    bought = f"{fmt_tokens(amount, row_symbol)} (lệnh #{chain_id}) với giá {fmt_usdc(cost)}"
    bought_en = f"{fmt_tokens(amount, row_symbol)} (listing #{chain_id}) for {fmt_usdc(cost)}"
    notify(
        db,
        user.id,
        "trade",
        f"Mua thứ cấp {row_symbol} thành công",
        f"Bạn đã mua {bought}.",
        title_en=f"Secondary purchase confirmed: {row_symbol}",
        message_en=f"You purchased {bought_en}.",
        tx_hash=tx_hash,
        link="/dashboard/market",
    )
    fee_note = f"; phí sàn {fmt_usdc(fee)}, bạn nhận {fmt_usdc(cost - fee)}" if fee else ""
    fee_note_en = f"; platform fee {fmt_usdc(fee)}, you receive {fmt_usdc(cost - fee)}" if fee else ""
    notify_address(
        db,
        str(seller),
        "trade",
        f"Lệnh bán {row_symbol} đã được khớp",
        f"{user.display_name} đã mua {bought}{fee_note}.",
        title_en=f"Sell listing filled: {row_symbol}",
        message_en=f"{user.display_name} purchased {bought_en}{fee_note_en}.",
        tx_hash=tx_hash,
        link="/dashboard/market",
    )
    send_receipt(
        db,
        user,
        title=tr(f"Mua thứ cấp {row_symbol}", f"Secondary purchase: {row_symbol}"),
        lines=[
            tr(f"Lệnh niêm yết: #{chain_id}", f"Listing: #{chain_id}"),
            tr(f"Số lượng: {fmt_tokens(amount, row_symbol)}", f"Quantity: {fmt_tokens(amount, row_symbol)}"),
            tr(f"Thanh toán: {fmt_usdc(cost)}", f"Total paid: {fmt_usdc(cost)}"),
        ],
        tx_hash=tx_hash,
    )
    return {
        "chain_id": chain_id,
        "amount": str(amount),
        "cost": str(cost),
        "fee": str(fee),
        "seller_proceeds": str(cost - fee),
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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy lệnh bán.", "Sell listing not found."))
    if row.seller_address.lower() != user.address.lower():
        raise HTTPException(status_code=403, detail=tr("Chỉ người bán mới được hủy lệnh này.", "Only the seller can cancel this listing."))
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
    # The unsold remainder came back from escrow to the seller's wallet.
    return _payload(row, asset, user.username, user.display_name) | {"tx_hash": tx_hash}


class FeeBody(BaseModel):
    fee_bps: int
    recipient: str | None = None


def _fee_info(market) -> dict:
    info = {
        "fee_bps": int(market.functions.feeBps().call()),
        "max_fee_bps": int(market.functions.MAX_FEE_BPS().call()),
        "fee_recipient": market.functions.feeRecipient().call(),
        "marketplace": market.address,
        "escrowed_by_marketplace": True,
    }
    # P2-04 tax fields (older ABIs without taxBps are tolerated for lab drift).
    try:
        info["tax_bps"] = int(market.functions.taxBps().call())
        info["max_tax_bps"] = int(market.functions.MAX_TAX_BPS().call())
        info["tax_wallet"] = market.functions.taxWallet().call()
    except Exception as exc:  # noqa: BLE001
        import logging

        from web3.exceptions import BadFunctionCallOutput, ContractLogicError

        abi_errors: tuple[type[BaseException], ...] = (BadFunctionCallOutput, ContractLogicError, ValueError, AttributeError)
        try:
            from web3.exceptions import ABIFunctionNotFound  # type: ignore[attr-defined]

            abi_errors = (*abi_errors, ABIFunctionNotFound)
        except ImportError:
            pass
        if not isinstance(exc, abi_errors):
            raise
        logging.getLogger("rwa.market").warning("Marketplace tax fields unavailable: %s", exc)
        info["tax_bps"] = 0
        info["max_tax_bps"] = 100
        info["tax_wallet"] = None
    return info


@router.get("/fee")
def market_fee(_: User = Depends(get_current_user)):
    """Current Marketplace fee (new listings get this rate; open ones keep theirs)."""
    return _fee_info(contract("Marketplace"))


@router.put("/fee")
def set_market_fee(body: FeeBody, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    market = contract("Marketplace")
    cap = int(market.functions.MAX_FEE_BPS().call())
    if body.fee_bps < 0 or body.fee_bps > cap:
        raise HTTPException(
            status_code=400,
            detail=tr(f"Mức phí phải nằm trong khoảng 0% – {cap / 100:.2f}%.", f"Fee rate must be between 0% and {cap / 100:.2f}%."),
        )
    recipient = body.recipient or market.functions.feeRecipient().call()
    if not Web3.is_address(recipient) or int(recipient, 16) == 0:
        raise HTTPException(status_code=400, detail=tr("Địa chỉ ví nhận phí không hợp lệ.", "Invalid fee recipient wallet address."))
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="setMarketFee",
        contract_name="Marketplace",
        fn=market.functions.setFee(body.fee_bps, Web3.to_checksum_address(recipient)),
        db=db,
    )
    return _fee_info(market) | {"tx_hash": tx_hash}
