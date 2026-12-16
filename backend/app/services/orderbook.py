"""Off-chain EIP-712 secondary market order book and matching engine (P2-02 / spec F5).

Responsibilities:
- Build EIP-712 Order / CancelOrder typed data matching `contracts/src/OrderSettlement.sol`.
- Pre-validate signed orders (signature, expiry, nonce, price band, asset tradable,
  ONCHAINID + KYC + freeze + NQ05 foreignOnly, per-asset halt) without signing for investors.
- Price-time priority matching (buy highest price first, sell lowest price first, FIFO tie-break),
  execution price fixed to `sell.pricePerToken`, partial fills, self-trade prevention
  (same maker address OR same ONCHAINID).
- Operator settlement (`OrderSettlement.settle`) via `ORDER_SETTLEMENT_OPERATOR_KEY`, keeping
  reverted orders on the book with `error_code` and investor notifications.
- Sync on-chain `OrderSettled`, `OrderCancelled`, `NonceIncremented`, `TradingPausedUpdated`
  via `ChainSyncCursor`, plus Compliance per-asset halt/resume.
- Hash-chained audit log (`workflow.append_audit`) on every order, fill, and halt transition.
"""

from __future__ import annotations
from app.services.sync_cursor import get_or_create_cursor

import logging
import secrets
import threading
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc
from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import (
    AssetDossier,
    AssetTradingHalt,
    ChainSyncCursor,
    InvestorProfile,
    LinkedWallet,
    Order,
    OrderFill,
    RealEstate,
    User,
)
from app.services import eip712, onchainid, workflow as wf
from app.services.chain import (
    REVERT_MESSAGES,
    ChainError,
    _revert_text,
    asset_token,
    contract,
    expected_chain_id,
    friendly_revert,
    get_web3,
    load_abi,
    load_deployments,
    revert_detail,
    send_role_tx,
    send_signed_tx,
)
from app.services.notify import notify, user_by_address

log = logging.getLogger("rwa.orderbook")

E18 = 10**18
BPS = 10_000
SIDE_BUY = 0
SIDE_SELL = 1
ACTIVE_ORDER_STATUSES = ("open", "partially_filled")
CANCELLABLE_STATUSES = ("open", "partially_filled", "halted")
CURSOR_KEY = "order-settlement"
LOG_CHUNK = 10_000
ZERO_ADDR = "0x" + "00" * 20

ORDERBOOK_EVENTS = (
    "OrderSettled",
    "OrderCancelled",
    "NonceIncremented",
    "TradingPausedUpdated",
)


class OrderbookError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "orderbook_error"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


# ------------------------------------------------------------------ chain adapters


def order_settlement_address() -> str:
    s = get_settings()
    addr = (s.order_settlement_address or "").strip() or load_deployments().get("OrderSettlement")
    if not addr:
        raise ChainError(
            tr(
                "Hệ thống sổ lệnh giao dịch chưa sẵn sàng trên môi trường này.",
                "Secondary order book trading is not available on this environment yet.",
            )
        )
    return Web3.to_checksum_address(addr)


def settlement_contract():
    return contract("OrderSettlement", address=order_settlement_address())


def _identity_registry_for(token):
    reg_addr = Web3.to_checksum_address(token.functions.identityRegistry().call())
    return get_web3().eth.contract(address=reg_addr, abi=load_abi("ClaimIdentityRegistry"))


def _valuation_oracle(address: str | None = None):
    addr = address or load_deployments().get("ValuationOracle")
    if not addr or int(addr, 16) == 0:
        return None
    return contract("ValuationOracle", address=Web3.to_checksum_address(addr))


def chain_now() -> int:
    import time

    wall = int(time.time())
    try:
        return max(wall, int(get_web3().eth.get_block("latest")["timestamp"]))
    except Exception:  # noqa: BLE001
        return wall


def settlement_domain() -> dict:
    s_contract = settlement_contract()
    cid = expected_chain_id(get_web3())
    return eip712.make_order_settlement_domain(cid, s_contract.address)


