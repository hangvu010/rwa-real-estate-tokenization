"""P3-02: RedemptionVault buyback / liquidation — DB mirror, wallet txs, chain sync, F8 guards."""

from __future__ import annotations
from app.services.sync_cursor import get_or_create_cursor

import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import (
    AssetDossier,
    AssetTradingHalt,
    ChainSyncCursor,
    CorporateAction,
    CorporateActionPosition,
    GovernanceAsset,
    GovernanceProposal,
    RealEstate,
    StateTransition,
    User,
)
from app.services import workflow as wf
from app.services.chain import (
    asset_token,
    contract,
    ensure_allowance,
    get_web3,
    load_deployments,
    send_address_tx,
    send_role_tx,
)

log = logging.getLogger("rwa.corporate_actions")

CURSOR_KEY = "redemption_vault"
PROPERTY_CURSOR_PREFIX = "property_record:"
LOG_CHUNK = 2_000
ASSET_UNIT = 10**18
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
BUYBACK_EVENTS = (
    "BuybackCreated",
    "BuybackFunded",
    "Tendered",
    "BuybackFinalized",
    "BuybackClaimed",
)
LIQUIDATION_EVENTS = (
    "LiquidationOpened",
    "LiquidationFunded",
    "Redeemed",
    "LiquidationSwept",
)
PASSED_PROPOSAL_STATES = frozenset({"Succeeded", "Queued", "Executed"})
SECOND_VOTE_TEMPLATES = frozenset({"sell_asset", "accept_buyback"})


class CorporateActionError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code or "corporate_action_error"


def raise_http(exc: CorporateActionError) -> None:
    detail: dict[str, Any] = {"code": exc.code, "message": exc.message}
    raise HTTPException(status_code=exc.status_code, detail=detail)


def vault_address() -> str | None:
    return load_deployments().get("RedemptionVault")


def vault_available() -> bool:
    return bool(vault_address())


def vault_contract():
    addr = vault_address()
    if not addr:
        raise CorporateActionError(
            tr("Chức năng mua lại và thanh lý hiện chưa sẵn sàng trên hệ thống.", "Buyback and liquidation services are not available on this environment yet."),
            503,
            "vault_missing",
        )
    return contract("RedemptionVault", address=addr)


def _now() -> datetime:
    return datetime.utcnow()


def _require_asset(db: Session, asset_id: int) -> RealEstate:
    asset = db.get(RealEstate, asset_id)
    if asset is None:
        raise CorporateActionError(tr("Không tìm thấy tài sản.", "Property not found."), 404, "asset_not_found")
    if not asset.token_address:
        raise CorporateActionError(tr("Tài sản chưa được số hóa.", "This property has not been tokenized yet."), 400, "asset_not_tokenized")
    return asset


def _assert_asset_issuer(user: User, asset: RealEstate) -> None:
    """Admin may act on any asset; issuer only on assets they own (IDOR guard)."""
    if user.role_label == "admin":
        return
    if user.role_label != "issuer" or asset.issuer_id != user.id:
        raise CorporateActionError(
            tr("Bạn không phải đơn vị phát hành của tài sản này.", "You are not the issuer of this property."),
            403,
            "not_issuer",
        )


