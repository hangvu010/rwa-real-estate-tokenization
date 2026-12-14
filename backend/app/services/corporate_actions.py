"""P3-02: RedemptionVault buyback / liquidation — DB mirror, wallet txs, chain sync, F8 guards."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.config import get_settings
from app.models.db import (
    AssetDossier,
    ChainSyncCursor,
    CorporateAction,
    CorporateActionPosition,
    GovernanceAsset,
    GovernanceProposal,
    RealEstate,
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
    "BuybackSurplusReclaimed",
)
LIQUIDATION_EVENTS = (
    "LiquidationOpened",
    "LiquidationFunded",
    "Redeemed",
    "LiquidationSwept",
    "PropertyRecordRegistered",
)
PASSED_PROPOSAL_STATES = frozenset({"Succeeded", "Queued", "Executed"})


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
        raise CorporateActionError("RedemptionVault chưa được triển khai trên mạng này", 503, "vault_missing")
    return contract("RedemptionVault", address=addr)


def _now() -> datetime:
    return datetime.utcnow()


def _require_asset(db: Session, asset_id: int) -> RealEstate:
    asset = db.get(RealEstate, asset_id)
    if asset is None:
        raise CorporateActionError("Không tìm thấy tài sản", 404, "asset_not_found")
    if not asset.token_address:
        raise CorporateActionError("Tài sản chưa được token hóa", 400, "asset_not_tokenized")
    return asset


def _parse_raw(value: str, field: str, *, allow_zero: bool = False) -> str:
    raw = (value or "").strip()
    if not raw or not raw.isascii() or not raw.isdigit():
        raise CorporateActionError(f"{field} phải là số nguyên không âm ASCII (raw)")
    n = int(raw)
    if not allow_zero and n == 0:
        raise CorporateActionError(f"{field} phải > 0")
    return str(n)


def _parse_ts(value: int | str | datetime | None, field: str) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if value is None or value == "":
        raise CorporateActionError(f"{field} bắt buộc")
    try:
        if isinstance(value, str) and not value.isdigit():
            return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
        return datetime.utcfromtimestamp(int(value))
    except (ValueError, OSError, OverflowError) as exc:
        raise CorporateActionError(f"{field} không hợp lệ") from exc


def _to_unix(dt: datetime | None) -> int:
    if dt is None:
        return 0
    return int(dt.replace(tzinfo=timezone.utc).timestamp()) if dt.tzinfo is None else int(dt.timestamp())


def discount_exceeds_band(sale_price_raw: int, valuation_raw: int, band: float | None = None) -> bool:
    """True when sale is more than `band` below valuation (F8 second-vote gate)."""
    if valuation_raw <= 0 or sale_price_raw <= 0:
        return False
    b = get_settings().valuation_sale_band if band is None else band
    floor = int(valuation_raw * (1.0 - float(b)))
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
    """If sale price is below valuation beyond the band, require a passed second governance vote."""
    asset = _require_asset(db, asset_id)
    sale = int(_parse_raw(sale_price_raw, "sale_price_raw", allow_zero=True))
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
    out["message"] = (
        f"Giá bán thấp hơn định giá quá ngưỡng ±{band * 100:.0f}% — cần liên kết đề xuất biểu quyết lần hai đã thông qua"
    )
    if proposal_row_id is None:
        raise CorporateActionError(out["message"], 409, "second_vote_required")
    row = db.get(GovernanceProposal, proposal_row_id)
    if row is None or row.real_estate_id != asset_id:
        raise CorporateActionError("Đề xuất biểu quyết không thuộc tài sản này", 400, "invalid_proposal")
    if (row.state or "") not in PASSED_PROPOSAL_STATES:
        raise CorporateActionError(
            f"Đề xuất #{proposal_row_id} chưa thông qua (state={row.state})",
            409,
            "proposal_not_passed",
        )
    # Second vote: at least one earlier passed sell_asset / accept_buyback besides this row.
    prior = (
        db.query(GovernanceProposal)
        .filter(
            GovernanceProposal.real_estate_id == asset_id,
            GovernanceProposal.id != row.id,
            GovernanceProposal.state.in_(tuple(PASSED_PROPOSAL_STATES)),
            GovernanceProposal.template.in_(("sell_asset", "accept_buyback")),
        )
        .count()
    )
    if prior < 1 and (row.template or "") not in ("sell_asset", "accept_buyback"):
        raise CorporateActionError(
            "Cần đề xuất biểu quyết lần hai (mẫu bán tài sản / chấp nhận buyback) đã thông qua",
            409,
            "second_vote_required",
        )
    if prior < 1:
        # Linked row itself is the second vote only if another sell motion already passed — warn soft path:
        # allow when linked proposal is Executed sell_asset (issuer explicitly links the confirming vote).
        if (row.template or "") not in ("sell_asset", "accept_buyback") or row.state != "Executed":
            raise CorporateActionError(
                "Cần đề xuất biểu quyết lần hai đã Executed khi giá thấp hơn định giá quá ngưỡng",
                409,
                "second_vote_required",
            )
    out["proposal_row_id"] = row.id
    return out


def serialize_action(row: CorporateAction, positions: list[CorporateActionPosition] | None = None) -> dict:
    return {
        "id": row.id,
        "asset_id": row.asset_id,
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


def list_for_asset(db: Session, asset_id: int) -> list[dict]:
    _require_asset(db, asset_id)
    rows = (
        db.query(CorporateAction)
        .filter(CorporateAction.asset_id == asset_id)
        .order_by(CorporateAction.id.desc())
        .all()
    )
    return [serialize_action(r) for r in rows]


def get_action(db: Session, action_id: int) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None:
        raise CorporateActionError("Không tìm thấy sự kiện doanh nghiệp", 404, "not_found")
    positions = (
        db.query(CorporateActionPosition)
        .filter(CorporateActionPosition.corporate_action_id == action_id)
        .all()
    )
    return serialize_action(row, positions)


def list_mine(db: Session, user: User) -> list[dict]:
    holder = (user.address or "").lower()
    if not holder:
        return []
    pos = (
        db.query(CorporateActionPosition)
        .filter(func.lower(CorporateActionPosition.holder) == holder)
        .order_by(CorporateActionPosition.id.desc())
        .all()
    )
    out = []
    for p in pos:
        action = db.get(CorporateAction, p.corporate_action_id)
        if action is None:
            continue
        item = serialize_action(action, [p])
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
    if user.role_label != "issuer" and user.role_label != "admin":
        raise CorporateActionError("Chỉ Issuer/Admin được tạo đề nghị mua lại", 403, "forbidden")
    if user.role_label == "issuer" and asset.issuer_id != user.id:
        raise CorporateActionError("Bạn không phải issuer của tài sản này", 403, "not_issuer")

    price = _parse_raw(price_per_token_raw, "price_per_token_raw")
    max_amt = _parse_raw(max_amount_raw, "max_amount_raw")
    if int(max_amt) % ASSET_UNIT != 0:
        raise CorporateActionError("max_amount_raw phải là bội của 1e18 (token nguyên)", 400, "invalid_amount")
    start_dt = _parse_ts(start, "start")
    end_dt = _parse_ts(end, "end")
    if end_dt <= start_dt:
        raise CorporateActionError("end phải sau start")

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

    vault = vault_contract()
    token = Web3.to_checksum_address(asset.token_address)
    fn = vault.functions.createBuyback(
        token,
        int(price),
        int(max_amt),
        _to_unix(start_dt),
        _to_unix(end_dt),
    )
    ctx = {"corporate_action_id": row.id, "asset_id": asset.id, "kind": "buyback"}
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
    return _finalize_create_buyback(db, user, tx_hash, ctx)


def _finalize_create_buyback(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError("Không tìm thấy corporate action", 404)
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
        raise CorporateActionError("Không tìm thấy sự kiện", 404, "not_found")
    asset = _require_asset(db, row.asset_id)
    if user.role_label not in ("issuer", "admin"):
        raise CorporateActionError("Chỉ Issuer/Admin được nạp quỹ", 403, "forbidden")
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
            raise CorporateActionError("Buyback chưa có onchain_id — đồng bộ hoặc tạo lại", 409, "no_onchain_id")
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
        raise CorporateActionError("Không tìm thấy sự kiện", 404)
    amount = str(ctx["amount_raw"])
    row.funded_raw = str(int(row.funded_raw or "0") + int(amount))
    if row.kind == "buyback" and row.status in ("pending", "funding"):
        row.status = "open"
    db.commit()
    db.refresh(row)
    out = serialize_action(row)
    out["tx_hash"] = tx_hash
    return out


def tender(db: Session, user: User, action_id: int, amount_raw: str) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None or row.kind != "buyback":
        raise CorporateActionError("Không tìm thấy đợt mua lại", 404, "not_found")
    if user.role_label != "investor":
        raise CorporateActionError("Chỉ NĐT được chào bán lại", 403, "forbidden")
    amount = _parse_raw(amount_raw, "amount_raw")
    if int(amount) % ASSET_UNIT != 0:
        raise CorporateActionError("amount_raw phải là bội của 1e18", 400, "invalid_amount")
    if row.onchain_id is None:
        raise CorporateActionError("Buyback chưa có onchain_id", 409, "no_onchain_id")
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


def _finalize_tender(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError("Không tìm thấy sự kiện", 404)
    amount = str(ctx["amount_raw"])
    pos = _position(db, row.id, ctx.get("holder") or user.address)
    pos.tendered_raw = str(int(pos.tendered_raw or "0") + int(amount))
    row.total_tendered_raw = str(int(row.total_tendered_raw or "0") + int(amount))
    db.commit()
    out = serialize_action(row, [pos])
    out["tx_hash"] = tx_hash
    return out


def claim_buyback(db: Session, user: User, action_id: int) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None or row.kind != "buyback":
        raise CorporateActionError("Không tìm thấy đợt mua lại", 404, "not_found")
    if row.onchain_id is None:
        raise CorporateActionError("Buyback chưa có onchain_id", 409, "no_onchain_id")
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
        raise CorporateActionError("Không tìm thấy sự kiện", 404)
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
    deadline: int | str | datetime,
    proceeds_raw: str,
    sale_price_raw: str = "0",
    proposal_row_id: int | None = None,
    skip_discount_check: bool = False,
) -> dict:
    asset = _require_asset(db, asset_id)
    if user.role_label not in ("issuer", "admin"):
        raise CorporateActionError("Chỉ Issuer/Admin được mở thanh lý", 403, "forbidden")
    proceeds = _parse_raw(proceeds_raw, "proceeds_raw")
    sale = _parse_raw(sale_price_raw or "0", "sale_price_raw", allow_zero=True)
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
    record = Web3.to_checksum_address(property_record or (ga.record_address if ga else "0x" + "00" * 20))
    spv = Web3.to_checksum_address(spv_wallet)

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

    vault = vault_contract()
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
    token = Web3.to_checksum_address(asset.token_address)
    fn = vault.functions.openLiquidation(
        token, record, spv, _to_unix(deadline_dt), int(proceeds)
    )
    ctx = {
        "corporate_action_id": row.id,
        "asset_id": asset.id,
        "proceeds_raw": proceeds,
        "kind": "liquidation",
    }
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
    return _finalize_open_liquidation(db, user, tx_hash, ctx)


def _finalize_open_liquidation(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    row = db.get(CorporateAction, int(ctx["corporate_action_id"]))
    if row is None:
        raise CorporateActionError("Không tìm thấy sự kiện", 404)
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
        raise CorporateActionError("Không tìm thấy đợt thanh lý", 404, "not_found")
    if user.role_label != "investor":
        raise CorporateActionError("Chỉ NĐT được redeem thanh lý", 403, "forbidden")
    amount = _parse_raw(amount_raw, "amount_raw")
    if int(amount) % ASSET_UNIT != 0:
        raise CorporateActionError("amount_raw phải là bội của 1e18", 400, "invalid_amount")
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
        raise CorporateActionError("Không tìm thấy sự kiện", 404)
    amount = str(ctx["amount_raw"])
    pos = _position(db, row.id, ctx.get("holder") or user.address)
    pos.tendered_raw = str(int(pos.tendered_raw or "0") + int(amount))
    try:
        vault = vault_contract()
        receipt = get_web3().eth.get_transaction_receipt(tx_hash)
        redeemed = list(vault.events.Redeemed().process_receipt(receipt))
        if redeemed:
            pos.paid_raw = str(int(pos.paid_raw or "0") + int(redeemed[0]["args"]["paid"]))
            pos.accepted_raw = str(int(pos.accepted_raw or "0") + int(redeemed[0]["args"]["amount"]))
            pos.claimed = True
    except Exception as exc:  # noqa: BLE001
        log.warning("redeem receipt parse failed: %s", exc)
        pos.claimed = True
    db.commit()
    out = serialize_action(row, [pos])
    out["tx_hash"] = tx_hash
    return out


def sweep(db: Session, user: User, action_id: int) -> dict:
    row = db.get(CorporateAction, action_id)
    if row is None or row.kind != "liquidation":
        raise CorporateActionError("Không tìm thấy đợt thanh lý", 404, "not_found")
    if user.role_label not in ("issuer", "admin"):
        raise CorporateActionError("Chỉ Issuer/Admin được sweep", 403, "forbidden")
    asset = _require_asset(db, row.asset_id)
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
        raise CorporateActionError("Không tìm thấy sự kiện", 404)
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
        raise CorporateActionError("Không tìm thấy sự kiện", 404, "not_found")
    if user.role_label not in ("issuer", "admin"):
        raise CorporateActionError("Chỉ Issuer/Admin được gắn hợp đồng mua bán", 403, "forbidden")
    h = (file_sha256 or "").strip().lower()
    if not SHA256_RE.match(h):
        raise CorporateActionError("file_sha256 phải là hex 64 ký tự", 400, "invalid_hash")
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
    """Stop secondary order-book trading for the asset (P2-02 halt), best-effort on chain."""
    from app.services import orderbook as ob

    try:
        # Prefer compliance key for setTradingPaused when settlement is deployed.
        if ob.order_settlement_address():
            try:
                s_contract = ob.settlement_contract()
                token_cs = Web3.to_checksum_address(asset.token_address)
                if not bool(s_contract.functions.tradingPaused(token_cs).call()):
                    send_role_tx(
                        "compliance",
                        None,
                        "setTradingPaused",
                        "OrderSettlement",
                        s_contract.functions.setTradingPaused(token_cs, True),
                        db,
                        note=reason,
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning("chain halt skipped for asset %s: %s", asset.id, exc)
        ob._apply_halt_state(  # noqa: SLF001 — shared halt writer
            db,
            asset=asset,
            halted=True,
            reason=reason,
            actor_label="system",
            actor_user=None,
            tx_hash=tx_hash or None,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("halt_secondary_trading failed for asset %s: %s", asset.id, exc)


def on_property_for_sale(db: Session, asset_id: int, *, tx_hash: str = "", note: str = "") -> bool:
    """SYSTEM: operating → liquidating when PropertyRecord becomes ForSale; halt trading."""
    dossier = _dossier_for_asset(db, asset_id)
    if dossier is None or dossier.state != "operating":
        return False
    reason = (note or "PropertyRecord ForSale — dừng giao dịch thứ cấp, chuyển thanh lý").strip()
    try:
        wf.transition(db, dossier, "liquidating", None, reason=reason, tx_hash=tx_hash)
    except wf.TransitionError as exc:
        log.warning("for-sale transition skipped asset=%s: %s", asset_id, exc)
        return False
    asset = db.get(RealEstate, asset_id)
    if asset is not None:
        halt_secondary_trading(db, asset, reason=reason, tx_hash=tx_hash)
    return True


def close_asset_after_settlement(
    db: Session,
    user: User,
    asset_id: int,
    *,
    reason: str,
) -> dict:
    """Admin confirms liquidating → closed after liquidation settlement (SPV wound down)."""
    if user.role_label != "admin":
        raise CorporateActionError("Chỉ admin được đóng tài sản sau tất toán", 403, "forbidden")
    if not (reason or "").strip():
        raise CorporateActionError("Cần ghi lý do đóng tài sản", 400, "reason_required")
    dossier = _dossier_for_asset(db, asset_id)
    if dossier is None:
        raise CorporateActionError("Không tìm thấy hồ sơ tài sản", 404, "dossier_not_found")
    wf.transition(db, dossier, "closed", user, reason=reason.strip())
    return {"asset_id": asset_id, "state": dossier.state, "reason": reason.strip()}


def _cursor(db: Session, key: str, address: str) -> ChainSyncCursor:
    row = db.query(ChainSyncCursor).filter(ChainSyncCursor.cursor_key == key).one_or_none()
    if row is None or (row.contract_address or "").lower() != address.lower():
        if row is None:
            row = ChainSyncCursor(
                cursor_key=key,
                contract_address=address,
                last_block=-1,
                updated_at=_now(),
            )
            db.add(row)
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
    while lo <= head:
        hi = min(head, lo + LOG_CHUNK - 1)
        for ev_name in (*BUYBACK_EVENTS, *LIQUIDATION_EVENTS):
            try:
                ev_obj = getattr(vault.events, ev_name)()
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
            except Exception as exc:  # noqa: BLE001
                log.debug("event %s chunk %s-%s: %s", ev_name, lo, hi, exc)
        lo = hi + 1

    raw_events.sort(key=lambda item: (item[0], item[1], item[2]))
    for _blk, _txi, _li, ev_name, ev in raw_events:
        args = ev["args"]
        tx_hash = _hx(ev["transactionHash"])
        try:
            if ev_name == "BuybackCreated":
                asset = _asset_by_token(db, args["assetToken"])
                oid = int(args["id"])
                existing = _buyback_row(db, oid)
                if existing is None and asset is not None:
                    row = CorporateAction(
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
                    db.add(row)
                    counts["buybacks"] += 1
                elif existing is not None:
                    existing.onchain_id = oid
                    if existing.status == "pending":
                        existing.status = "funding"
                    counts["buybacks"] += 1
            elif ev_name == "BuybackFunded":
                row = _buyback_row(db, int(args["id"]))
                if row is not None:
                    row.funded_raw = str(int(args["totalFunded"]))
                    if row.status in ("pending", "funding"):
                        row.status = "open"
                    counts["funded"] += 1
            elif ev_name == "Tendered":
                row = _buyback_row(db, int(args["id"]))
                if row is not None:
                    holder = Web3.to_checksum_address(args["holder"])
                    amt = str(int(args["amount"]))
                    pos = _position(db, row.id, holder)
                    # Idempotent-ish: set absolute from chain sum is hard; accumulate once per sync via max
                    if int(pos.tendered_raw or "0") < int(amt):
                        # event is per tender; add delta when event amount looks like this transfer
                        pos.tendered_raw = str(int(pos.tendered_raw or "0") + int(amt))
                    row.total_tendered_raw = str(int(row.total_tendered_raw or "0") + int(amt))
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
                    pos = _position(db, row.id, holder)
                    pos.accepted_raw = str(int(args["accepted"]))
                    pos.paid_raw = str(int(args["paid"]))
                    pos.claimed = True
                    counts["claims"] += 1
            elif ev_name == "LiquidationOpened":
                asset = _asset_by_token(db, args["assetToken"])
                if asset is not None:
                    row = _liq_row(db, asset.id)
                    if row is None:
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
                    if row is not None:
                        holder = Web3.to_checksum_address(args["holder"])
                        pos = _position(db, row.id, holder)
                        pos.accepted_raw = str(int(pos.accepted_raw or "0") + int(args["amount"]))
                        pos.paid_raw = str(int(pos.paid_raw or "0") + int(args["paid"]))
                        pos.claimed = True
                        counts["redeems"] += 1
            elif ev_name == "LiquidationSwept":
                asset = _asset_by_token(db, args["assetToken"])
                if asset is not None:
                    row = _liq_row(db, asset.id)
                    if row is not None:
                        row.status = "swept"
                        counts["sweeps"] += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("sync event %s failed: %s", ev_name, exc)

    cur.last_block = head
    cur.updated_at = _now()
    db.commit()

    # PropertyRecord StatusChanged → ForSale
    for ga in db.query(GovernanceAsset).all():
        try:
            record = contract("PropertyRecord", address=ga.record_address)
            pcur = _cursor(db, f"{PROPERTY_CURSOR_PREFIX}{ga.record_address.lower()}", ga.record_address)
            plo = int(pcur.last_block) + 1
            phead = head
            while plo <= phead:
                phi = min(phead, plo + LOG_CHUNK - 1)
                for ev in record.events.StatusChanged().get_logs(from_block=plo, to_block=phi):
                    current = int(ev["args"]["current"])
                    # ForSale = 1
                    if current == 1:
                        if on_property_for_sale(
                            db,
                            ga.real_estate_id,
                            tx_hash=_hx(ev["transactionHash"]),
                            note=str(ev["args"].get("note") or "ForSale"),
                        ):
                            counts["for_sale"] += 1
                plo = phi + 1
            pcur.last_block = phead
            pcur.updated_at = _now()
        except Exception as exc:  # noqa: BLE001
            log.debug("property sync %s: %s", ga.record_address, exc)
    db.commit()
    return counts


# Wallet finalizers (registered when wallet module loads them via import side-effect in api).
def register_finalizers() -> None:
    from app.services.wallet import finalizer

    @finalizer("corporate_actions.create_buyback")
    def _fb(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_create_buyback(db, user, tx_hash, ctx)

    @finalizer("corporate_actions.fund")
    def _ff(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
        return _finalize_fund(db, user, tx_hash, ctx)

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