def _hx(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    if hasattr(value, "hex") and not isinstance(value, str):
        text = value.hex()
    else:
        text = str(value)
    return text if text.startswith("0x") else "0x" + text


def _remaining(order: Order) -> int:
    return max(0, int(order.amount_raw) - int(order.filled_raw or "0"))


def _side_int(side: str | int) -> int:
    if isinstance(side, int) and not isinstance(side, bool):
        if side in (0, 1):
            return side
        raise OrderbookError(
            tr("Loại lệnh phải là mua hoặc bán.", "Order side must be buy or sell."),
            400,
            "invalid_side",
        )
    text = str(side).strip().lower()
    if text in ("0", "buy"):
        return 0
    if text in ("1", "sell"):
        return 1
    raise OrderbookError(
        tr("Loại lệnh phải là mua hoặc bán.", "Order side must be buy or sell."),
        400,
        "invalid_side",
    )


def _side_label(side: str | int) -> str:
    return "buy" if _side_int(side) == 0 else "sell"


def _order_tuple(order: Order) -> tuple:
    return (
        Web3.to_checksum_address(order.maker),
        Web3.to_checksum_address(order.asset_token),
        _side_int(order.side),
        int(order.amount_raw),
        int(order.price_raw),
        int(order.expiry),
        int(order.nonce),
        int(order.salt),
    )


# ------------------------------------------------------------------ wallet & identity helpers


def user_wallets(db: Session, user: User, *, include_unlinked: bool = False) -> list[str]:
    statuses = ("approved", "unlinked") if include_unlinked else ("approved",)
    rows = (
        db.query(LinkedWallet)
        .filter(LinkedWallet.user_id == user.id, LinkedWallet.status.in_(statuses))
        .order_by(LinkedWallet.id.asc())
        .all()
    )
    out: list[str] = []
    seen: set[str] = set()
    if user.address and Web3.is_address(user.address):
        cs = Web3.to_checksum_address(user.address)
        out.append(cs)
        seen.add(cs.lower())
    for row in rows:
        if row.address and Web3.is_address(row.address):
            cs = Web3.to_checksum_address(row.address)
            if cs.lower() not in seen:
                out.append(cs)
                seen.add(cs.lower())
    return out


def resolve_user_wallet(db: Session, user: User, requested: str | None) -> str:
    wallets = user_wallets(db, user)
    if not requested:
        if not user.address or not Web3.is_address(user.address):
            raise OrderbookError(
                tr("Tài khoản chưa có địa chỉ ví hợp lệ.", "Your account does not have a valid wallet address."),
                400,
                "invalid_wallet",
            )
        return Web3.to_checksum_address(user.address)
    if not Web3.is_address(requested.strip()):
        raise OrderbookError(
            tr("Địa chỉ ví đặt lệnh không hợp lệ.", "Invalid wallet address."),
            400,
            "invalid_wallet",
        )
    cs = Web3.to_checksum_address(requested.strip())
    if cs.lower() not in {w.lower() for w in wallets}:
        raise OrderbookError(
            tr(
                "Ví này không thuộc tài khoản của bạn hoặc chưa được duyệt liên kết.",
                "This wallet does not belong to your account or has not been approved yet.",
            ),
            403,
            "not_owner",
        )
    return cs


def is_order_owner(db: Session, order: Order, user: User) -> bool:
    if order.user_id is not None:
        return order.user_id == user.id
    wallets_lower = {w.lower() for w in user_wallets(db, user, include_unlinked=False)}
    return order.maker.lower() in wallets_lower


def _find_owner_user(db: Session, address: str, cached_user_id: int | None = None) -> User | None:
    if cached_user_id is not None:
        u = db.get(User, cached_user_id)
        if u is not None:
            return u
    u = user_by_address(db, address)
    if u is not None:
        return u
    lw = (
        db.query(LinkedWallet)
        .filter(
            LinkedWallet.address_lower == address.lower(),
            LinkedWallet.status.in_(("approved", "unlinked")),
        )
        .order_by(LinkedWallet.id.desc())
        .first()
    )
    return db.get(User, lw.user_id) if lw is not None else None


def _notify_order_owner(
    db: Session,
    order: Order,
    title: str,
    message: str,
    *,
    title_en: str | None = None,
    message_en: str | None = None,
    tx_hash: str | None = None,
) -> None:
    owner = _find_owner_user(db, order.maker, order.user_id)
    if owner is not None:
        notify(
            db,
            owner.id,
            "trade",
            title,
            message,
            title_en=title_en,
            message_en=message_en,
            tx_hash=tx_hash,
            link="/dashboard/market",
        )


def _resolve_identity_for_order(db: Session, order: Order) -> str | None:
    if order.maker_identity:
        return order.maker_identity.lower()
    try:
        tok = asset_token(order.asset_token)
        reg = _identity_registry_for(tok)
        ident = reg.functions.identity(Web3.to_checksum_address(order.maker)).call()
        if ident and int(ident, 16) != 0:
            return Web3.to_checksum_address(ident).lower()
    except Exception:  # noqa: BLE001
        pass
    try:
        ident = onchainid.identity_of(order.maker)
        if ident:
            return ident.lower()
    except Exception:  # noqa: BLE001
        pass
    owner = _find_owner_user(db, order.maker, order.user_id)
    if owner is not None:
        prof = db.query(InvestorProfile).filter(InvestorProfile.user_id == owner.id).one_or_none()
        if prof and prof.onchain_identity:
            return prof.onchain_identity.lower()
    return None


def _is_self_trade(db: Session, buy: Order, sell: Order) -> bool:
    if buy.maker.lower() == sell.maker.lower():
        return True
    if buy.user_id is not None and sell.user_id is not None and buy.user_id == sell.user_id:
        return True
    buy_ident = _resolve_identity_for_order(db, buy)
    sell_ident = _resolve_identity_for_order(db, sell)
    if buy_ident and sell_ident and buy_ident == sell_ident:
        return True
    return False


# ------------------------------------------------------------------ price band & eligibility


def price_band_for_asset(token_addr: str) -> dict:
    token_cs = Web3.to_checksum_address(token_addr)
    s_contract = settlement_contract()
    band_bps = int(s_contract.functions.priceBandBps(token_cs).call())
    tok = asset_token(token_cs)
    ref_price = int(tok.functions.valuationPerToken().call())
    oracle_error: str | None = None

    if ref_price == 0:
        try:
            oracle_addr = s_contract.functions.valuationOracle().call()
        except Exception:  # noqa: BLE001
            oracle_addr = None
        oracle = _valuation_oracle(oracle_addr) if oracle_addr and int(oracle_addr, 16) != 0 else None
        if oracle is not None:
            v = oracle.functions.latestValuation(token_cs).call()
            value_usdc = int(v[0])
            valid_until = int(v[3])
            flagged = bool(v[6])
            if value_usdc > 0:
                if flagged:
                    oracle_error = "oracle_flagged"
                elif chain_now() > valid_until:
                    oracle_error = "oracle_expired"
                else:
                    supply = int(tok.functions.totalSupply().call())
                    if supply > 0:
                        ref_price = (value_usdc * E18) // supply

    if ref_price > 0:
        max_diff = (ref_price * band_bps) // BPS
        min_price = ref_price - max_diff
        max_price = ref_price + max_diff
    else:
        min_price = None
        max_price = None

    return {
        "reference_price_raw": str(ref_price) if ref_price > 0 else None,
        "band_bps": band_bps,
        "band_pct": round(band_bps / 100, 2),
        "min_price_raw": str(min_price) if min_price is not None else None,
        "max_price_raw": str(max_price) if max_price is not None else None,
        "oracle_error": oracle_error,
        "skipped": ref_price == 0 and oracle_error is None,
    }


def _find_dossier(db: Session, asset: RealEstate) -> AssetDossier | None:
    d = db.query(AssetDossier).filter(AssetDossier.real_estate_id == asset.id).first()
    if d is None and asset.token_address:
        d = (
            db.query(AssetDossier)
            .filter(func.lower(AssetDossier.token_address) == asset.token_address.lower())
            .first()
        )
    return d


def _ensure_asset_tradable(db: Session, asset: RealEstate) -> None:
    if not asset.token_address or (asset.status or "") == "draft":
        raise OrderbookError(
            tr("Tài sản chưa được số hóa để giao dịch.", "This property has not been tokenized for trading yet."),
            400,
            "asset_not_tokenized",
        )
    dossier = _find_dossier(db, asset)
    if dossier is not None:
        if dossier.state != "operating":
            raise OrderbookError(
                tr(
                    "Tài sản hiện chưa ở trạng thái vận hành để giao dịch.",
                    "This property is not in an active trading state yet.",
                ),
                409,
                "asset_not_tradable",
            )
        if dossier.offerings:
            latest_off = max(dossier.offerings, key=lambda o: o.id)
            if latest_off.state not in ("succeeded", "settled"):
                raise OrderbookError(
                    tr(
                        "Đợt chào bán sơ cấp của tài sản này chưa hoàn tất.",
                        "The primary offering for this property has not completed yet.",
                    ),
                    409,
                    "offering_not_succeeded",
                )
    elif asset.status != "tokenized":
        raise OrderbookError(
            tr("Tài sản hiện không cho phép giao dịch.", "This property is not currently available for trading."),
            409,
            "asset_not_tradable",
        )


def _is_asset_halted(db: Session, asset: RealEstate) -> tuple[bool, str]:
    halt = db.query(AssetTradingHalt).filter(AssetTradingHalt.asset_id == asset.id).one_or_none()
    if halt and halt.halted:
        return True, halt.reason or tr("Tài sản đang tạm dừng giao dịch.", "Trading is paused for this property.")
    if asset.token_address:
        try:
            s_contract = settlement_contract()
            if bool(s_contract.functions.paused().call()):
                return True, tr("Giao dịch đang tạm dừng trên toàn hệ thống.", "Trading is currently paused platform-wide.")
            if bool(s_contract.functions.tradingPaused(Web3.to_checksum_address(asset.token_address)).call()):
                return True, tr("Giao dịch sổ lệnh của tài sản này đang tạm dừng.", "Order book trading is paused for this property.")
        except Exception:  # noqa: BLE001
            pass
    return False, ""


def _ensure_not_halted(db: Session, asset: RealEstate) -> None:
    halt = db.query(AssetTradingHalt).filter(AssetTradingHalt.asset_id == asset.id).one_or_none()
    if halt and halt.halted:
        raise OrderbookError(revert_detail("TradingPaused(address)"), 409, "trading_paused")
    s_contract = settlement_contract()
    if bool(s_contract.functions.paused().call()):
        raise OrderbookError(revert_detail("EnforcedPause()"), 409, "enforced_pause")
    if bool(s_contract.functions.tradingPaused(Web3.to_checksum_address(asset.token_address)).call()):
        raise OrderbookError(revert_detail("TradingPaused(address)"), 409, "trading_paused")


def _ensure_maker_eligible(db: Session, user: User, maker_cs: str, token_cs: str) -> str | None:
    tok = asset_token(token_cs)
    if bool(tok.functions.paused().call()):
        raise OrderbookError(revert_detail("EnforcedPause()"), 409, "token_paused")
    if bool(tok.functions.isFrozen(maker_cs).call()):
        raise OrderbookError(revert_detail("AccountFrozen(address)"), 400, "account_frozen")

    reg = _identity_registry_for(tok)
    if not bool(reg.functions.isVerified(maker_cs).call()):
        raise OrderbookError(revert_detail("NotVerified(address)"), 400, "not_verified")

    ident: str | None = None
    has_identity_fn = hasattr(reg.functions, "identity")
    if has_identity_fn:
        try:
            raw_ident = reg.functions.identity(maker_cs).call()
            if raw_ident and int(raw_ident, 16) != 0:
                ident = Web3.to_checksum_address(raw_ident)
        except Exception:  # noqa: BLE001
            has_identity_fn = False

    prof = db.query(InvestorProfile).filter(InvestorProfile.user_id == user.id).one_or_none()
    if prof is not None:
        if prof.kyc_status != "approved":
            raise OrderbookError(
                tr(
                    "Hồ sơ KYC của bạn chưa được phê duyệt hoặc đã bị thu hồi.",
                    "Your KYC profile has not been approved or has been revoked.",
                ),
                400,
                "kyc_not_approved",
            )
        if prof.kyc_expires_at is not None and prof.kyc_expires_at <= datetime.utcnow():
            raise OrderbookError(
                tr(
                    "Hồ sơ KYC của bạn đã hết hạn. Vui lòng cập nhật lại trước khi đặt lệnh.",
                    "Your KYC verification has expired. Please renew it before placing orders.",
                ),
                400,
                "kyc_expired",
            )
        if ident is not None and prof.onchain_identity and ident.lower() != prof.onchain_identity.lower():
            raise OrderbookError(
                tr(
                    "Hồ sơ định danh số của ví không khớp với hồ sơ KYC của bạn.",
                    "This wallet's Digital Identity does not match your KYC profile.",
                ),
                403,
                "identity_mismatch",
            )
        if ident is None and prof.onchain_identity:
            ident = Web3.to_checksum_address(prof.onchain_identity)

    if ident is None:
        raise OrderbookError(
            tr(
                "Ví của bạn chưa có hồ sơ định danh số hợp lệ.",
                "Your wallet does not have an active Digital Identity yet.",
            ),
            400,
            "missing_onchainid",
        )

    try:
        foreign_only = bool(tok.functions.foreignOnly().call())
    except Exception:  # noqa: BLE001
        foreign_only = False
    if foreign_only and not bool(reg.functions.isForeign(maker_cs).call()):
        raise OrderbookError(
            tr(
                "Tài sản này chỉ dành cho NĐT nước ngoài giao dịch.",
                "This property is restricted to Foreign Investors Only.",
            ),
            403,
            "foreign_only",
        )
    return ident


# ------------------------------------------------------------------ typed-data & submission


def build_order_typed_data(
    db: Session,
    *,
    asset: RealEstate,
    user: User,
    side: str | int,
    amount: int,
    price: int,
    expiry: int | None,
    salt: int | None,
    wallet_addr: str | None = None,
) -> dict:
    if not asset.token_address:
        raise OrderbookError(tr("Tài sản chưa được số hóa.", "This property has not been tokenized yet."), 404, "asset_not_tokenized")
    maker_cs = resolve_user_wallet(db, user, wallet_addr)
    token_cs = Web3.to_checksum_address(asset.token_address)
    side_i = _side_int(side)
    if amount <= 0 or amount >= 2**256:
        raise OrderbookError(tr("Số lượng lệnh không hợp lệ.", "Invalid order quantity."), 400, "bad_amount")
    if price <= 0 or price >= 2**256:
        raise OrderbookError(tr("Giá đặt lệnh không hợp lệ.", "Invalid order price."), 400, "bad_price")
    now = chain_now()
    exp = int(expiry) if expiry is not None else now + 7 * 86400
    if exp <= 0 or exp >= 2**63:
        raise OrderbookError(tr("Thời hạn lệnh không hợp lệ.", "Invalid order expiration time."), 400, "bad_expiry")
    slt = int(salt) if salt is not None else secrets.randbits(64)
    if slt < 0 or slt >= 2**256:
        raise OrderbookError(tr("Mã định danh lệnh không hợp lệ.", "Invalid order identifier."), 400, "bad_salt")

    s_contract = settlement_contract()
    nonce = int(s_contract.functions.nonces(maker_cs).call())
    domain = eip712.make_order_settlement_domain(expected_chain_id(get_web3()), s_contract.address)
    typed = eip712.order_typed_data(
        domain,
        maker=maker_cs,
        asset_token=token_cs,
        side=side_i,
        amount=amount,
        price_per_token=price,
        expiry=exp,
        nonce=nonce,
        salt=slt,
    )
    return {"typed": typed, "maker": maker_cs, "token": token_cs, "nonce": nonce}


def build_cancel_typed_data(order: Order) -> dict:
    domain = settlement_domain()
    return eip712.cancel_order_typed_data(domain, order_hash=order.order_hash)


def submit_order(
    db: Session,
    *,
    user: User,
    order_msg: dict,
    signature: str,
    asset_id: int | None = None,
) -> tuple[Order, list[OrderFill]]:
    if not signature or not isinstance(signature, str):
        raise OrderbookError(
            tr("Thiếu chữ ký xác nhận số của lệnh.", "Missing digital signature for this order."),
            400,
            "missing_signature",
        )

    maker_raw = order_msg.get("maker")
    token_raw = order_msg.get("assetToken")
    if not maker_raw or not Web3.is_address(str(maker_raw)):
        raise OrderbookError(tr("Địa chỉ ví đặt lệnh không hợp lệ.", "Invalid wallet address."), 400, "invalid_maker")
    if not token_raw or not Web3.is_address(str(token_raw)):
        raise OrderbookError(tr("Địa chỉ token tài sản không hợp lệ.", "Invalid property token address."), 400, "invalid_asset")

    maker_cs = resolve_user_wallet(db, user, str(maker_raw))
    token_cs = Web3.to_checksum_address(str(token_raw))

    asset = (
        db.get(RealEstate, asset_id)
        if asset_id is not None
        else db.query(RealEstate).filter(func.lower(RealEstate.token_address) == token_cs.lower()).first()
    )
    if asset is None or not asset.token_address:
        raise OrderbookError(tr("Không tìm thấy tài sản tương ứng.", "Property not found."), 404, "asset_not_found")
    if asset.token_address.lower() != token_cs.lower():
        raise OrderbookError(tr("Thông tin token không khớp với tài sản đã chọn.", "Token address does not match the selected property."), 400, "asset_mismatch")

    side_i = _side_int(order_msg["side"])
    amount = int(order_msg["amount"])
    price = int(order_msg["pricePerToken"])
    expiry = int(order_msg["expiry"])
    nonce = int(order_msg["nonce"])
    salt = int(order_msg["salt"])

    if amount <= 0 or amount >= 2**256:
        raise OrderbookError(tr("Số lượng lệnh phải lớn hơn 0.", "Order quantity must be greater than 0."), 400, "bad_amount")
    if price <= 0 or price >= 2**256:
        raise OrderbookError(tr("Giá đặt lệnh phải lớn hơn 0.", "Order price must be greater than 0."), 400, "bad_price")
    if (amount * price) // E18 <= 0:
        raise OrderbookError(tr("Giá trị lệnh quá nhỏ.", "Order value is too small."), 400, "bad_amount")
    if expiry <= 0 or expiry >= 2**63:
        raise OrderbookError(tr("Thời hạn lệnh không hợp lệ.", "Invalid order expiration time."), 400, "bad_expiry")
    if nonce < 0 or nonce >= 2**63:
        raise OrderbookError(tr("Số thứ tự lệnh không hợp lệ.", "Invalid order sequence number."), 400, "bad_nonce")
    if salt < 0 or salt >= 2**256:
        raise OrderbookError(tr("Mã định danh lệnh không hợp lệ.", "Invalid order identifier."), 400, "bad_salt")

    _ensure_asset_tradable(db, asset)
    _ensure_not_halted(db, asset)
    ident = _ensure_maker_eligible(db, user, maker_cs, token_cs)

    now = chain_now()
    if expiry < now:
        raise OrderbookError(tr("Lệnh đã hết hạn hiệu lực.", "This order has expired."), 400, "order_expired")

    s_contract = settlement_contract()
    current_nonce = int(s_contract.functions.nonces(maker_cs).call())
    if nonce != current_nonce:
        raise OrderbookError(
            tr(
                "Lệnh đã cũ hoặc không còn hiệu lực. Vui lòng tạo lại lệnh mới.",
                "This order is outdated or no longer valid. Please create a new order.",
            ),
            400,
            "invalid_nonce",
        )

    domain = eip712.make_order_settlement_domain(expected_chain_id(get_web3()), s_contract.address)
    typed = eip712.order_typed_data(
        domain,
        maker=maker_cs,
        asset_token=token_cs,
        side=side_i,
        amount=amount,
        price_per_token=price,
        expiry=expiry,
        nonce=nonce,
        salt=salt,
    )
    try:
        recovered = eip712.recover(typed, signature)
    except (eip712.SignatureError, ValueError) as exc:
        raise OrderbookError(
            tr(f"Chữ ký xác nhận số không hợp lệ: {exc}", f"Invalid digital signature: {exc}"),
            400,
            "invalid_signature",
        ) from exc
    if Web3.to_checksum_address(recovered) != maker_cs:
        raise OrderbookError(
            tr(
                f"Chữ ký thuộc ví {recovered}, không khớp với ví đặt lệnh {maker_cs}.",
                f"Signature belongs to wallet {recovered}, expected {maker_cs}.",
            ),
            400,
            "invalid_signature",
        )

    order_hash = eip712.digest_of(typed)
    if db.query(Order).filter(func.lower(Order.order_hash) == order_hash.lower()).first() is not None:
        raise OrderbookError(tr("Lệnh này đã tồn tại trên sổ lệnh.", "This order already exists on the order book."), 409, "duplicate_order")
    order_hash_bytes = bytes.fromhex(order_hash[2:])
    if bool(s_contract.functions.cancelled(order_hash_bytes).call()):
        raise OrderbookError(revert_detail("OrderAlreadyCancelled(bytes32)"), 400, "order_cancelled")
    already_filled = int(s_contract.functions.filled(order_hash_bytes).call())
    if already_filled >= amount:
        raise OrderbookError(tr("Lệnh này đã được khớp hết trước đó.", "This order has already been fully filled."), 400, "already_filled")

    band = price_band_for_asset(token_cs)
    if band["oracle_error"] == "oracle_flagged":
        raise OrderbookError(revert_detail("OracleValuationFlagged(address)"), 400, "oracle_flagged")
    if band["oracle_error"] == "oracle_expired":
        raise OrderbookError(revert_detail("OracleValuationExpired(address,uint64)"), 400, "oracle_expired")
    if band["min_price_raw"] is not None and band["max_price_raw"] is not None:
        min_p, max_p = int(band["min_price_raw"]), int(band["max_price_raw"])
        if price < min_p or price > max_p:
            raise OrderbookError(
                tr(
                    f"Giá đặt lệnh nằm ngoài biên độ cho phép ({fmt_usdc(min_p)} – {fmt_usdc(max_p)}, "
                    f"±{band['band_pct']}% so với định giá {fmt_usdc(int(band['reference_price_raw']))}).",
                    f"Order price is outside the allowed band ({fmt_usdc(min_p)} – {fmt_usdc(max_p)}, "
                    f"±{band['band_pct']}% around valuation {fmt_usdc(int(band['reference_price_raw']))}).",
                ),
                400,
                "price_outside_band",
            )

    now_dt = datetime.utcnow()
    row = Order(
        asset_id=asset.id,
        user_id=user.id,
        maker=maker_cs,
        maker_identity=ident,
        asset_token=token_cs,
        side=_side_label(side_i),
        amount_raw=str(amount),
        filled_raw=str(already_filled),
        price_raw=str(price),
        expiry=expiry,
        nonce=nonce,
        salt=str(salt),
        order_hash=order_hash,
        signature=signature,
        status="partially_filled" if already_filled > 0 else "open",
        created_at=now_dt,
        updated_at=now_dt,
    )
    db.add(row)
    db.flush()
    wf.append_audit(
        db,
        "order",
        row.id,
        "none",
        row.status,
        user,
        {"now": now_dt, "reason": f"submit {row.side} order {order_hash[:10]}"},
    )
    db.commit()
    db.refresh(row)

    fills = match_asset_orders(db, asset)
    db.refresh(row)
    return row, fills


# ------------------------------------------------------------------ matching & settlement


_REVERT_CODE_RULES: tuple[tuple[str, str, str], ...] = (
    ("InsufficientPaymentAllowance(uint256,uint256)", "insufficient_allowance", "buy"),
    ("InsufficientPayment(uint256,uint256)", "insufficient_balance", "buy"),
    ("InsufficientAssetAllowance(uint256,uint256)", "insufficient_allowance", "sell"),
    ("InsufficientAssetBalance(uint256,uint256)", "insufficient_balance", "sell"),
    ("TokensLocked(address,uint256)", "tokens_locked", "sell"),
    ("TradingPaused(address)", "trading_paused", "global"),
    ("EnforcedPause()", "enforced_pause", "global"),
    ("OrderPriceOutsideBand(address,uint256,uint256,uint16)", "price_outside_band", "global"),
    ("OracleValuationExpired(address,uint64)", "oracle_expired", "global"),
    ("OracleValuationFlagged(address)", "oracle_flagged", "global"),
    ("NotForeignResident(address)", "not_foreign_resident", "buy"),
    ("ForeignCapExceeded(uint256,uint256)", "foreign_cap_exceeded", "buy"),
    ("MaxHoldersReached(uint256)", "max_holders_reached", "buy"),
    ("OrderExpired(bytes32,uint64)", "order_expired", "both"),
    ("OrderAlreadyCancelled(bytes32)", "order_cancelled", "both"),
    ("InvalidOrderNonce(address,uint256,uint256)", "invalid_nonce", "both"),
    ("InvalidOrderSignature(address,address)", "invalid_signature", "both"),
    ("NotVerified(address)", "not_verified", "both"),
    ("AccountFrozen(address)", "account_frozen", "both"),
)

_REVERT_SELECTORS_MAP: dict[str, tuple[str, str]] = {
    "0x" + Web3.keccak(text=sig)[:4].hex().removeprefix("0x"): (code, target)
    for sig, code, target in _REVERT_CODE_RULES
}


_REVERT_TEXT_MAP: list[tuple[str, str, str]] = [
    (msg.lower(), code, target)
    for sig, code, target in _REVERT_CODE_RULES
    for msg in REVERT_MESSAGES.get(sig, ())
    if msg
]


def _classify_settle_error(text: str) -> tuple[str, str]:
    lower = (text or "").lower()
    for selector, info in _REVERT_SELECTORS_MAP.items():
        if selector in lower:
            return info
    for msg_lower, code, target in _REVERT_TEXT_MAP:
        if msg_lower in lower:
            return code, target
    for sig, code, target in _REVERT_CODE_RULES:
        name = sig.split("(", 1)[0].lower()
        if name in lower:
            return code, target
    if "allowance" in lower or "quyền chi tiêu" in lower or "quyền chuyển" in lower:
        return "insufficient_allowance", "both"
    if "insufficient" in lower or "balance" in lower or "không đủ" in lower:
        return "insufficient_balance", "both"
    return "settle_reverted", "both"


def _operator_key() -> str:
    s = get_settings()
    pk = (s.order_settlement_operator_key or "").strip()
    if not pk:
        raise ChainError(
            tr(
                "Hệ thống khớp lệnh chưa được cấu hình đầy đủ. Vui lòng liên hệ quản trị viên.",
                "Order settlement service is not configured. Please contact the administrator.",
            )
        )
    return pk


def _submit_settle_tx(
    db: Session,
    *,
    buy: Order,
    sell: Order,
    fill_amount: int,
    exec_price: int,
) -> tuple[str, int, int, int]:
    s_contract = settlement_contract()
    buy_sig = bytes.fromhex(buy.signature.removeprefix("0x"))
    sell_sig = bytes.fromhex(sell.signature.removeprefix("0x"))
    fn = s_contract.functions.settle(
        _order_tuple(buy),
        buy_sig,
        _order_tuple(sell),
        sell_sig,
        int(fill_amount),
    )
    pk = _operator_key()
    tx_hash = send_signed_tx(
        private_key=pk,
        role_label="operator",
        user_id=None,
        action="settleOrder",
        contract_name="OrderSettlement",
        fn=fn,
        db=db,
    )

    cost = (int(fill_amount) * int(exec_price)) // E18
    fee = (cost * 50) // BPS
    tax = (cost * 10) // BPS
    try:
        receipt = get_web3().eth.get_transaction_receipt(tx_hash)
        settled_logs = list(s_contract.events.OrderSettled().process_receipt(receipt))
        if settled_logs:
            args = settled_logs[-1]["args"]
            return tx_hash, int(args["cost"]), int(args["fee"]), int(args["tax"])
    except Exception:  # noqa: BLE001
        pass
    try:
        q_cost, q_fee, q_tax, _proceeds = s_contract.functions.quoteSettlement(int(fill_amount), int(exec_price)).call()
        return tx_hash, int(q_cost), int(q_fee), int(q_tax)
    except Exception:  # noqa: BLE001
        return tx_hash, cost, fee, tax


def expire_stale_orders(db: Session, asset_id: int | None = None) -> int:
    now_ts = chain_now()
    now_dt = datetime.utcnow()
    q = db.query(Order).filter(Order.status.in_(ACTIVE_ORDER_STATUSES), Order.expiry < now_ts)
    if asset_id is not None:
        q = q.filter(Order.asset_id == asset_id)
    stale = q.order_by(Order.id.asc()).all()
    if not stale:
        return 0
    for order in stale:
        old = order.status
        order.status = "expired"
        order.updated_at = now_dt
        wf.append_audit(
            db,
            "order",
            order.id,
            old,
            "expired",
            None,
            {"now": now_dt, "reason": "order expired"},
        )
    db.commit()
    return len(stale)


def _apply_order_fill_progress(
    db: Session,
    order: Order,
    *,
    new_filled: int,
    tx_hash: str,
    now_dt: datetime,
    reason: str,
) -> None:
    old_status = order.status
    capped = min(int(order.amount_raw), max(0, int(new_filled)))
    order.filled_raw = str(capped)
    order.error_code = None
    if capped >= int(order.amount_raw):
        order.status = "filled"
    elif order.status == "open":
        order.status = "partially_filled"
    order.updated_at = now_dt
    if order.status != old_status:
        wf.append_audit(
            db,
            "order",
            order.id,
            old_status,
            order.status,
            None,
            {"now": now_dt, "tx_hash": tx_hash, "reason": reason},
        )


def _apply_fill_success(
    db: Session,
    *,
    asset: RealEstate,
    buy: Order,
    sell: Order,
    fill: OrderFill,
    fill_amount: int,
    tx_hash: str,
    cost: int,
    fee: int,
    tax: int,
) -> None:
    now_dt = datetime.utcnow()
    fill.status = "submitted"
    fill.tx_hash = tx_hash
    fill.updated_at = now_dt
    wf.append_audit(
        db,
        "order_fill",
        fill.id,
        "pending",
        "submitted",
        None,
        {"now": now_dt, "tx_hash": tx_hash, "reason": "settle tx submitted"},
    )

    fill.status = "settled"
    fill.cost_raw = str(cost)
    fill.fee_raw = str(fee)
    fill.tax_raw = str(tax)
    fill.updated_at = now_dt
    wf.append_audit(
        db,
        "order_fill",
        fill.id,
        "submitted",
        "settled",
        None,
        {"now": now_dt, "tx_hash": tx_hash, "reason": f"settled {fill_amount}"},
    )

    for order in (buy, sell):
        _apply_order_fill_progress(
            db,
            order,
            new_filled=int(order.filled_raw or "0") + fill_amount,
            tx_hash=tx_hash,
            now_dt=now_dt,
            reason=f"fill #{fill.id}",
        )
    db.commit()

    qty_text = fmt_tokens(fill_amount, asset.symbol)
    price_text = fmt_usdc(int(fill.price_raw))
    _notify_order_owner(
        db,
        buy,
        f"Khớp lệnh mua {asset.symbol}",
        f"Lệnh #{buy.id} đã khớp {qty_text} ở giá {price_text} (tổng {fmt_usdc(cost)}).",
        title_en=f"Buy order filled: {asset.symbol}",
        message_en=f"Order #{buy.id} filled {qty_text} at {price_text} (total {fmt_usdc(cost)}).",
        tx_hash=tx_hash,
    )
    _notify_order_owner(
        db,
        sell,
        f"Khớp lệnh bán {asset.symbol}",
        f"Lệnh #{sell.id} đã bán {qty_text} ở giá {price_text} (phí {fmt_usdc(fee)}, thuế {fmt_usdc(tax)}).",
        title_en=f"Sell order filled: {asset.symbol}",
        message_en=f"Order #{sell.id} sold {qty_text} at {price_text} (fee {fmt_usdc(fee)}, tax {fmt_usdc(tax)}).",
        tx_hash=tx_hash,
    )


def _handle_fill_revert(
    db: Session,
    *,
    asset: RealEstate,
    buy: Order,
    sell: Order,
    fill: OrderFill,
    err_text: str,
    now_ts: int,
) -> tuple[set[int], bool]:
    """Record reverted fill, keep orders on book (unless expired/cancelled), notify investors.

    Returns (blocked_order_ids, stop_asset_loop).
    """
    now_dt = datetime.utcnow()
    code, target = _classify_settle_error(err_text)
    fill.status = "reverted"
    fill.error_code = code
    fill.error_message = err_text
    fill.updated_at = now_dt
    wf.append_audit(
        db,
        "order_fill",
        fill.id,
        "pending",
        "reverted",
        None,
        {"now": now_dt, "reason": f"{code}: {err_text[:200]}"},
    )

    blocked: set[int] = set()
    stop_loop = target == "global"

    if code == "order_expired":
        for o in (buy, sell):
            if o.expiry < now_ts and o.status in ACTIVE_ORDER_STATUSES:
                old = o.status
                o.status = "expired"
                o.error_code = code
                o.updated_at = now_dt
                wf.append_audit(db, "order", o.id, old, "expired", None, {"now": now_dt, "reason": "chain: OrderExpired"})
                blocked.add(o.id)
        if not blocked:
            blocked.update((buy.id, sell.id))
    elif code in ("order_cancelled", "invalid_nonce"):
        s_contract = settlement_contract()
        for o in (buy, sell):
            try:
                is_can = bool(s_contract.functions.cancelled(bytes.fromhex(o.order_hash[2:])).call())
                cur_nonce = int(s_contract.functions.nonces(Web3.to_checksum_address(o.maker)).call())
            except Exception:  # noqa: BLE001
                is_can, cur_nonce = False, o.nonce
            if is_can or o.nonce != cur_nonce:
                old = o.status
                o.status = "cancelled"
                o.error_code = "nonce_invalidated" if o.nonce != cur_nonce else code
                o.updated_at = now_dt
                wf.append_audit(db, "order", o.id, old, "cancelled", None, {"now": now_dt, "reason": f"chain: {code}"})
                blocked.add(o.id)
        if not blocked:
            blocked.update((buy.id, sell.id))
    else:
        targets: list[Order] = []
        if target == "buy":
            targets = [buy]
        elif target == "sell":
            targets = [sell]
        else:
            targets = [buy, sell]

        for o in targets:
            o.error_code = code
            o.updated_at = now_dt
            blocked.add(o.id)
            _notify_order_owner(
                db,
                o,
                f"Khớp lệnh {asset.symbol} chưa hoàn tất",
                f"Lệnh #{o.id} chưa thể thanh toán: {err_text} Lệnh của bạn vẫn được giữ trên sổ.",
                title_en=f"Order settlement unsuccessful: {asset.symbol}",
                message_en=f"Order #{o.id} could not settle: {err_text} Your order remains open on the book.",
            )

    db.commit()
    return blocked, stop_loop


_ASSET_LOCKS: dict[int, threading.Lock] = {}
_ASSET_LOCKS_GUARD = threading.Lock()


def _asset_match_lock(asset_id: int) -> threading.Lock:
    with _ASSET_LOCKS_GUARD:
        lock = _ASSET_LOCKS.get(asset_id)
        if lock is None:
            lock = threading.Lock()
            _ASSET_LOCKS[asset_id] = lock
        return lock


def match_asset_orders(db: Session, asset: RealEstate) -> list[OrderFill]:
    """Run price-time priority matching for one asset and submit fills to OrderSettlement."""
    with _asset_match_lock(asset.id):
        db.expire_all()
        locked_asset = db.query(RealEstate).filter(RealEstate.id == asset.id).with_for_update().first()
        target_asset = locked_asset or asset
        return _match_asset_orders_locked(db, target_asset)


def _match_asset_orders_locked(db: Session, asset: RealEstate) -> list[OrderFill]:
    expire_stale_orders(db, asset.id)
    halted, _ = _is_asset_halted(db, asset)
    if halted:
        return []

    now_ts = chain_now()
    buys = (
        db.query(Order)
        .filter(Order.asset_id == asset.id, Order.side == "buy", Order.status.in_(ACTIVE_ORDER_STATUSES), Order.expiry >= now_ts)
        .all()
    )
    sells = (
        db.query(Order)
        .filter(Order.asset_id == asset.id, Order.side == "sell", Order.status.in_(ACTIVE_ORDER_STATUSES), Order.expiry >= now_ts)
        .all()
    )
    buys.sort(key=lambda o: (-int(o.price_raw), o.created_at, o.id))
    sells.sort(key=lambda o: (int(o.price_raw), o.created_at, o.id))

    blocked_ids: set[int] = set()
    attempted_pairs: set[tuple[int, int]] = set()
    created_fills: list[OrderFill] = []

    while True:
        now_ts = chain_now()
        chosen: tuple[Order, Order, int, int] | None = None
        for buy in buys:
            if buy.id in blocked_ids or buy.status not in ACTIVE_ORDER_STATUSES or _remaining(buy) <= 0 or buy.expiry < now_ts:
                continue
            for sell in sells:
                if sell.id in blocked_ids or sell.status not in ACTIVE_ORDER_STATUSES or _remaining(sell) <= 0 or sell.expiry < now_ts:
                    continue
                if int(buy.price_raw) < int(sell.price_raw):
                    break
                if (buy.id, sell.id) in attempted_pairs:
                    continue
                if _is_self_trade(db, buy, sell):
                    continue
                fill_amt = min(_remaining(buy), _remaining(sell))
                exec_price = int(sell.price_raw)
                if fill_amt <= 0 or (fill_amt * exec_price) // E18 <= 0:
                    continue
                chosen = (buy, sell, fill_amt, exec_price)
                break
            if chosen is not None:
                break

        if chosen is None:
            break

        buy, sell, fill_amt, exec_price = chosen
        attempted_pairs.add((buy.id, sell.id))

        now_dt = datetime.utcnow()
        fill = OrderFill(
            asset_id=asset.id,
            buy_order_id=buy.id,
            sell_order_id=sell.id,
            fill_amount_raw=str(fill_amt),
            price_raw=str(exec_price),
            cost_raw=str((fill_amt * exec_price) // E18),
            status="pending",
            fee_raw="0",
            tax_raw="0",
            created_at=now_dt,
            updated_at=now_dt,
        )
        db.add(fill)
        db.flush()
        wf.append_audit(
            db,
            "order_fill",
            fill.id,
            "none",
            "pending",
            None,
            {"now": now_dt, "reason": f"match buy #{buy.id} x sell #{sell.id}"},
        )
        db.commit()
        db.refresh(fill)
        created_fills.append(fill)

        try:
            tx_hash, cost, fee, tax = _submit_settle_tx(
                db, buy=buy, sell=sell, fill_amount=fill_amt, exec_price=exec_price
            )
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
            if not isinstance(exc, ChainError):
                raw_text = _revert_text(exc)
                text = friendly_revert(raw_text) or raw_text
            newly_blocked, stop_loop = _handle_fill_revert(
                db, asset=asset, buy=buy, sell=sell, fill=fill, err_text=text, now_ts=now_ts
            )
            blocked_ids.update(newly_blocked)
            if stop_loop:
                break
            continue

        _apply_fill_success(
            db, asset=asset, buy=buy, sell=sell, fill=fill, fill_amount=fill_amt,
            tx_hash=tx_hash, cost=cost, fee=fee, tax=tax,
        )

    return created_fills


# ------------------------------------------------------------------ cancel & compliance halt/resume


def cancel_order_by_signature(
    db: Session,
    *,
    order: Order,
    user: User,
    signature: str,
) -> Order:
    if not is_order_owner(db, order, user):
        raise OrderbookError(
            tr("Chỉ người đặt lệnh mới được quyền hủy lệnh này.", "Only the order owner can cancel this order."),
            403,
            "not_owner",
        )
    if order.status not in CANCELLABLE_STATUSES:
        raise OrderbookError(
            tr("Lệnh hiện không ở trạng thái có thể hủy.", "This order cannot be cancelled in its current status."),
            409,
            "not_cancellable",
        )
    if not signature or not isinstance(signature, str):
        raise OrderbookError(
            tr("Thiếu chữ ký xác nhận số để hủy lệnh.", "Missing digital signature to cancel this order."),
            400,
            "missing_signature",
        )

    typed = build_cancel_typed_data(order)
    try:
        recovered = eip712.recover(typed, signature)
    except (eip712.SignatureError, ValueError) as exc:
        raise OrderbookError(
            tr(f"Chữ ký hủy lệnh không hợp lệ: {exc}", f"Invalid cancellation signature: {exc}"),
            400,
            "invalid_signature",
        ) from exc
    if Web3.to_checksum_address(recovered) != Web3.to_checksum_address(order.maker):
        raise OrderbookError(
            tr("Chữ ký hủy lệnh không khớp với ví đã đặt lệnh.", "Cancellation signature does not match the order wallet."),
            400,
            "invalid_signature",
        )

    now_dt = datetime.utcnow()
    old_status = order.status
    order.status = "cancelled"
    order.pre_halt_status = None
    order.updated_at = now_dt
    wf.append_audit(
        db,
        "order",
        order.id,
        old_status,
        "cancelled",
        user,
        {"now": now_dt, "reason": "maker cancel signature"},
    )
    db.commit()
    db.refresh(order)
    return order


def _apply_halt_state(
    db: Session,
    *,
    asset: RealEstate,
    halted: bool,
    reason: str,
    actor_label: str,
    actor_user: User | None,
    tx_hash: str | None,
) -> AssetTradingHalt:
    now_dt = datetime.utcnow()
    now_ts = chain_now()
    row = db.query(AssetTradingHalt).filter(AssetTradingHalt.asset_id == asset.id).one_or_none()
    if row is None:
        row = AssetTradingHalt(
            asset_id=asset.id,
            halted=halted,
            reason=reason,
            actor=actor_label,
            tx_hash=tx_hash,
            created_at=now_dt,
            updated_at=now_dt,
        )
        db.add(row)
    else:
        row.halted = halted
        row.reason = reason
        row.actor = actor_label
        row.tx_hash = tx_hash
        row.updated_at = now_dt
    db.flush()

    wf.append_audit(
        db,
        "trading_halt",
        asset.id,
        "active" if halted else "halted",
        "halted" if halted else "active",
        actor_user,
        {"now": now_dt, "reason": reason, "tx_hash": tx_hash or ""},
    )

    if halted:
        orders = (
            db.query(Order)
            .filter(Order.asset_id == asset.id, Order.status.in_(ACTIVE_ORDER_STATUSES))
            .order_by(Order.id.asc())
            .all()
        )
        for o in orders:
            old = o.status
            o.pre_halt_status = old
            o.status = "halted"
            o.updated_at = now_dt
            wf.append_audit(
                db,
                "order",
                o.id,
                old,
                "halted",
                actor_user,
                {"now": now_dt, "reason": reason, "tx_hash": tx_hash or ""},
            )
    else:
        orders = (
            db.query(Order)
            .filter(Order.asset_id == asset.id, Order.status == "halted")
            .order_by(Order.id.asc())
            .all()
        )
        for o in orders:
            restored = o.pre_halt_status if o.pre_halt_status in ACTIVE_ORDER_STATUSES else (
                "partially_filled" if int(o.filled_raw or "0") > 0 else "open"
            )
            if o.expiry < now_ts:
                restored = "expired"
            o.status = restored
            o.pre_halt_status = None
            o.updated_at = now_dt
            wf.append_audit(
                db,
                "order",
                o.id,
                "halted",
                restored,
                actor_user,
                {"now": now_dt, "reason": reason or "resume trading", "tx_hash": tx_hash or ""},
            )
    db.commit()
    db.refresh(row)
    return row


def set_asset_halt(
    db: Session,
    *,
    asset: RealEstate,
    halted: bool,
    reason: str,
    user: User,
) -> AssetTradingHalt:
    if not asset.token_address:
        raise OrderbookError(tr("Tài sản chưa được số hóa.", "This property has not been tokenized yet."), 404, "asset_not_tokenized")
    clean_reason = (reason or "").strip()
    if halted and not clean_reason:
        raise OrderbookError(
            tr("Vui lòng nhập lý do tạm dừng giao dịch.", "Please provide a reason for pausing trading."),
            400,
            "reason_required",
        )
    if not halted and not clean_reason:
        clean_reason = tr("Mở lại giao dịch", "Trading resumed")

    token_cs = Web3.to_checksum_address(asset.token_address)
    s_contract = settlement_contract()
    current_chain_paused = bool(s_contract.functions.tradingPaused(token_cs).call())
    tx_hash: str | None = None
    if current_chain_paused != halted:
        tx_hash = send_role_tx(
            "compliance",
            user.id,
            "setTradingPaused",
            "OrderSettlement",
            s_contract.functions.setTradingPaused(token_cs, halted),
            db,
            note=clean_reason,
        )

    return _apply_halt_state(
        db,
        asset=asset,
        halted=halted,
        reason=clean_reason,
        actor_label=user.username or user.address,
        actor_user=user,
        tx_hash=tx_hash,
    )


# ------------------------------------------------------------------ chain event sync


def _cursor(db: Session, address: str) -> ChainSyncCursor:
    row = db.query(ChainSyncCursor).filter(ChainSyncCursor.cursor_key == CURSOR_KEY).one_or_none()
    if row is None or (row.contract_address or "").lower() != address.lower():
        if row is None:
            row, created = get_or_create_cursor(db, CURSOR_KEY, address, -1)
            if not created and (row.contract_address or "").lower() == address.lower():
                return row
        row.contract_address = address
        row.last_block = -1
    return row


def sync_events(db: Session) -> dict:
    """Sync OrderSettled, OrderCancelled, NonceIncremented, TradingPausedUpdated from ChainSyncCursor."""
    s_contract = settlement_contract()
    w3 = get_web3()
    cur = _cursor(db, s_contract.address)
    head = int(w3.eth.block_number)
    lo = int(cur.last_block) + 1

    raw_events: list[tuple[int, int, int, str, dict]] = []
    while lo <= head:
        hi = min(head, lo + LOG_CHUNK - 1)
        for ev_name in ORDERBOOK_EVENTS:
            ev_obj = getattr(s_contract.events, ev_name)()
            for ev in ev_obj.get_logs(from_block=lo, to_block=hi):
                raw_events.append(
                    (
                        int(ev["blockNumber"]),
                        int(ev.get("transactionIndex", 0)),
                        int(ev.get("logIndex", 0)),
                        ev_name,
                        ev,
                    )
                )
        lo = hi + 1

    raw_events.sort(key=lambda item: (item[0], item[1], item[2]))
    now_dt = datetime.utcnow()
    counts = {"settled": 0, "cancelled": 0, "nonce_invalidated": 0, "halts_updated": 0, "expired": 0}
    settled_orders_to_verify: dict[int, Order] = {}

    for _blk, _txi, _li, ev_name, ev in raw_events:
        tx_hash = _hx(ev["transactionHash"])
        args = ev["args"]

        if ev_name == "OrderSettled":
            buy_hash = _hx(args["buyHash"]).lower()
            sell_hash = _hx(args["sellHash"]).lower()
            fill_amt = int(args["fillAmount"])
            price = int(args["price"])
            cost = int(args["cost"])
            fee = int(args["fee"])
            tax = int(args["tax"])

            buy = db.query(Order).filter(func.lower(Order.order_hash) == buy_hash).one_or_none()
            sell = db.query(Order).filter(func.lower(Order.order_hash) == sell_hash).one_or_none()

            existing_fill = None
            if buy is not None and sell is not None:
                existing_fill = (
                    db.query(OrderFill)
                    .filter(
                        func.lower(OrderFill.tx_hash) == tx_hash.lower(),
                        OrderFill.buy_order_id == buy.id,
                        OrderFill.sell_order_id == sell.id,
                    )
                    .first()
                )
            elif buy is not None or sell is not None:
                existing_fill = (
                    db.query(OrderFill)
                    .filter(func.lower(OrderFill.tx_hash) == tx_hash.lower())
                    .first()
                )

            if existing_fill is None and buy is not None and sell is not None:
                existing_fill = (
                    db.query(OrderFill)
                    .filter(
                        OrderFill.tx_hash.is_(None),
                        OrderFill.buy_order_id == buy.id,
                        OrderFill.sell_order_id == sell.id,
                        OrderFill.fill_amount_raw == str(fill_amt),
                        OrderFill.status.in_(("pending", "submitted")),
                    )
                    .order_by(OrderFill.id.asc())
                    .first()
                )

            if existing_fill is not None and existing_fill.status == "settled":
                continue

            if existing_fill is not None:
                old_f = existing_fill.status
                existing_fill.status = "settled"
                existing_fill.tx_hash = tx_hash
                existing_fill.cost_raw = str(cost)
                existing_fill.fee_raw = str(fee)
                existing_fill.tax_raw = str(tax)
                existing_fill.updated_at = now_dt
                wf.append_audit(
                    db,
                    "order_fill",
                    existing_fill.id,
                    old_f,
                    "settled",
                    None,
                    {"now": now_dt, "tx_hash": tx_hash, "reason": "chain: OrderSettled"},
                )
            elif buy is not None and sell is not None:
                fill_row = OrderFill(
                    asset_id=buy.asset_id,
                    buy_order_id=buy.id,
                    sell_order_id=sell.id,
                    fill_amount_raw=str(fill_amt),
                    price_raw=str(price),
                    cost_raw=str(cost),
                    status="settled",
                    tx_hash=tx_hash,
                    fee_raw=str(fee),
                    tax_raw=str(tax),
                    created_at=now_dt,
                    updated_at=now_dt,
                )
                db.add(fill_row)
                db.flush()
                wf.append_audit(
                    db,
                    "order_fill",
                    fill_row.id,
                    "none",
                    "settled",
                    None,
                    {"now": now_dt, "tx_hash": tx_hash, "reason": "chain: OrderSettled"},
                )

            for o in (buy, sell):
                if o is None:
                    continue
                _apply_order_fill_progress(
                    db,
                    o,
                    new_filled=int(o.filled_raw or "0") + fill_amt,
                    tx_hash=tx_hash,
                    now_dt=now_dt,
                    reason="chain: OrderSettled",
                )
                settled_orders_to_verify[o.id] = o
            counts["settled"] += 1

        elif ev_name == "OrderCancelled":
            oh = _hx(args["orderHash"]).lower()
            o = db.query(Order).filter(func.lower(Order.order_hash) == oh).one_or_none()
            if o is not None and o.status in CANCELLABLE_STATUSES:
                old = o.status
                o.status = "cancelled"
                o.pre_halt_status = None
                o.updated_at = now_dt
                wf.append_audit(
                    db,
                    "order",
                    o.id,
                    old,
                    "cancelled",
                    None,
                    {"now": now_dt, "tx_hash": tx_hash, "reason": "chain: OrderCancelled"},
                )
                counts["cancelled"] += 1

        elif ev_name == "NonceIncremented":
            maker_l = Web3.to_checksum_address(args["maker"]).lower()
            new_nonce = int(args["newNonce"])
            stale_orders = (
                db.query(Order)
                .filter(
                    func.lower(Order.maker) == maker_l,
                    Order.nonce < new_nonce,
                    Order.status.in_(CANCELLABLE_STATUSES),
                )
                .order_by(Order.id.asc())
                .all()
            )
            for o in stale_orders:
                old = o.status
                o.status = "cancelled"
                o.pre_halt_status = None
                o.error_code = "nonce_invalidated"
                o.updated_at = now_dt
                wf.append_audit(
                    db,
                    "order",
                    o.id,
                    old,
                    "cancelled",
                    None,
                    {"now": now_dt, "tx_hash": tx_hash, "reason": f"chain: NonceIncremented ({new_nonce})"},
                )
                counts["nonce_invalidated"] += 1

        elif ev_name == "TradingPausedUpdated":
            token_l = Web3.to_checksum_address(args["assetToken"]).lower()
            paused = bool(args["paused"])
            comp_addr = Web3.to_checksum_address(args["compliance"])
            asset = db.query(RealEstate).filter(func.lower(RealEstate.token_address) == token_l).first()
            if asset is not None:
                existing_halt = db.query(AssetTradingHalt).filter(AssetTradingHalt.asset_id == asset.id).one_or_none()
                if existing_halt is not None and bool(existing_halt.halted) == paused:
                    if not existing_halt.tx_hash:
                        existing_halt.tx_hash = tx_hash
                    continue
                if existing_halt is None and not paused:
                    continue
                _apply_halt_state(
                    db,
                    asset=asset,
                    halted=paused,
                    reason=f"chain: TradingPausedUpdated ({'halted' if paused else 'resumed'})",
                    actor_label=comp_addr,
                    actor_user=None,
                    tx_hash=tx_hash,
                )
                counts["halts_updated"] += 1

    for o in settled_orders_to_verify.values():
        try:
            chain_filled = int(s_contract.functions.filled(bytes.fromhex(o.order_hash[2:])).call())
        except Exception:  # noqa: BLE001
            chain_filled = 0
        if min(int(o.amount_raw), chain_filled) > int(o.filled_raw or "0"):
            _apply_order_fill_progress(
                db,
                o,
                new_filled=chain_filled,
                tx_hash="",
                now_dt=now_dt,
                reason="chain: OrderSettlement.filled sync",
            )

    cur.last_block = head
    cur.updated_at = now_dt
    db.commit()
    counts["expired"] = expire_stale_orders(db)
    counts["last_block"] = head
    return counts


# ------------------------------------------------------------------ read projections


def serialize_order(order: Order, asset: RealEstate | None = None) -> dict:
    rem = _remaining(order)
    return {
        "id": order.id,
        "asset_id": order.asset_id,
        "asset_symbol": asset.symbol if asset else None,
        "asset_title": asset.title if asset else None,
        "asset_token": order.asset_token,
        "maker": order.maker,
        "maker_identity": order.maker_identity,
        "side": order.side,
        "amount_raw": order.amount_raw,
        "filled_raw": order.filled_raw,
        "remaining_raw": str(rem),
        "price_raw": order.price_raw,
        "expiry": order.expiry,
        "nonce": order.nonce,
        "salt": order.salt,
        "order_hash": order.order_hash,
        "status": order.status,
        "error_code": order.error_code,
        "created_at": order.created_at.isoformat() + "Z" if order.created_at else None,
        "updated_at": order.updated_at.isoformat() + "Z" if order.updated_at else None,
    }


def serialize_fill(fill: OrderFill) -> dict:
    return {
        "id": fill.id,
        "asset_id": fill.asset_id,
        "buy_order_id": fill.buy_order_id,
        "sell_order_id": fill.sell_order_id,
        "fill_amount_raw": fill.fill_amount_raw,
        "price_raw": fill.price_raw,
        "cost_raw": fill.cost_raw,
        "status": fill.status,
        "tx_hash": fill.tx_hash,
        "fee_raw": fill.fee_raw,
        "tax_raw": fill.tax_raw,
        "error_code": fill.error_code,
        "error_message": fill.error_message,
        "created_at": fill.created_at.isoformat() + "Z" if fill.created_at else None,
    }


def get_orderbook_snapshot(
    db: Session,
    asset: RealEstate,
    *,
    mutate: bool = True,
    depth: int = 50,
) -> dict:
    if mutate:
        expire_stale_orders(db, asset.id)

    now_ts = chain_now()
    rows = (
        db.query(Order)
        .filter(
            Order.asset_id == asset.id,
            Order.status.in_(ACTIVE_ORDER_STATUSES),
            Order.expiry >= now_ts,
        )
        .all()
    )

    bid_levels: dict[int, list[int]] = {}
    ask_levels: dict[int, list[int]] = {}
    for o in rows:
        rem = _remaining(o)
        if rem <= 0:
            continue
        p = int(o.price_raw)
        bucket = bid_levels if o.side == "buy" else ask_levels
        entry = bucket.setdefault(p, [0, 0])
        entry[0] += rem
        entry[1] += 1

    bids = [
        {"price_raw": str(p), "total_remaining_raw": str(tot), "order_count": cnt}
        for p, (tot, cnt) in sorted(bid_levels.items(), key=lambda kv: -kv[0])[:depth]
    ]
    asks = [
        {"price_raw": str(p), "total_remaining_raw": str(tot), "order_count": cnt}
        for p, (tot, cnt) in sorted(ask_levels.items(), key=lambda kv: kv[0])[:depth]
    ]

    last_fill = (
        db.query(OrderFill)
        .filter(OrderFill.asset_id == asset.id, OrderFill.status == "settled")
        .order_by(OrderFill.id.desc())
        .first()
    )
    last_trade = (
        {
            "fill_id": last_fill.id,
            "price_raw": last_fill.price_raw,
            "fill_amount_raw": last_fill.fill_amount_raw,
            "cost_raw": last_fill.cost_raw,
            "tx_hash": last_fill.tx_hash,
            "settled_at": last_fill.created_at.isoformat() + "Z" if last_fill.created_at else None,
        }
        if last_fill is not None
        else None
    )

    band = None
    fee_bps = 50
    tax_bps = 10
    if asset.token_address:
        try:
            band = price_band_for_asset(asset.token_address)
        except Exception:  # noqa: BLE001
            band = None
        try:
            s_contract = settlement_contract()
            fee_bps = int(s_contract.functions.feeBps().call())
            tax_bps = int(s_contract.functions.taxBps().call())
        except Exception:  # noqa: BLE001
            pass

    halted, halt_reason = _is_asset_halted(db, asset)

    return {
        "asset_id": asset.id,
        "symbol": asset.symbol,
        "title": asset.title,
        "token_address": asset.token_address,
        "bids": bids,
        "asks": asks,
        "last_trade": last_trade,
        "price_band": band,
        "halted": halted,
        "halt_reason": halt_reason,
        "fee_bps": fee_bps,
        "tax_bps": tax_bps,
    }