def _checksum_addr(value: str, field: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise CorporateActionError(tr(f"Vui lòng nhập {field}.", f"{field} is required."), 400, "invalid_address")
    try:
        return Web3.to_checksum_address(raw)
    except (ValueError, TypeError) as exc:
        raise CorporateActionError(
            tr(f"Địa chỉ ví {field} không hợp lệ.", f"Invalid wallet address for {field}."),
            400,
            "invalid_address",
        ) from exc


def _required_buyback_funding(price_raw: int, max_amount_raw: int) -> int:
    """Ceil(max * price / 1e18) — same as RedemptionVault.quote."""
    if price_raw <= 0 or max_amount_raw <= 0:
        return 0
    return (max_amount_raw * price_raw + ASSET_UNIT - 1) // ASSET_UNIT


def _buyback_fully_funded(row: CorporateAction) -> bool:
    return int(row.funded_raw or "0") >= _required_buyback_funding(
        int(row.price_per_token_raw or "0"),
        int(row.max_amount_raw or "0"),
    )


def _parse_raw(value: str, field: str, *, allow_zero: bool = False) -> str:
    raw = (value or "").strip()
    if not raw or not raw.isascii() or not raw.isdigit():
        raise CorporateActionError(
            tr(f"Giá trị {field} phải là số nguyên không âm.", f"{field} must be a non-negative integer.")
        )
    n = int(raw)
    if not allow_zero and n == 0:
        raise CorporateActionError(tr(f"Giá trị {field} phải lớn hơn 0.", f"{field} must be greater than 0."))
    return str(n)


def chain_timestamp() -> int:
    """Latest block timestamp (chain time), the clock RedemptionVault checks deadlines against."""
    return int(get_web3().eth.get_block("latest")["timestamp"])


def _parse_ts(value: int | str | datetime | None, field: str) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if value is None or value == "":
        raise CorporateActionError(tr(f"Vui lòng nhập thời điểm {field}.", f"{field} is required."))
    try:
        if isinstance(value, str) and not value.isdigit():
            return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
        return datetime.utcfromtimestamp(int(value))
    except (ValueError, OSError, OverflowError) as exc:
        raise CorporateActionError(tr(f"Thời điểm {field} không hợp lệ.", f"Invalid {field} timestamp.")) from exc


def _to_unix(dt: datetime | None) -> int:
    if dt is None:
        return 0
    return int(dt.replace(tzinfo=timezone.utc).timestamp()) if dt.tzinfo is None else int(dt.timestamp())


def discount_exceeds_band(sale_price_raw: int, valuation_raw: int, band: float | None = None) -> bool:
    """True when sale is more than `band` below valuation (F8 second-vote gate).

    Uses integer basis points to avoid float rounding on large raw amounts.
    sale_price_raw <= 0 with a positive valuation is treated as exceeding (must not skip the gate).
    """
    if valuation_raw <= 0:
        return False
    if sale_price_raw <= 0:
        return True
    b = get_settings().valuation_sale_band if band is None else band
    band_bps = max(0, min(10_000, int(round(float(b) * 10_000))))
    floor = valuation_raw * (10_000 - band_bps) // 10_000
    return sale_price_raw < floor


def _dossier_for_asset(db: Session, asset_id: int) -> AssetDossier | None:
    return (
        db.query(AssetDossier)
        .filter(AssetDossier.real_estate_id == asset_id)
        .order_by(AssetDossier.id.desc())
        .first()
    )


def _valuation_raw(db: Session, asset: RealEstate) -> int:
    d = _dossier_for_asset(db, asset.id)
    if d and (d.valuation_raw or "").isdigit():
        return int(d.valuation_raw)
    if (asset.valuation or "").isdigit():
        return int(asset.valuation)
    return 0


def assert_second_vote_if_needed(
    db: Session,
    *,
    asset_id: int,
    sale_price_raw: str,
    proposal_row_id: int | None,
) -> dict:
    """If sale price is below valuation beyond the band, require a passed *second* governance vote."""
    asset = _require_asset(db, asset_id)
    sale = int(_parse_raw(sale_price_raw, "sale_price_raw"))  # must be > 0
    valuation = _valuation_raw(db, asset)
    band = float(get_settings().valuation_sale_band)
    needs = discount_exceeds_band(sale, valuation, band)
    out = {
        "needs_second_vote": needs,
        "sale_price_raw": str(sale),
        "valuation_raw": str(valuation),
        "band": band,
        "message": "",
    }
    if not needs:
        return out
    out["message"] = tr(
        f"Giá bán thấp hơn định giá quá ngưỡng ±{band * 100:.0f}% — cần liên kết đề xuất biểu quyết lần hai đã được thông qua.",
        f"Sale price is more than {band * 100:.0f}% below appraised value — a second approved governance vote is required.",
    )
    if proposal_row_id is None:
        raise CorporateActionError(out["message"], 409, "second_vote_required")
    row = db.get(GovernanceProposal, proposal_row_id)
    if row is None or row.real_estate_id != asset_id:
        raise CorporateActionError(
            tr("Đề xuất biểu quyết không thuộc tài sản này.", "This governance proposal does not belong to this property."),
            400,
            "invalid_proposal",
        )
    if (row.template or "") not in SECOND_VOTE_TEMPLATES:
        raise CorporateActionError(
            tr(
                "Đề xuất liên kết phải là đề xuất bán tài sản hoặc chấp nhận mua lại.",
                "The linked proposal must be a property sale or buyback approval motion.",
            ),
            409,
            "second_vote_required",
        )
    if (row.state or "") not in PASSED_PROPOSAL_STATES:
        raise CorporateActionError(
            tr(
                f"Đề xuất #{proposal_row_id} chưa được thông qua.",
                f"Proposal #{proposal_row_id} has not been approved yet.",
            ),
            409,
            "proposal_not_passed",
        )
    # True second vote: at least one earlier passed sell/buyback motion (smaller id = earlier).
    prior = (
        db.query(GovernanceProposal)
        .filter(
            GovernanceProposal.real_estate_id == asset_id,
            GovernanceProposal.id < row.id,
            GovernanceProposal.state.in_(tuple(PASSED_PROPOSAL_STATES)),
            GovernanceProposal.template.in_(tuple(SECOND_VOTE_TEMPLATES)),
        )
        .count()
    )
    if prior < 1:
        raise CorporateActionError(
            tr(
                "Cần biểu quyết lần hai: phải có ít nhất một đề xuất bán tài sản hoặc mua lại đã thông qua trước đó.",
                "A second vote is required: at least one prior property sale or buyback proposal must have passed.",
            ),
            409,
            "second_vote_required",
        )
    out["proposal_row_id"] = row.id
    return out


def serialize_action(
    row: CorporateAction,
    positions: list[CorporateActionPosition] | None = None,
    *,
    asset: RealEstate | None = None,
) -> dict:
    title = ""
    if asset is not None:
        title = asset.title or asset.symbol or ""
    return {
        "id": row.id,
        "asset_id": row.asset_id,
        "asset_title": title,
        "kind": row.kind,
        "onchain_id": row.onchain_id,
        "proposal_row_id": row.proposal_row_id,
        "price_per_token_raw": row.price_per_token_raw,
        "max_amount_raw": row.max_amount_raw,
        "funded_raw": row.funded_raw,
        "total_tendered_raw": row.total_tendered_raw,
        "accepted_ratio_x18": row.accepted_ratio_x18,
        "start": row.start.isoformat() + "Z" if row.start else None,
        "end": row.end.isoformat() + "Z" if row.end else None,
        "status": row.status,
        "contract_hash": row.contract_hash,
        "contract_uri": row.contract_uri,
        "sale_price_raw": row.sale_price_raw,
        "spv_address": row.spv_address,
        "property_record": row.property_record,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
        "positions": [
            {
                "holder": p.holder,
                "tendered_raw": p.tendered_raw,
                "accepted_raw": p.accepted_raw,
                "paid_raw": p.paid_raw,
                "claimed": bool(p.claimed),
            }
            for p in (positions or [])
        ],
    }


def _event_marker(ev_name: str, tx_hash: str, log_index: int) -> str:
    """Single dedup key shared by wallet finalizers and cursor sync."""
    return f"sync:{ev_name}:{tx_hash.lower()}:{int(log_index)}"


def _event_already_applied(db: Session, action_id: int, marker: str) -> bool:
    return (
        db.query(StateTransition)
        .filter(
            StateTransition.entity_type == "corporate_action",
            StateTransition.entity_id == action_id,
            StateTransition.reason == marker,
        )
        .first()
        is not None
    )


def _mark_event_applied(
    db: Session,
    action_id: int,
    marker: str,
    tx_hash: str,
    actor: User | None = None,
) -> None:
    wf.append_audit(
        db,
        "corporate_action",
        action_id,
        "sync",
        "sync",
        actor,
        {"now": _now(), "reason": marker, "tx_hash": tx_hash},
    )


def _apply_redeemed_once(
    db: Session,
    row: CorporateAction,
    *,
    holder: str,
    amount: int,
    paid: int,
    tx_hash: str,
    log_index: int,
    actor: User | None = None,
) -> bool:
    """Apply a Redeemed event once. Returns False if already applied (same marker as sync)."""
    marker = _event_marker("Redeemed", tx_hash, log_index)
    if _event_already_applied(db, row.id, marker):
        return False
    pos = _position(db, row.id, holder)
    pos.accepted_raw = str(int(pos.accepted_raw or "0") + int(amount))
    pos.paid_raw = str(int(pos.paid_raw or "0") + int(paid))
    pos.tendered_raw = str(int(pos.tendered_raw or "0") + int(amount))
    pos.claimed = True
    _mark_event_applied(db, row.id, marker, tx_hash, actor)
    return True


def _my_position_payload(db: Session, action_id: int, holder: str | None) -> dict | None:
    if not holder:
        return None
    row = (
        db.query(CorporateActionPosition)
        .filter(
            CorporateActionPosition.corporate_action_id == action_id,
            func.lower(CorporateActionPosition.holder) == holder.lower(),
        )
        .one_or_none()
    )
    if row is None:
        return None
    return {
        "tendered_raw": row.tendered_raw,
        "accepted_raw": row.accepted_raw,
        "paid_raw": row.paid_raw,
        "claimed": bool(row.claimed),
    }


def list_for_asset(db: Session, asset_id: int, user: User | None = None) -> list[dict]:
    asset = _require_asset(db, asset_id)
    rows = (
        db.query(CorporateAction)
        .filter(CorporateAction.asset_id == asset_id)
        .order_by(CorporateAction.id.desc())
        .all()
    )
    holder = (user.address if user else None) or None
    out = []
    for r in rows:
        item = serialize_action(r, asset=asset)
        item["my_position"] = _my_position_payload(db, r.id, holder)
        out.append(item)
    return out


def get_action(db: Session, action_id: int, user: User | None = None) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404, "not_found")
    positions = (
        db.query(CorporateActionPosition)
        .filter(CorporateActionPosition.corporate_action_id == action_id)
        .all()
    )
    asset = db.get(RealEstate, row.asset_id)
    item = serialize_action(row, positions, asset=asset)
    item["my_position"] = _my_position_payload(db, row.id, user.address if user else None)
    return item


