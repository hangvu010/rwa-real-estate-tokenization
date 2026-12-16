from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc, parse_positive_int
from app.core.i18n import tr
from app.models.db import AssetDossier, DocumentSignature, PrimarySaleRow, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import asset_token, contract, ensure_allowance, revert_detail, send_address_tx
from app.services.notify import notify, notify_address
from app.services.otp import check_otp, send_receipt
from app.services.wallet import finalizer
from app.api.signatures import consume_purchase_ack, require_signed_deed_for_sale

router = APIRouter(prefix="/sales", tags=["sales"])


class OpenSaleBody(BaseModel):
    asset_id: int
    amount: str  # raw asset units (18 decimals)
    price_per_token: str  # raw mUSDC (6 decimals) per 1 whole token


class BuySaleBody(BaseModel):
    amount: str
    # Payment 2FA (see app.services.otp): required for accounts with an email by default.
    otp_id: str | None = None
    otp_code: str | None = None


def _require_asset(asset_id: int, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    return row


def _is_frozen(token, address: str) -> bool:
    return bool(token.functions.isFrozen(Web3.to_checksum_address(address)).call())


def _seller_frozen(asset: RealEstate, seller: str) -> bool:
    """Best effort for the sale list: a read failure must not hide the sale."""
    try:
        return _is_frozen(asset_token(asset.token_address), seller)
    except Exception:
        return False


def _sale_payload(
    row: PrimarySaleRow, asset: RealEstate, seller_name: str | None, seller_frozen: bool = False
) -> dict:
    return {
        "id": row.id,
        "asset_id": asset.id,
        "title": asset.title,
        "symbol": asset.symbol,
        "subtype": asset.subtype,
        "token_address": asset.token_address,
        "seller": row.seller_address,
        "seller_username": seller_name,
        "price_per_token": row.price_per_token,
        "inventory": row.inventory,
        "proceeds_receiver": row.proceeds_receiver,
        "open": row.open,
        "tx_hash": row.tx_hash,
        "seller_frozen": seller_frozen,
    }


def _name_for(db: Session, address: str) -> str | None:
    target = address.lower()
    for user in db.query(User).all():
        if user.address.lower() == target:
            return user.username
    return None


@router.get("")
def list_sales(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.query(PrimarySaleRow).order_by(PrimarySaleRow.id.desc()).all()
    sale = contract("PrimarySale")
    out = []
    for row in rows:
        asset = db.get(RealEstate, row.real_estate_id)
        if not asset or not asset.token_address:
            continue
        try:
            seller, price, receiver, inventory, is_open = sale.functions.sales(
                Web3.to_checksum_address(asset.token_address)
            ).call()
            row.seller_address = seller
            row.price_per_token = str(price)
            row.proceeds_receiver = receiver
            row.inventory = str(inventory)
            row.open = bool(is_open)
            row.updated_at = datetime.utcnow()
        except Exception:
            pass
        frozen = _seller_frozen(asset, row.seller_address) if row.open else False
        out.append(_sale_payload(row, asset, _name_for(db, row.seller_address), frozen))
    db.commit()
    return out


def _valuation_gate(asset: RealEstate, price: int) -> dict | None:
    """Primary sale vs the appraiser oracle (docs/dinh-gia-ai-oracle.md): the issuer sets a price for
    the public, so a price far from a fresh appraisal is refused (VALUATION_SALE_GATE=block, band
    VALUATION_SALE_BAND). Without a fresh appraisal the sale opens with a warning."""
    from app.api.valuation import _price_check
    from app.core.config import get_settings

    s = get_settings()
    if s.valuation_sale_gate == "off":
        return None
    try:
        check = _price_check(asset, price, s.valuation_sale_band)
    except Exception:  # noqa: BLE001  (oracle unreachable: never block a sale on a read error)
        return None
    if check.get("level") == "outside" and s.valuation_sale_gate == "block":
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"{check['message']}. Vui lòng đặt giá gần giá thẩm định hơn hoặc thực hiện thẩm định lại trước khi mở bán.",
                f"{check['message']}. Please set a price closer to the appraised value or obtain a new appraisal first.",
            ),
        )
    return check