def list_mine(db: Session, user: User) -> list[dict]:
    """Open/active actions across assets, plus any with this holder's position (for claim history)."""
    holder = (user.address or "").lower()
    open_statuses = ("pending", "funding", "open", "finalized")
    rows = (
        db.query(CorporateAction)
        .filter(CorporateAction.status.in_(open_statuses))
        .order_by(CorporateAction.id.desc())
        .all()
    )
    asset_ids = {r.asset_id for r in rows}
    assets_by_id: dict[int, RealEstate] = {}
    if asset_ids:
        assets_by_id = {
            a.id: a for a in db.query(RealEstate).filter(RealEstate.id.in_(asset_ids)).all()
        }
    seen: set[int] = set()
    out: list[dict] = []
    for action in rows:
        seen.add(action.id)
        item = serialize_action(action, asset=assets_by_id.get(action.asset_id))
        item["my_position"] = _my_position_payload(db, action.id, holder or None)
        out.append(item)
    if holder:
        pos_rows = (
            db.query(CorporateActionPosition)
            .filter(func.lower(CorporateActionPosition.holder) == holder)
            .order_by(CorporateActionPosition.id.desc())
            .all()
        )
        for p in pos_rows:
            if p.corporate_action_id in seen:
                continue
            action = db.get(CorporateAction, p.corporate_action_id)
            if action is None:
                continue
            seen.add(action.id)
            if action.asset_id not in assets_by_id:
                a = db.get(RealEstate, action.asset_id)
                if a is not None:
                    assets_by_id[action.asset_id] = a
            item = serialize_action(action, [p], asset=assets_by_id.get(action.asset_id))
            item["my_position"] = {
                "tendered_raw": p.tendered_raw,
                "accepted_raw": p.accepted_raw,
                "paid_raw": p.paid_raw,
                "claimed": bool(p.claimed),
            }
            out.append(item)
    return out


def _position(db: Session, action_id: int, holder: str) -> CorporateActionPosition:
    h = Web3.to_checksum_address(holder)
    row = (
        db.query(CorporateActionPosition)
        .filter(
            CorporateActionPosition.corporate_action_id == action_id,
            func.lower(CorporateActionPosition.holder) == h.lower(),
        )
        .one_or_none()
    )
    if row is None:
        row = CorporateActionPosition(
            corporate_action_id=action_id,
            holder=h,
            tendered_raw="0",
            accepted_raw="0",
            paid_raw="0",
            claimed=False,
        )
        db.add(row)
        db.flush()
    return row


def _ensure_vault_burner(db: Session, actor: User, asset: RealEstate, vault) -> None:
    """Grant AssetToken.BURNER_ROLE to RedemptionVault once per asset so claim/redeem can burn."""
    tok = asset_token(asset.token_address)
    burner_role = tok.functions.BURNER_ROLE().call()
    if not bool(tok.functions.hasRole(burner_role, vault.address).call()):
        send_role_tx(
            "admin",
            actor.id,
            "grantBurnerRole",
            "AssetToken",
            tok.functions.grantRole(burner_role, vault.address),
            db,
        )


def _ensure_vault_property_record(
    db: Session, actor: User, token_addr: str, record_addr: str, vault
) -> None:
    """Bind canonical PropertyRecord on RedemptionVault once per asset before openLiquidation."""
    zero = "0x" + "00" * 20
    current = str(vault.functions.propertyRecordOf(token_addr).call() or zero)
    if current.lower() == zero:
        send_role_tx(
            "admin",
            actor.id,
            "registerPropertyRecord",
            "RedemptionVault",
            vault.functions.registerPropertyRecord(token_addr, record_addr),
            db,
        )
    elif current.lower() != record_addr.lower():
        raise CorporateActionError(
            tr(
                "Cấu hình hồ sơ tài sản thanh lý không khớp với cấu hình quản trị hiện tại.",
                "The liquidation record configuration conflicts with this property's governance setup.",
            ),
            409,
            "property_record_conflict",
        )


def create_buyback(
    db: Session,
    user: User,
    asset_id: int,
    *,
    price_per_token_raw: str,
    max_amount_raw: str,
    start: int | str | datetime,
    end: int | str | datetime,
    proposal_row_id: int | None = None,
) -> dict:
    asset = _require_asset(db, asset_id)
    _assert_asset_issuer(user, asset)

    price = _parse_raw(price_per_token_raw, "price_per_token_raw")
    max_amt = _parse_raw(max_amount_raw, "max_amount_raw")
    if int(max_amt) % ASSET_UNIT != 0:
        raise CorporateActionError(
            tr("Số lượng mua lại tối đa phải là số token nguyên.", "Maximum buyback amount must be a whole number of tokens."),
            400,
            "invalid_amount",
        )
    start_dt = _parse_ts(start, "start")
    end_dt = _parse_ts(end, "end")
    if end_dt <= start_dt:
        raise CorporateActionError(tr("Thời điểm kết thúc phải sau thời điểm bắt đầu.", "End time must be after start time."))

    # Resolve vault before writing a pending row (avoid orphans on 503 / missing deploy).
    vault = vault_contract()
    _ensure_vault_burner(db, user, asset, vault)
    token = Web3.to_checksum_address(asset.token_address)
    fn = vault.functions.createBuyback(
        token,
        int(price),
        int(max_amt),
        _to_unix(start_dt),
        _to_unix(end_dt),
    )

    row = CorporateAction(
        asset_id=asset.id,
        kind="buyback",
        onchain_id=None,
        proposal_row_id=proposal_row_id,
        price_per_token_raw=price,
        max_amount_raw=max_amt,
        funded_raw="0",
        total_tendered_raw="0",
        accepted_ratio_x18="0",
        start=start_dt,
        end=end_dt,
        status="pending",
        created_by=user.id,
        created_at=_now(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    ctx = {"corporate_action_id": row.id, "asset_id": asset.id, "kind": "buyback"}
    try:
        from app.services.wallet import WalletActionRequired

        tx_hash = send_address_tx(
            address=user.address,
            role_label=user.role_label,
            user_id=user.id,
            action="createBuyback",
            contract_name="RedemptionVault",
            fn=fn,
            db=db,
            wallet_action=("corporate_actions.create_buyback", ctx),
        )
    except WalletActionRequired:
        raise
    except Exception:
        row.status = "failed"
        db.commit()
        raise
    return _finalize_create_buyback(db, user, tx_hash, ctx)


def _finalize_create_buyback(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404)
    vault = vault_contract()
    receipt = get_web3().eth.get_transaction_receipt(tx_hash)
    created = list(vault.events.BuybackCreated().process_receipt(receipt))
    if created:
        row.onchain_id = int(created[0]["args"]["id"])
    row.status = "funding"
    db.commit()
    db.refresh(row)
    wf.append_audit(
        db,
        "corporate_action",
        row.id,
        "pending",
        "funding",
        user,
        {"now": _now(), "reason": "createBuyback", "tx_hash": tx_hash},
    )
    db.commit()
    out = serialize_action(row)
    out["tx_hash"] = tx_hash
    return out


def fund_action(db: Session, user: User, action_id: int, amount_raw: str) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404, "not_found")
    asset = _require_asset(db, row.asset_id)
    _assert_asset_issuer(user, asset)
    amount = _parse_raw(amount_raw, "amount_raw")
    vault = vault_contract()
    usdc = contract("MockUSDC")
    ensure_allowance(
        token=usdc,
        owner=user.address,
        spender=vault.address,
        amount=int(amount),
        role_label=user.role_label,
        user_id=user.id,
        action="approveVault",
        contract_name="MockUSDC",
        db=db,
    )
    if row.kind == "buyback":
        if row.onchain_id is None:
            raise CorporateActionError(
                tr("Đợt mua lại chưa hoàn tất khởi tạo trên hệ thống. Vui lòng đồng bộ hoặc tạo lại.", "Buyback has not been initialized on-chain yet. Please sync or try again."),
                409,
                "no_onchain_id",
            )
        fn = vault.functions.fundBuyback(int(row.onchain_id), int(amount))
        action_name = "fundBuyback"
    else:
        token = Web3.to_checksum_address(asset.token_address)
        fn = vault.functions.fundLiquidation(token, int(amount))
        action_name = "fundLiquidation"
    ctx = {"corporate_action_id": row.id, "amount_raw": amount, "kind": row.kind}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action=action_name,
        contract_name="RedemptionVault",
        fn=fn,
        db=db,
        wallet_action=("corporate_actions.fund", ctx),
    )
    return _finalize_fund(db, user, tx_hash, ctx)


def _finalize_fund(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404)
    amount = str(ctx["amount_raw"])
    row.funded_raw = str(int(row.funded_raw or "0") + int(amount))
    if row.kind == "buyback":
        if _buyback_fully_funded(row):
            row.status = "open"
        elif row.status in ("pending", "funding"):
            row.status = "funding"
    db.commit()
    db.refresh(row)
    out = serialize_action(row)
    out["tx_hash"] = tx_hash
    return out


def finalize_buyback(db: Session, user: User, action_id: int) -> dict:
    """After the tender window ends: lock the pro-rata accept ratio on-chain."""
    row = db.get(CorporateAction, action_id)
    if row is None or row.kind != "buyback":
        raise CorporateActionError(tr("Không tìm thấy đợt mua lại.", "Buyback event not found."), 404, "not_found")
    asset = _require_asset(db, row.asset_id)
    _assert_asset_issuer(user, asset)
    if row.onchain_id is None:
        raise CorporateActionError(
            tr("Đợt mua lại chưa hoàn tất khởi tạo trên hệ thống.", "Buyback has not been initialized on-chain yet."),
            409,
            "no_onchain_id",
        )
    vault = vault_contract()
    fn = vault.functions.finalizeBuyback(int(row.onchain_id))
    ctx = {"corporate_action_id": row.id}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="finalizeBuyback",
        contract_name="RedemptionVault",
        fn=fn,
        db=db,
        wallet_action=("corporate_actions.finalize", ctx),
    )
    return _finalize_finalize_buyback(db, user, tx_hash, ctx)


def _finalize_finalize_buyback(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404)
    try:
        vault = vault_contract()
        receipt = get_web3().eth.get_transaction_receipt(tx_hash)
        finalized = list(vault.events.BuybackFinalized().process_receipt(receipt))
        if finalized:
            args = finalized[0]["args"]
            row.total_tendered_raw = str(int(args["totalTendered"]))
            row.accepted_ratio_x18 = str(int(args["acceptedRatioX18"]))
        elif row.onchain_id is not None:
            status = vault.functions.buybackStatus(int(row.onchain_id)).call()
            row.total_tendered_raw = str(int(status[0]))
            row.accepted_ratio_x18 = str(int(status[2]))
    except Exception as exc:  # noqa: BLE001
        log.warning("finalize receipt parse failed: %s", exc)
    row.status = "finalized"
    db.commit()
    db.refresh(row)
    out = serialize_action(row)
    out["tx_hash"] = tx_hash
    return out


def tender(db: Session, user: User, action_id: int, amount_raw: str) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None or row.kind != "buyback":
        raise CorporateActionError(tr("Không tìm thấy đợt mua lại.", "Buyback event not found."), 404, "not_found")
    if user.role_label != "investor":
        raise CorporateActionError(tr("Chỉ nhà đầu tư mới được đăng ký bán lại token.", "Only investors can tender tokens for buyback."), 403, "forbidden")
    amount = _parse_raw(amount_raw, "amount_raw")
    if int(amount) % ASSET_UNIT != 0:
        raise CorporateActionError(tr("Số lượng đăng ký bán lại phải là số token nguyên.", "Tender amount must be a whole number of tokens."), 400, "invalid_amount")
    if row.onchain_id is None:
        raise CorporateActionError(
            tr("Đợt mua lại chưa hoàn tất khởi tạo trên hệ thống.", "Buyback has not been initialized on-chain yet."),
            409,
            "no_onchain_id",
        )
    asset = _require_asset(db, row.asset_id)
    vault = vault_contract()
    token = asset_token(asset.token_address)
    ensure_allowance(
        token=token,
        owner=user.address,
        spender=vault.address,
        amount=int(amount),
        role_label=user.role_label,
        user_id=user.id,
        action="approveVaultTender",
        contract_name="AssetToken",
        db=db,
    )
    fn = vault.functions.tender(int(row.onchain_id), int(amount))
    ctx = {"corporate_action_id": row.id, "amount_raw": amount, "holder": user.address}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="tender",
        contract_name="RedemptionVault",
        fn=fn,
        db=db,
        wallet_action=("corporate_actions.tender", ctx),
    )
    return _finalize_tender(db, user, tx_hash, ctx)


def _refresh_buyback_position_from_chain(db: Session, row: CorporateAction, holder: str) -> CorporateActionPosition:
    """Set absolute tendered totals from RedemptionVault (avoids double-counting with sync)."""
    pos = _position(db, row.id, holder)
    if row.onchain_id is None:
        return pos
    try:
        vault = vault_contract()
        held = int(vault.functions.tendered(int(row.onchain_id), Web3.to_checksum_address(holder)).call())
        pos.tendered_raw = str(held)
        status = vault.functions.buybackStatus(int(row.onchain_id)).call()
        row.total_tendered_raw = str(int(status[0]))
        if status[5]:  # finalized
            row.accepted_ratio_x18 = str(int(status[2]))
            row.status = "finalized"
        funds = vault.functions.buybackFunds(int(row.onchain_id)).call()
        row.funded_raw = str(int(funds[4]))
        if row.status != "finalized" and _buyback_fully_funded(row):
            row.status = "open"
        elif row.status not in ("finalized", "open") and int(row.funded_raw or "0") > 0:
            row.status = "funding"
    except Exception as exc:  # noqa: BLE001
        log.warning("refresh buyback from chain failed: %s", exc)
    return pos