@router.post("")
def open_sale(
    body: OpenSaleBody,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    asset = _require_asset(body.asset_id, db)
    if asset.issuer_id != issuer.id:
        raise HTTPException(
            status_code=403,
            detail=tr("Chỉ đơn vị phát hành của tài sản mới được mở bán.", "Only the property issuer can open a primary sale."),
        )
    # Assets issued through a P0 dossier are sold only through OfferingEscrow (soft cap, escrow, refunds).
    if db.query(AssetDossier.id).filter(AssetDossier.real_estate_id == asset.id).first() is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "use_offering",
                "message": tr(
                    "Tài sản này được tạo qua hồ sơ phát hành và chỉ được mở bán qua quy trình Đợt chào bán chính thức.",
                    "This property was issued through a dossier and must be sold through a formal primary offering.",
                ),
            },
        )
    # Price vs the appraiser oracle first: a price far from a fresh appraisal is refused outright.
    valuation_check = _valuation_gate(asset, parse_positive_int(body.price_per_token, "price_per_token"))
    # EIP-712: the current legal deed must carry Issuer + Compliance signatures on DocumentRegistry.
    require_signed_deed_for_sale(asset, db)
    amount = parse_positive_int(body.amount, "amount")
    price = parse_positive_int(body.price_per_token, "price_per_token")
    token = asset_token(asset.token_address)
    sale = contract("PrimarySale")
    if bool(sale.functions.sales(Web3.to_checksum_address(asset.token_address)).call()[4]):
        raise HTTPException(status_code=400, detail=revert_detail("SaleAlreadyOpen()"))
    # Same order as PrimarySale.openSale: a frozen or de-whitelisted seller cannot deliver.
    if _is_frozen(token, issuer.address):
        raise HTTPException(status_code=400, detail=revert_detail("SellerFrozen(address)"))
    registry = contract("IdentityRegistry")
    if not registry.functions.isVerified(Web3.to_checksum_address(issuer.address)).call():
        raise HTTPException(status_code=400, detail=revert_detail("SellerNotVerified(address)"))
    balance = int(token.functions.balanceOf(Web3.to_checksum_address(issuer.address)).call())
    if balance < amount:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Ví phát hành chỉ có {fmt_tokens(balance, asset.symbol)}, ít hơn số lượng mở bán {fmt_tokens(amount, asset.symbol)}. Vui lòng phát hành thêm token trước.",
                f"Issuer wallet holds {fmt_tokens(balance, asset.symbol)}, which is less than the sale amount {fmt_tokens(amount, asset.symbol)}. Please issue more tokens first.",
            ),
        )
    ensure_allowance(
        token=token,
        owner=issuer.address,
        spender=sale.address,
        amount=amount,
        role_label=issuer.role_label,
        user_id=issuer.id,
        action="approvePrimarySale",
        contract_name="AssetToken",
        db=db,
    )
    tx_hash = send_address_tx(
        address=issuer.address,
        role_label=issuer.role_label,
        user_id=issuer.id,
        action="openSale",
        contract_name="PrimarySale",
        fn=sale.functions.openSale(
            Web3.to_checksum_address(asset.token_address),
            amount,
            price,
            Web3.to_checksum_address(issuer.address),
        ),
        db=db,
    )
    now = datetime.utcnow()
    row = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == asset.id).one_or_none()
    if row is None:
        row = PrimarySaleRow(
            real_estate_id=asset.id,
            seller_address=issuer.address,
            price_per_token=str(price),
            inventory=str(amount),
            proceeds_receiver=issuer.address,
            open=True,
            tx_hash=tx_hash,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.seller_address = issuer.address
        row.price_per_token = str(price)
        row.inventory = str(amount)
        row.proceeds_receiver = issuer.address
        row.open = True
        row.tx_hash = tx_hash
        row.updated_at = now
    db.commit()
    db.refresh(row)
    return _sale_payload(row, asset, issuer.username) | {"tx_hash": tx_hash, "valuation_check": valuation_check}


@router.post("/{asset_id}/buy")
def buy_sale(
    asset_id: int,
    body: BuySaleBody,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    asset = _require_asset(asset_id, db)
    amount = parse_positive_int(body.amount, "amount")
    sale = contract("PrimarySale")
    token_addr = Web3.to_checksum_address(asset.token_address)
    seller, price, _receiver, inventory, is_open = sale.functions.sales(token_addr).call()
    if not is_open:
        raise HTTPException(status_code=400, detail=tr("Đợt bán này đã đóng.", "This sale has closed."))
    if amount > int(inventory):
        raise HTTPException(
            status_code=400,
            detail=tr(f"Đợt bán chỉ còn {fmt_tokens(inventory, asset.symbol)}.", f"Only {fmt_tokens(inventory, asset.symbol)} remaining in this sale."),
        )
    # Same order as PrimarySale.buy: name the frozen party before any payment check.
    token = asset_token(asset.token_address)
    if _is_frozen(token, seller):
        raise HTTPException(status_code=400, detail=revert_detail("SellerFrozen(address)"))
    if _is_frozen(token, user.address):
        raise HTTPException(status_code=400, detail=revert_detail("BuyerFrozen(address)"))
    cost = int(sale.functions.quote(amount, int(price)).call())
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
    # EIP-712 PurchaseAck (read the signed deed, this amount, this price) before OTP and payment.
    ack = consume_purchase_ack(asset, user, amount, int(price), db)
    # Approval first: from a browser wallet it is its own transaction and the request is retried,
    # so the one-time OTP must not be spent before it.
    ensure_allowance(
        token=usdc,
        owner=user.address,
        spender=sale.address,
        amount=cost,
        role_label=user.role_label,
        user_id=user.id,
        action="approveSalePayment",
        contract_name="MockUSDC",
        db=db,
    )
    check_otp(
        db, user, tx_type="PRIMARY_BUY", target_id=asset.id, amount=amount, otp_id=body.otp_id, otp_code=body.otp_code
    )
    ctx = {"asset_id": asset.id, "amount": str(amount), "cost": str(cost), "seller": seller,
           "ack_id": ack.id if ack is not None else None}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="buyPrimary",
        contract_name="PrimarySale",
        fn=sale.functions.buy(token_addr, amount),
        db=db,
        wallet_action=("sales.buy", ctx),
    )
    return finish_primary_buy(db, user, tx_hash, ctx)


@finalizer("sales.buy")
def finish_primary_buy(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    """After PrimarySale.buy is mined (sent by the server or by the investor's wallet)."""
    asset = _require_asset(int(ctx["asset_id"]), db)
    amount, cost, seller = int(ctx["amount"]), int(ctx["cost"]), ctx["seller"]
    sale = contract("PrimarySale")
    token_addr = Web3.to_checksum_address(asset.token_address)
    token = asset_token(asset.token_address)
    usdc = contract("MockUSDC")
    ack = db.get(DocumentSignature, ctx["ack_id"]) if ctx.get("ack_id") else None
    if ack is not None:
        ack.status = "used"  # one PurchaseAck pays for one buy
        db.commit()
    row = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == asset.id).one_or_none()
    if row is not None:
        _seller, price2, receiver, inventory2, is_open2 = sale.functions.sales(token_addr).call()
        row.price_per_token = str(price2)
        row.proceeds_receiver = receiver
        row.inventory = str(inventory2)
        row.open = bool(is_open2)
        row.updated_at = datetime.utcnow()
        db.commit()
    bought = f"{fmt_tokens(amount, asset.symbol)} của «{asset.title}» với giá {fmt_usdc(cost)}"
    bought_en = f"{fmt_tokens(amount, asset.symbol)} of '{asset.title}' for {fmt_usdc(cost)}"
    notify(
        db,
        user.id,
        "trade",
        f"Mua sơ cấp {asset.symbol} thành công",
        f"Bạn đã mua {bought}.",
        title_en=f"Primary purchase confirmed: {asset.symbol}",
        message_en=f"You purchased {bought_en}.",
        tx_hash=tx_hash,
        link=f"/dashboard/assets/{asset.id}",
    )
    notify_address(
        db,
        seller,
        "trade",
        f"Đợt bán {asset.symbol} có giao dịch mới",
        f"{user.display_name} đã mua {bought}.",
        title_en=f"New primary sale order: {asset.symbol}",
        message_en=f"{user.display_name} purchased {bought_en}.",
        tx_hash=tx_hash,
        link="/dashboard/sale",
    )
    send_receipt(
        db,
        user,
        title=tr(f"Mua sơ cấp {asset.symbol}", f"Primary purchase: {asset.symbol}"),
        lines=[
            tr(f"Tài sản: {asset.title}", f"Property: {asset.title}"),
            tr(f"Số lượng: {fmt_tokens(amount, asset.symbol)}", f"Quantity: {fmt_tokens(amount, asset.symbol)}"),
            tr(f"Thanh toán: {fmt_usdc(cost)}", f"Total paid: {fmt_usdc(cost)}"),
        ],
        tx_hash=tx_hash,
    )
    return {
        "asset_id": asset.id,
        "amount": str(amount),
        "cost": str(cost),
        "tx_hash": tx_hash,
        "token_balance": str(token.functions.balanceOf(Web3.to_checksum_address(user.address)).call()),
        "usdc_balance": str(usdc.functions.balanceOf(Web3.to_checksum_address(user.address)).call()),
        "seller": seller,
        "ack_digest": ack.digest if ack is not None else None,
        "ack_tx_hash": ack.tx_hash if ack is not None else None,
    }


@router.post("/{asset_id}/close")
def close_sale(
    asset_id: int,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    asset = _require_asset(asset_id, db)
    if asset.issuer_id != issuer.id:
        raise HTTPException(
            status_code=403,
            detail=tr("Chỉ đơn vị phát hành của tài sản mới được đóng đợt bán.", "Only the property issuer can close this sale."),
        )
    sale = contract("PrimarySale")
    tx_hash = send_address_tx(
        address=issuer.address,
        role_label=issuer.role_label,
        user_id=issuer.id,
        action="closeSale",
        contract_name="PrimarySale",
        fn=sale.functions.closeSale(Web3.to_checksum_address(asset.token_address)),
        db=db,
    )
    row = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == asset.id).one_or_none()
    if row is not None:
        row.open = False
        row.updated_at = datetime.utcnow()
        db.commit()
    return {"asset_id": asset.id, "open": False, "tx_hash": tx_hash}