def _finalize_tender(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404)
    holder = ctx.get("holder") or user.address
    pos = _refresh_buyback_position_from_chain(db, row, holder)
    # Fallback if chain read unavailable: use receipt Tendered absolute sum via refresh only
    if int(pos.tendered_raw or "0") == 0 and ctx.get("amount_raw"):
        try:
            vault = vault_contract()
            receipt = get_web3().eth.get_transaction_receipt(tx_hash)
            for ev in vault.events.Tendered().process_receipt(receipt):
                if int(ev["args"]["id"]) == int(row.onchain_id or -1):
                    pos = _refresh_buyback_position_from_chain(db, row, holder)
                    break
        except Exception as exc:  # noqa: BLE001
            log.warning("tender receipt fallback failed: %s", exc)
            pos.tendered_raw = str(int(pos.tendered_raw or "0") + int(ctx["amount_raw"]))
            row.total_tendered_raw = str(int(row.total_tendered_raw or "0") + int(ctx["amount_raw"]))
    db.commit()
    out = serialize_action(row, [pos])
    out["tx_hash"] = tx_hash
    return out


def claim_buyback(db: Session, user: User, action_id: int) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None or row.kind != "buyback":
        raise CorporateActionError(tr("Không tìm thấy đợt mua lại.", "Buyback event not found."), 404, "not_found")
    if row.onchain_id is None:
        raise CorporateActionError(
            tr("Đợt mua lại chưa hoàn tất khởi tạo trên hệ thống.", "Buyback has not been initialized on-chain yet."),
            409,
            "no_onchain_id",
        )
    vault = vault_contract()
    fn = vault.functions.claimBuyback(int(row.onchain_id))
    ctx = {"corporate_action_id": row.id, "holder": user.address}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="claimBuyback",
        contract_name="RedemptionVault",
        fn=fn,
        db=db,
        wallet_action=("corporate_actions.claim", ctx),
    )
    return _finalize_claim(db, user, tx_hash, ctx)


def _finalize_claim(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404)
    pos = _position(db, row.id, ctx.get("holder") or user.address)
    pos.claimed = True
    # Best-effort: sync paid/accepted from chain if available
    try:
        vault = vault_contract()
        if row.onchain_id is not None:
            receipt = get_web3().eth.get_transaction_receipt(tx_hash)
            claimed_ev = list(vault.events.BuybackClaimed().process_receipt(receipt))
            if claimed_ev:
                args = claimed_ev[0]["args"]
                pos.accepted_raw = str(int(args["accepted"]))
                pos.paid_raw = str(int(args["paid"]))
    except Exception as exc:  # noqa: BLE001
        log.warning("claim receipt parse failed: %s", exc)
    db.commit()
    out = serialize_action(row, [pos])
    out["tx_hash"] = tx_hash
    return out


def create_liquidation(
    db: Session,
    user: User,
    asset_id: int,
    *,
    property_record: str,
    spv_wallet: str,
    deadline: int | str | datetime | None,
    proceeds_raw: str,
    sale_price_raw: str,
    proposal_row_id: int | None = None,
    skip_discount_check: bool = False,
    duration_days: int | None = None,
) -> dict:
    asset = _require_asset(db, asset_id)
    _assert_asset_issuer(user, asset)
    proceeds = _parse_raw(proceeds_raw, "proceeds_raw")
    sale = _parse_raw(sale_price_raw, "sale_price_raw")  # required > 0 (F8)
    if duration_days is not None:
        if int(duration_days) < 1:
            raise CorporateActionError(tr("Số ngày thanh lý phải từ 1 ngày trở lên.", "Liquidation duration must be at least 1 day."), 400, "invalid_duration")
        deadline = chain_timestamp() + int(duration_days) * 86400
    elif deadline is None or deadline == "":
        raise CorporateActionError(tr("Vui lòng nhập thời hạn hoặc số ngày thanh lý.", "Please provide a deadline or duration in days."), 400, "deadline_required")
    deadline_dt = _parse_ts(deadline, "deadline")
    if not skip_discount_check:
        assert_second_vote_if_needed(
            db, asset_id=asset_id, sale_price_raw=sale, proposal_row_id=proposal_row_id
        )

    ga = (
        db.query(GovernanceAsset)
        .filter(GovernanceAsset.real_estate_id == asset_id)
        .one_or_none()
    )
    if ga is None or not (ga.record_address or "").strip():
        raise CorporateActionError(
            tr(
                "Tài sản chưa kích hoạt chức năng biểu quyết quản trị.",
                "Governance has not been enabled for this property yet.",
            ),
            409,
            "governance_required",
        )
    record = _checksum_addr(ga.record_address, "property_record")
    if (property_record or "").strip():
        supplied = _checksum_addr(property_record, "property_record")
        if supplied.lower() != record.lower():
            raise CorporateActionError(
                tr(
                    "Thông tin hồ sơ tài sản không khớp với cấu hình quản trị chính thức.",
                    "Property record address does not match the official governance setup.",
                ),
                400,
                "invalid_property_record",
            )
    spv = _checksum_addr(spv_wallet, "spv_wallet")

    # Vault + allowance before pending row so WalletActionRequired / 503 leave no orphan.
    vault = vault_contract()
    _ensure_vault_burner(db, user, asset, vault)
    token = Web3.to_checksum_address(asset.token_address)
    _ensure_vault_property_record(db, user, token, record, vault)
    usdc = contract("MockUSDC")
    ensure_allowance(
        token=usdc,
        owner=user.address,
        spender=vault.address,
        amount=int(proceeds),
        role_label=user.role_label,
        user_id=user.id,
        action="approveVaultLiq",
        contract_name="MockUSDC",
        db=db,
    )
    fn = vault.functions.openLiquidation(
        token, record, spv, _to_unix(deadline_dt), int(proceeds)
    )

    row = CorporateAction(
        asset_id=asset.id,
        kind="liquidation",
        onchain_id=None,
        proposal_row_id=proposal_row_id,
        price_per_token_raw="0",
        max_amount_raw="0",
        funded_raw="0",
        total_tendered_raw="0",
        accepted_ratio_x18="0",
        start=_now(),
        end=deadline_dt,
        status="pending",
        sale_price_raw=sale,
        spv_address=spv,
        property_record=record,
        created_by=user.id,
        created_at=_now(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    ctx = {
        "corporate_action_id": row.id,
        "asset_id": asset.id,
        "proceeds_raw": proceeds,
        "kind": "liquidation",
    }
    try:
        from app.services.wallet import WalletActionRequired

        tx_hash = send_address_tx(
            address=user.address,
            role_label=user.role_label,
            user_id=user.id,
            action="openLiquidation",
            contract_name="RedemptionVault",
            fn=fn,
            db=db,
            wallet_action=("corporate_actions.open_liquidation", ctx),
        )
    except WalletActionRequired:
        raise
    except Exception:
        row.status = "failed"
        db.commit()
        raise
    return _finalize_open_liquidation(db, user, tx_hash, ctx)


def _finalize_open_liquidation(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404)
    row.funded_raw = str(ctx["proceeds_raw"])
    row.status = "open"
    db.commit()
    db.refresh(row)
    out = serialize_action(row)
    out["tx_hash"] = tx_hash
    return out


def redeem(db: Session, user: User, action_id: int, amount_raw: str) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None or row.kind != "liquidation":
        raise CorporateActionError(tr("Không tìm thấy đợt thanh lý.", "Liquidation event not found."), 404, "not_found")
    if user.role_label != "investor":
        raise CorporateActionError(tr("Chỉ nhà đầu tư mới được tất toán thanh lý.", "Only investors can redeem liquidation proceeds."), 403, "forbidden")
    amount = _parse_raw(amount_raw, "amount_raw")
    if int(amount) % ASSET_UNIT != 0:
        raise CorporateActionError(tr("Số lượng tất toán phải là số token nguyên.", "Redemption amount must be a whole number of tokens."), 400, "invalid_amount")
    asset = _require_asset(db, row.asset_id)
    vault = vault_contract()
    token = asset_token(asset.token_address)
    ensure_allowance(
        token=token,
        owner=user.address,
        spender=vault.address,
        amount=int(amount),
        role_label=user.role_label,
        user_id=user.id,
        action="approveVaultRedeem",
        contract_name="AssetToken",
        db=db,
    )
    fn = vault.functions.redeem(Web3.to_checksum_address(asset.token_address), int(amount))
    ctx = {"corporate_action_id": row.id, "amount_raw": amount, "holder": user.address}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="redeem",
        contract_name="RedemptionVault",
        fn=fn,
        db=db,
        wallet_action=("corporate_actions.redeem", ctx),
    )
    return _finalize_redeem(db, user, tx_hash, ctx)


def _finalize_redeem(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404)
    holder = ctx.get("holder") or user.address
    try:
        vault = vault_contract()
        receipt = get_web3().eth.get_transaction_receipt(tx_hash)
        redeemed = list(vault.events.Redeemed().process_receipt(receipt))
        if redeemed:
            ev = redeemed[0]
            log_index = int(ev.get("logIndex", 0))
            _apply_redeemed_once(
                db,
                row,
                holder=holder,
                amount=int(ev["args"]["amount"]),
                paid=int(ev["args"]["paid"]),
                tx_hash=tx_hash,
                log_index=log_index,
                actor=user,
            )
        else:
            log.warning("redeem receipt has no Redeemed event tx=%s", tx_hash)
    except Exception as exc:  # noqa: BLE001
        log.warning("redeem receipt parse failed: %s", exc)
    db.commit()
    pos = _position(db, row.id, holder)
    asset = db.get(RealEstate, row.asset_id)
    out = serialize_action(row, [pos], asset=asset)
    out["tx_hash"] = tx_hash
    return out


def sweep(db: Session, user: User, action_id: int) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None or row.kind != "liquidation":
        raise CorporateActionError(tr("Không tìm thấy đợt thanh lý.", "Liquidation event not found."), 404, "not_found")
    asset = _require_asset(db, row.asset_id)
    _assert_asset_issuer(user, asset)
    vault = vault_contract()
    fn = vault.functions.sweepLiquidation(Web3.to_checksum_address(asset.token_address))
    ctx = {"corporate_action_id": row.id}
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="sweepLiquidation",
        contract_name="RedemptionVault",
        fn=fn,
        db=db,
        wallet_action=("corporate_actions.sweep", ctx),
    )
    return _finalize_sweep(db, user, tx_hash, ctx)


def _finalize_sweep(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404)
    row.status = "swept"
    db.commit()
    db.refresh(row)
    out = serialize_action(row)
    out["tx_hash"] = tx_hash
    return out


def attach_sale_contract(
    db: Session,
    user: User,
    action_id: int,
    *,
    file_sha256: str,
    file_uri: str = "",
) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None:
        raise CorporateActionError(tr("Không tìm thấy sự kiện tài sản.", "Corporate action not found."), 404, "not_found")
    asset = _require_asset(db, row.asset_id)
    _assert_asset_issuer(user, asset)
    h = (file_sha256 or "").strip().lower()
    if not SHA256_RE.match(h):
        raise CorporateActionError(
            tr("Mã xác thực tệp hợp đồng (SHA-256) không đúng định dạng.", "Invalid contract file verification hash (SHA-256)."),
            400,
            "invalid_hash",
        )
    row.contract_hash = h
    row.contract_uri = (file_uri or "").strip()
    db.commit()
    db.refresh(row)
    wf.append_audit(
        db,
        "corporate_action",
        row.id,
        row.status,
        row.status,
        user,
        {"now": _now(), "reason": f"sale-contract {h}", "attachment_sha256": h},
    )
    db.commit()
    return serialize_action(row)


def halt_secondary_trading(db: Session, asset: RealEstate, *, reason: str, tx_hash: str = "") -> None:
    """Stop secondary order-book trading. Off-chain halt must succeed; on-chain pause is best-effort."""
    from app.services import orderbook as ob

    chain_tx: str | None = tx_hash or None
    if ob.order_settlement_address():
        try:
            s_contract = ob.settlement_contract()
            token_cs = Web3.to_checksum_address(asset.token_address)
            if not bool(s_contract.functions.tradingPaused(token_cs).call()):
                chain_tx = send_role_tx(
                    "compliance",
                    None,
                    "setTradingPaused",
                    "OrderSettlement",
                    s_contract.functions.setTradingPaused(token_cs, True),
                    db,
                    note=reason,
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("chain halt skipped for asset %s (will still halt off-chain): %s", asset.id, exc)

    # Off-chain halt must not be swallowed — secondary book must stop when liquidating.
    ob._apply_halt_state(  # noqa: SLF001 — shared halt writer
        db,
        asset=asset,
        halted=True,
        reason=reason,
        actor_label="system",
        actor_user=None,
        tx_hash=chain_tx,
    )


def _trading_halted(db: Session, asset_id: int) -> bool:
    halt = db.query(AssetTradingHalt).filter(AssetTradingHalt.asset_id == asset_id).one_or_none()
    return bool(halt is not None and halt.halted)


def on_property_for_sale(db: Session, asset_id: int, *, tx_hash: str = "", note: str = "") -> bool:
    """SYSTEM: operating → liquidating when PropertyRecord becomes ForSale; halt trading.

    Idempotent: if already liquidating but halt failed mid-way, retry halt on next sync.
    """
    dossier = _dossier_for_asset(db, asset_id)
    if dossier is None or dossier.state not in ("operating", "liquidating"):
        return False
    reason = (note or "PropertyRecord ForSale — dừng giao dịch thứ cấp, chuyển thanh lý").strip()
    did_work = False
    if dossier.state == "operating":
        try:
            wf.transition(db, dossier, "liquidating", None, reason=reason, tx_hash=tx_hash)
            did_work = True
        except wf.TransitionError as exc:
            log.warning("for-sale transition skipped asset=%s: %s", asset_id, exc)
            return False
    asset = db.get(RealEstate, asset_id)
    if asset is not None and not _trading_halted(db, asset_id):
        halt_secondary_trading(db, asset, reason=reason, tx_hash=tx_hash)
        did_work = True
    return did_work


def _liquidation_fully_redeemed(db: Session, row: CorporateAction) -> bool:
    """True when holders have redeemed >= totalSupplyAtOpen (sweep leftover may be 0)."""
    max_amt = int(row.max_amount_raw or "0")
    if max_amt <= 0:
        return False
    positions = (
        db.query(CorporateActionPosition)
        .filter(CorporateActionPosition.corporate_action_id == row.id)
        .all()
    )
    redeemed = sum(int(p.accepted_raw or "0") for p in positions)
    return redeemed >= max_amt


def close_asset_after_settlement(
    db: Session,
    user: User,
    asset_id: int,
    *,
    reason: str,
) -> dict:
    """Admin confirms liquidating → closed after liquidation settlement (SPV wound down)."""
    if user.role_label != "admin":
        raise CorporateActionError(
            tr("Chỉ quản trị viên mới được đóng tài sản sau khi tất toán.", "Only administrators can close a property after settlement."),
            403,
            "forbidden",
        )
    if not (reason or "").strip():
        raise CorporateActionError(tr("Vui lòng nhập lý do đóng tài sản.", "Please provide a reason for closing this property."), 400, "reason_required")
    dossier = _dossier_for_asset(db, asset_id)
    if dossier is None:
        raise CorporateActionError(tr("Không tìm thấy hồ sơ tài sản.", "Property dossier not found."), 404, "dossier_not_found")
    swept = (
        db.query(CorporateAction)
        .filter(
            CorporateAction.asset_id == asset_id,
            CorporateAction.kind == "liquidation",
            CorporateAction.status == "swept",
        )
        .first()
    )
    settled = swept is not None
    if not settled:
        # 100% redeem before deadline → sweep may revert with 0 leftover; allow close.
        open_liq = (
            db.query(CorporateAction)
            .filter(
                CorporateAction.asset_id == asset_id,
                CorporateAction.kind == "liquidation",
                CorporateAction.status.in_(("open", "funding", "finalized")),
            )
            .order_by(CorporateAction.id.desc())
            .first()
        )
        if open_liq is not None and _liquidation_fully_redeemed(db, open_liq):
            settled = True
    if not settled:
        raise CorporateActionError(
            tr(
                "Tài sản chưa hoàn tất tất toán thanh lý nên chưa thể đóng.",
                "Liquidation settlement must be completed before closing this property.",
            ),
            409,
            "not_settled",
        )
    try:
        wf.transition(db, dossier, "closed", user, reason=reason.strip())
    except wf.TransitionError as exc:
        raise CorporateActionError(exc.message, 409, exc.code) from exc
    return {"asset_id": asset_id, "state": dossier.state, "reason": reason.strip()}


def _cursor(db: Session, key: str, address: str) -> ChainSyncCursor:
    row = db.query(ChainSyncCursor).filter(ChainSyncCursor.cursor_key == key).one_or_none()
    if row is None or (row.contract_address or "").lower() != address.lower():
        if row is None:
            row, created = get_or_create_cursor(db, key, address, -1, _now())
            if not created and (row.contract_address or "").lower() == address.lower():
                return row
        row.contract_address = address
        row.last_block = -1
    return row


def _hx(v: Any) -> str:
    if hasattr(v, "hex"):
        h = v.hex()
        return h if h.startswith("0x") else "0x" + h
    s = str(v)
    return s if s.startswith("0x") else "0x" + s


def _asset_by_token(db: Session, token: str) -> RealEstate | None:
    return (
        db.query(RealEstate)
        .filter(func.lower(RealEstate.token_address) == token.lower())
        .one_or_none()
    )


def _buyback_row(db: Session, onchain_id: int) -> CorporateAction | None:
    return (
        db.query(CorporateAction)
        .filter(CorporateAction.kind == "buyback", CorporateAction.onchain_id == onchain_id)
        .one_or_none()
    )


def _liq_row(db: Session, asset_id: int) -> CorporateAction | None:
    return (
        db.query(CorporateAction)
        .filter(CorporateAction.asset_id == asset_id, CorporateAction.kind == "liquidation")
        .order_by(CorporateAction.id.desc())
        .first()
    )


def _sync_event_seen(db: Session, *, action_id: int, tx_hash: str, log_index: int, ev_name: str) -> bool:
    """Return True if this (tx, log) was already applied (check-only; mark after success)."""
    return _event_already_applied(db, action_id, _event_marker(ev_name, tx_hash, log_index))


def _apply_vault_sync_event(
    db: Session,
    counts: dict,
    *,
    ev_name: str,
    args: dict,
    tx_hash: str,
    log_index: int,
) -> None:
    if ev_name == "BuybackCreated":
        asset = _asset_by_token(db, args["assetToken"])
        oid = int(args["id"])
        existing = _buyback_row(db, oid)
        if existing is None and asset is not None:
            pending = (
                db.query(CorporateAction)
                .filter(
                    CorporateAction.asset_id == asset.id,
                    CorporateAction.kind == "buyback",
                    CorporateAction.onchain_id.is_(None),
                    CorporateAction.status.in_(("pending", "funding")),
                )
                .order_by(CorporateAction.id.desc())
                .first()
            )
            if pending is not None:
                pending.onchain_id = oid
                pending.price_per_token_raw = str(int(args["pricePerToken"]))
                pending.max_amount_raw = str(int(args["maxAmount"]))
                pending.start = datetime.utcfromtimestamp(int(args["start"]))
                pending.end = datetime.utcfromtimestamp(int(args["end"]))
                pending.status = "funding"
                existing = pending
            else:
                existing = CorporateAction(
                    asset_id=asset.id,
                    kind="buyback",
                    onchain_id=oid,
                    price_per_token_raw=str(int(args["pricePerToken"])),
                    max_amount_raw=str(int(args["maxAmount"])),
                    funded_raw="0",
                    start=datetime.utcfromtimestamp(int(args["start"])),
                    end=datetime.utcfromtimestamp(int(args["end"])),
                    status="funding",
                    created_by=asset.issuer_id or 1,
                    created_at=_now(),
                )
                db.add(existing)
                db.flush()
            counts["buybacks"] += 1
        elif existing is not None:
            if existing.status == "pending":
                existing.status = "funding"
            counts["buybacks"] += 1
    elif ev_name == "BuybackFunded":
        row = _buyback_row(db, int(args["id"]))
        if row is not None:
            row.funded_raw = str(int(args["totalFunded"]))
            row.status = "open" if _buyback_fully_funded(row) else "funding"
            counts["funded"] += 1
    elif ev_name == "Tendered":
        row = _buyback_row(db, int(args["id"]))
        if row is not None:
            holder = Web3.to_checksum_address(args["holder"])
            if not _sync_event_seen(
                db, action_id=row.id, tx_hash=tx_hash, log_index=log_index, ev_name=ev_name
            ):
                _refresh_buyback_position_from_chain(db, row, holder)
                _mark_event_applied(
                    db, row.id, _event_marker(ev_name, tx_hash, log_index), tx_hash
                )
                counts["tenders"] += 1
    elif ev_name == "BuybackFinalized":
        row = _buyback_row(db, int(args["id"]))
        if row is not None:
            row.total_tendered_raw = str(int(args["totalTendered"]))
            row.accepted_ratio_x18 = str(int(args["acceptedRatioX18"]))
            row.status = "finalized"
            counts["finalized"] += 1
    elif ev_name == "BuybackClaimed":
        row = _buyback_row(db, int(args["id"]))
        if row is not None:
            holder = Web3.to_checksum_address(args["holder"])
            if not _sync_event_seen(
                db, action_id=row.id, tx_hash=tx_hash, log_index=log_index, ev_name=ev_name
            ):
                pos = _position(db, row.id, holder)
                pos.accepted_raw = str(int(args["accepted"]))
                pos.paid_raw = str(int(args["paid"]))
                pos.claimed = True
                _mark_event_applied(
                    db, row.id, _event_marker(ev_name, tx_hash, log_index), tx_hash
                )
                counts["claims"] += 1
    elif ev_name == "LiquidationOpened":
        asset = _asset_by_token(db, args["assetToken"])
        if asset is not None:
            row = _liq_row(db, asset.id)
            if row is None or row.status == "failed":
                row = CorporateAction(
                    asset_id=asset.id,
                    kind="liquidation",
                    funded_raw=str(int(args["proceeds"])),
                    max_amount_raw=str(int(args["totalSupplyAtOpen"])),
                    end=datetime.utcfromtimestamp(int(args["deadline"])),
                    status="open",
                    property_record=Web3.to_checksum_address(args["propertyRecord"]),
                    spv_address=Web3.to_checksum_address(args["spv"]),
                    created_by=asset.issuer_id or 1,
                    created_at=_now(),
                )
                db.add(row)
            else:
                row.funded_raw = str(int(args["proceeds"]))
                row.max_amount_raw = str(int(args["totalSupplyAtOpen"]))
                row.status = "open"
                row.property_record = Web3.to_checksum_address(args["propertyRecord"])
                row.spv_address = Web3.to_checksum_address(args["spv"])
            counts["liquidations"] += 1
    elif ev_name == "LiquidationFunded":
        asset = _asset_by_token(db, args["assetToken"])
        if asset is not None:
            row = _liq_row(db, asset.id)
            if row is not None:
                row.funded_raw = str(int(args["totalProceeds"]))
                counts["funded"] += 1
    elif ev_name == "Redeemed":
        asset = _asset_by_token(db, args["assetToken"])
        if asset is not None:
            row = _liq_row(db, asset.id)
            if row is not None and _apply_redeemed_once(
                db,
                row,
                holder=Web3.to_checksum_address(args["holder"]),
                amount=int(args["amount"]),
                paid=int(args["paid"]),
                tx_hash=tx_hash,
                log_index=log_index,
            ):
                counts["redeems"] += 1
    elif ev_name == "LiquidationSwept":
        asset = _asset_by_token(db, args["assetToken"])
        if asset is not None:
            row = _liq_row(db, asset.id)
            if row is not None:
                row.status = "swept"
                counts["sweeps"] += 1


def sync_vault_events(db: Session) -> dict:
    """Read RedemptionVault (+ PropertyRecord StatusChanged) events via ChainSyncCursor."""
    counts = {
        "buybacks": 0,
        "funded": 0,
        "tenders": 0,
        "finalized": 0,
        "claims": 0,
        "liquidations": 0,
        "redeems": 0,
        "sweeps": 0,
        "for_sale": 0,
    }
    if not vault_available():
        return counts | {"skipped": "vault_missing"}

    try:
        vault = vault_contract()
        w3 = get_web3()
    except Exception as exc:  # noqa: BLE001
        log.warning("corporate_actions sync skipped: %s", exc)
        return counts | {"skipped": str(exc)}

    cur = _cursor(db, CURSOR_KEY, vault.address)
    head = int(w3.eth.block_number)
    lo = int(cur.last_block) + 1
    raw_events: list[tuple[int, int, int, str, dict]] = []
    scan_ok_through = int(cur.last_block)
    while lo <= head:
        hi = min(head, lo + LOG_CHUNK - 1)
        chunk_ok = True
        chunk_events: list[tuple[int, int, int, str, dict]] = []
        for ev_name in (*BUYBACK_EVENTS, *LIQUIDATION_EVENTS):
            try:
                ev_obj = getattr(vault.events, ev_name)()
                for ev in ev_obj.get_logs(from_block=lo, to_block=hi):
                    chunk_events.append(
                        (
                            int(ev["blockNumber"]),
                            int(ev.get("transactionIndex", 0)),
                            int(ev.get("logIndex", 0)),
                            ev_name,
                            ev,
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning("event %s chunk %s-%s failed: %s", ev_name, lo, hi, exc)
                chunk_ok = False
                break
        if not chunk_ok:
            break
        raw_events.extend(chunk_events)
        scan_ok_through = hi
        lo = hi + 1

    raw_events.sort(key=lambda item: (item[0], item[1], item[2]))
    for _blk, _txi, log_index, ev_name, ev in raw_events:
        args = ev["args"]
        tx_hash = _hx(ev["transactionHash"])
        try:
            # Savepoint: if handler fails after mutating, roll back so we don't mark/commit half-applied.
            with db.begin_nested():
                _apply_vault_sync_event(
                    db, counts, ev_name=ev_name, args=args, tx_hash=tx_hash, log_index=log_index
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("sync event %s failed: %s", ev_name, exc)

    cur.last_block = scan_ok_through
    cur.updated_at = _now()
    db.commit()

    # PropertyRecord StatusChanged → ForSale
    for ga in db.query(GovernanceAsset).all():
        try:
            record = contract("PropertyRecord", address=ga.record_address)
            pcur = _cursor(db, f"{PROPERTY_CURSOR_PREFIX}{ga.record_address.lower()}", ga.record_address)
            plo = int(pcur.last_block) + 1
            p_ok = int(pcur.last_block)
            while plo <= head:
                phi = min(head, plo + LOG_CHUNK - 1)
                try:
                    for ev in record.events.StatusChanged().get_logs(from_block=plo, to_block=phi):
                        current = int(ev["args"]["current"])
                        if current == 1:  # ForSale
                            if on_property_for_sale(
                                db,
                                ga.real_estate_id,
                                tx_hash=_hx(ev["transactionHash"]),
                                note=str(ev["args"].get("note") or "ForSale"),
                            ):
                                counts["for_sale"] += 1
                    p_ok = phi
                except Exception as exc:  # noqa: BLE001
                    log.warning("property sync chunk %s-%s: %s", plo, phi, exc)
                    break
                plo = phi + 1
            pcur.last_block = p_ok
            pcur.updated_at = _now()
        except Exception as exc:  # noqa: BLE001
            log.warning("property sync %s: %s", ga.record_address, exc)
    db.commit()
    return counts


def register_finalizers() -> None:
    from app.services.wallet import finalizer

    @finalizer("corporate_actions.create_buyback")
    def _fb(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_create_buyback(db, user, tx_hash, ctx)

    @finalizer("corporate_actions.fund")
    def _ff(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_fund(db, user, tx_hash, ctx)

    @finalizer("corporate_actions.finalize")
    def _fz(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_finalize_buyback(db, user, tx_hash, ctx)

    @finalizer("corporate_actions.tender")
    def _ft(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_tender(db, user, tx_hash, ctx)

    @finalizer("corporate_actions.claim")
    def _fc(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_claim(db, user, tx_hash, ctx)

    @finalizer("corporate_actions.open_liquidation")
    def _fl(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_open_liquidation(db, user, tx_hash, ctx)

    @finalizer("corporate_actions.redeem")
    def _fr(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_redeem(db, user, tx_hash, ctx)

    @finalizer("corporate_actions.sweep")
    def _fs(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_sweep(db, user, tx_hash, ctx)


register_finalizers()
