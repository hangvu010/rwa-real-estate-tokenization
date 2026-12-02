import hashlib
import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_usdc, parse_address, parse_positive_int
from app.core.config import get_settings
from app.models.db import (
    AuditSign,
    ChainEvent,
    MarketListing,
    PrimarySaleRow,
    PropertyDocument,
    RealEstate,
    User,
    get_db,
)
from app.services.auth import get_current_user, require_role
from app.services.chain import (
    asset_token,
    contract,
    get_web3,
    load_abi,
    load_deployments,
    send_address_tx,
    send_role_tx,
)
from app.services.documents import (
    ALLOWED_TYPES,
    MAX_UPLOAD_BYTES,
    content_disposition,
    pin_metadata,
    publish_metadata,
    safe_filename,
    verification,
)
from app.services.docx_service import (
    DOCX_MIME_TYPE,
    detect_document_type,
    docx_bytes_to_html,
    generate_legal_deed_docx,
)
from app.services.ipfs import IpfsError, IpfsUnavailable, add_bytes, cat
from app.services.notify import notify
from app.api.signatures import current_deed, document_signatures

router = APIRouter(prefix="/assets", tags=["assets"])


class CreateAsset(BaseModel):
    title: str
    subtype: str = "apartment"
    location: str
    description: str = ""
    symbol: str
    area_m2: float | None = Field(default=None, ge=0)
    legal_status: str = ""
    # Appraised value of the whole property, raw mUSDC (6 decimals). Optional.
    valuation: str | None = None
    # Optional static bundled cover path (/properties/...); defaults by subtype.
    cover_image: str = ""


SUBTYPE_DEFAULT_COVER = {
    "apartment": "/properties/apartment.jpg",
    "land": "/properties/land.jpg",
    "house": "/properties/house.jpg",
    "building": "/properties/building.jpg",
}
COVER_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_COVER_BYTES = 5 * 1024 * 1024
_SAFE_COVER_RE = re.compile(r"^/properties/[a-zA-Z0-9._-]+\.(jpg|jpeg|png|webp)$")


def _sanitize_cover_image(val: str | None) -> str:
    raw = (val or "").strip()
    if not raw:
        return ""
    if not _SAFE_COVER_RE.match(raw):
        raise HTTPException(status_code=400, detail="Đường dẫn ảnh đại diện không hợp lệ")
    return raw


def cover_url_for(row: RealEstate | None) -> str:
    if row is None:
        return "/properties/apartment.jpg"
    cid = getattr(row, "cover_cid", "") or ""
    if cid:
        return f"/assets/{row.id}/cover?v={cid[:12]}"
    img = getattr(row, "cover_image", "") or ""
    if img:
        return img
    return SUBTYPE_DEFAULT_COVER.get((row.subtype or "").lower(), "/properties/apartment.jpg")


class ValuationBody(BaseModel):
    valuation: str  # raw mUSDC (6 decimals) for the whole property


class MintBody(BaseModel):
    to: str
    amount: str  # integer string (wei / raw units)


class TransferBody(BaseModel):
    to: str
    amount: str  # integer string (wei / raw units)


@router.get("/chain/status")
def chain_status():
    deps = load_deployments()
    try:
        w3 = get_web3()
        connected = w3.is_connected()
        block = w3.eth.block_number if connected else None
        chain_id = w3.eth.chain_id if connected else None
    except Exception as exc:
        return {"connected": False, "error": str(exc), "deployments": deps}
    from app.core.config import get_settings

    return {
        "connected": connected,
        "block": block,
        "chainId": chain_id,
        "chain": get_settings().chain,
        "expectedChainId": get_settings().chain_id,
        "rpc": get_settings().anvil_rpc_url,
        "deployments": deps,
    }


def _asset_dict(row: RealEstate) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "subtype": row.subtype,
        "location": row.location,
        "description": row.description,
        "area_m2": row.area_m2,
        "legal_status": row.legal_status or "",
        "metadata_uri": row.metadata_uri,
        "metadata_cid": row.metadata_cid or "",
        "metadata_sha256": row.metadata_sha256 or "",
        "token_address": row.token_address,
        "symbol": row.symbol,
        "create_tx_hash": row.create_tx_hash,
        "status": row.status or ("tokenized" if row.token_address else "draft"),
        "valuation": row.valuation or "",
        "cover_cid": getattr(row, "cover_cid", "") or "",
        "cover_url": cover_url_for(row),
        "issuer_id": row.issuer_id,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


@router.get("/public")
def list_public_assets(db: Session = Depends(get_db)):
    """Public read-only catalog of tokenized properties for the landing page (no PII, no drafts)."""
    rows = (
        db.query(RealEstate)
        .filter(RealEstate.token_address.isnot(None))
        .order_by(RealEstate.id.desc())
        .all()
    )
    sales_by_asset = {s.real_estate_id: s for s in db.query(PrimarySaleRow).all()}
    sale_contract = None
    try:
        sale_contract = contract("PrimarySale")
    except Exception:
        sale_contract = None

    out = []
    for row in rows:
        total_supply = "0"
        val_per_token = "0"
        valuation = row.valuation or ""
        paused = False
        foreign_cap_bps = 3000
        foreign_share_bps = 0
        holder_count = 0
        max_holders = 50
        lockup_seconds = 0

        try:
            token = asset_token(row.token_address)
            total_supply = str(int(token.functions.totalSupply().call()))
            val_onchain = int(token.functions.valuation().call())
            if val_onchain > 0:
                valuation = str(val_onchain)
            val_per_token = str(int(token.functions.valuationPerToken().call()))
            paused = bool(token.functions.paused().call())
            foreign_cap_bps = int(token.functions.foreignCapBps().call())
            foreign_held = int(token.functions.foreignHeld().call())
            sup_int = int(total_supply)
            foreign_share_bps = (foreign_held * 10000 // sup_int) if sup_int > 0 else 0
            holder_count = int(token.functions.holderCount().call())
            max_holders = int(token.functions.maxHolders().call())
            lockup_seconds = int(token.functions.lockupPeriod().call())
        except Exception:
            pass

        sale_info = None
        sale_row = sales_by_asset.get(row.id)
        if sale_row is not None:
            s_open = bool(sale_row.open)
            s_price = sale_row.price_per_token
            s_inv = sale_row.inventory
            if sale_contract is not None:
                try:
                    _seller, price, _recv, inv, is_open = sale_contract.functions.sales(
                        Web3.to_checksum_address(row.token_address)
                    ).call()
                    s_open = bool(is_open)
                    s_price = str(price)
                    s_inv = str(inv)
                except Exception:
                    pass
            sale_info = {"open": s_open, "price_per_token": s_price, "inventory": s_inv}

        deed = current_deed(row, db)
        deed_signed = False
        if deed is not None:
            try:
                deed_signed = bool(document_signatures(row, deed, db).get("complete"))
            except Exception:
                deed_signed = False

        out.append(
            {
                "id": row.id,
                "title": row.title,
                "subtype": row.subtype,
                "location": row.location,
                "description": row.description,
                "area_m2": row.area_m2,
                "legal_status": row.legal_status or "",
                "symbol": row.symbol,
                "valuation": valuation,
                "valuation_per_token": val_per_token,
                "total_supply": total_supply,
                "paused": paused,
                "cover_url": cover_url_for(row),
                "sale": sale_info,
                "foreign_cap_bps": foreign_cap_bps,
                "foreign_share_bps": foreign_share_bps,
                "holder_count": holder_count,
                "max_holders": max_holders,
                "lockup_seconds": lockup_seconds,
                "deed_signed": deed_signed,
                "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
            }
        )
    return out


@router.get("")
def list_assets(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Tokenized assets for everyone; a draft only for the issuer who owns it."""
    rows = db.query(RealEstate).order_by(RealEstate.id.desc()).all()
    return [_asset_dict(r) for r in rows if r.token_address or r.issuer_id == user.id]


def _validate_fields(body: CreateAsset) -> str:
    subtype = body.subtype.strip().lower()
    if subtype not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail="Loại tài sản phải là căn hộ, đất hoặc nhà")
    if len(body.legal_status) > 512:
        raise HTTPException(status_code=400, detail="Thông tin pháp lý quá dài")
    if not body.title.strip() or not body.location.strip() or not body.symbol.strip():
        raise HTTPException(status_code=400, detail="Hãy nhập tên, vị trí và mã token")
    if len(body.symbol.strip()) > 16:
        raise HTTPException(status_code=400, detail="Mã token tối đa 16 ký tự")
    return subtype


def _parse_valuation(raw: str | None) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    return parse_positive_int(str(raw), "valuation")


def _set_valuation_onchain(row: RealEstate, value: int, issuer: User, db: Session) -> str:
    token = asset_token(row.token_address)
    tx_hash = send_role_tx(
        role="issuer",
        user_id=issuer.id,
        action="updateValuation",
        contract_name="AssetToken",
        fn=token.functions.updateValuation(value),
        db=db,
    )
    row.valuation = str(value)
    return tx_hash


def _tokenize(row: RealEstate, issuer: User, db: Session) -> dict:
    """Pin metadata (with any draft documents), deploy the AssetToken, then set the valuation."""
    docs = (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id == row.id)
        .order_by(PropertyDocument.id)
        .all()
        if row.id
        else []
    )
    cid, uri, digest = pin_metadata(row, docs)
    factory = contract("AssetFactory")
    before = factory.functions.assetCount().call()
    tx_hash = send_role_tx(
        role="issuer",
        user_id=issuer.id,
        action="createAsset",
        contract_name="AssetFactory",
        fn=factory.functions.createAssetWithHash(row.title[:32], row.symbol, uri, digest),
        db=db,
    )
    after = factory.functions.assetCount().call()
    if after <= before:
        raise HTTPException(status_code=500, detail="Không tạo được token cho tài sản")
    row.token_address = Web3.to_checksum_address(factory.functions.allAssets(after - 1).call())
    row.metadata_uri = uri
    row.metadata_cid = cid
    row.metadata_sha256 = "0x" + digest.hex()
    row.create_tx_hash = tx_hash
    row.status = "tokenized"
    valuation_tx = None
    pending = _parse_valuation(row.valuation)
    if pending:
        valuation_tx = _set_valuation_onchain(row, pending, issuer, db)
    return {"tx_hash": tx_hash, "valuation_tx_hash": valuation_tx}


@router.post("")
def create_asset(
    body: CreateAsset,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    """Create and tokenize in one step (metadata pinned before createAssetWithHash)."""
    subtype = _validate_fields(body)
    valuation = _parse_valuation(body.valuation)
    cover_image = _sanitize_cover_image(body.cover_image)
    row = RealEstate(
        title=body.title,
        subtype=subtype,
        location=body.location,
        description=body.description,
        area_m2=body.area_m2,
        legal_status=body.legal_status,
        symbol=body.symbol,
        issuer_id=issuer.id,
        status="draft",
        valuation=str(valuation) if valuation else "",
        cover_image=cover_image,
    )
    result = _tokenize(row, issuer, db)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "token_address": row.token_address,
        "metadata_uri": row.metadata_uri,
        "metadata_cid": row.metadata_cid,
        "metadata_sha256": row.metadata_sha256,
        "valuation": row.valuation,
        "cover_url": cover_url_for(row),
        **result,
    }


@router.post("/drafts")
def create_draft(
    body: CreateAsset,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    """Off-chain draft: nothing is pinned or signed until the issuer tokenizes it."""
    subtype = _validate_fields(body)
    valuation = _parse_valuation(body.valuation)
    cover_image = _sanitize_cover_image(body.cover_image)
    row = RealEstate(
        title=body.title,
        subtype=subtype,
        location=body.location,
        description=body.description,
        area_m2=body.area_m2,
        legal_status=body.legal_status,
        symbol=body.symbol,
        issuer_id=issuer.id,
        status="draft",
        valuation=str(valuation) if valuation else "",
        cover_image=cover_image,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _asset_dict(row)


def _own_draft(asset_id: int, issuer: User, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if row is None or (row.token_address is None and row.issuer_id != issuer.id):
        raise HTTPException(status_code=404, detail="Không tìm thấy bản nháp")
    if row.issuer_id != issuer.id:
        raise HTTPException(status_code=403, detail="Chỉ nhà phát hành của tài sản mới được thao tác")
    if row.token_address or row.status == "tokenized":
        raise HTTPException(status_code=409, detail="Tài sản đã token hóa trên chain, không còn là bản nháp")
    return row


@router.put("/drafts/{asset_id}")
def update_draft(
    asset_id: int,
    body: CreateAsset,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row = _own_draft(asset_id, issuer, db)
    row.subtype = _validate_fields(body)
    valuation = _parse_valuation(body.valuation)
    row.title = body.title
    row.location = body.location
    row.description = body.description
    row.area_m2 = body.area_m2
    row.legal_status = body.legal_status
    row.symbol = body.symbol
    row.valuation = str(valuation) if valuation else ""
    if body.cover_image is not None:
        row.cover_image = _sanitize_cover_image(body.cover_image)
    db.commit()
    return _asset_dict(row)


@router.post("/{asset_id}/tokenize")
def tokenize_draft(
    asset_id: int,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row = _own_draft(asset_id, issuer, db)
    result = _tokenize(row, issuer, db)
    db.commit()
    return {**_asset_dict(row), **result}


@router.delete("/{asset_id}")
def delete_draft(
    asset_id: int,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    """Delete a draft that never reached the chain. A tokenized asset can never be deleted:
    its token, holders and history live on-chain."""
    row = _own_draft(asset_id, issuer, db)
    if (
        db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == row.id).count()
        or db.query(MarketListing).filter(MarketListing.real_estate_id == row.id).count()
    ):
        raise HTTPException(status_code=409, detail="Tài sản đã có đợt bán hoặc lệnh niêm yết, không thể xóa")
    docs = db.query(PropertyDocument).filter(PropertyDocument.real_estate_id == row.id).all()
    snapshot = {**_asset_dict(row), "documents": [{"filename": d.filename, "cid": d.cid} for d in docs]}
    for doc in docs:
        db.delete(doc)
    db.delete(row)
    db.add(
        AuditSign(
            user_id=issuer.id,
            role_label=issuer.role_label,
            action="deleteDraft",
            contract="off-chain",
            tx_hash="",
            payload=json.dumps(snapshot, ensure_ascii=False, default=str),
        )
    )
    db.commit()
    return {"ok": True, "id": asset_id, "deleted_documents": len(docs)}


@router.get("/{asset_id}")
def asset_detail(
    asset_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from app.api.rules import rule_state

    draft = db.get(RealEstate, asset_id)
    if draft is not None and not draft.token_address:
        if draft.issuer_id != user.id:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài sản hoặc token")
        return {**_asset_dict(draft), "stored_documents": _stored_docs(draft, db), "verification": None,
                "doc_signing": None,
                "rules": None, "chain": None}
    row, token = _token_for_asset(asset_id, db)
    chain_info = _valuation_state(row, token)
    try:
        rules = rule_state(token, user.address)
    except Exception:
        rules = None
    docs = (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id == row.id)
        .order_by(PropertyDocument.id)
        .all()
    )
    try:
        check = verification(row)
    except Exception as exc:
        check = {
            "status": "unavailable",
            "error": str(exc),
            "onchain_uri": row.metadata_uri,
            "onchain_sha256": row.metadata_sha256,
            "metadata_cid": row.metadata_cid,
            "computed_sha256": None,
            "metadata": None,
            "documents": [],
        }
    db.commit()  # valuation cache refreshed from the chain
    stored = [{**_doc_dict(doc), "signatures": document_signatures(row, doc, db)} for doc in docs]
    deed = current_deed(row, db)
    deed_sigs = next((d["signatures"] for d in stored if deed is not None and d["id"] == deed.id), None)
    return {
        **_asset_dict(row),
        "stored_documents": stored,
        "doc_signing": {
            "gate": get_settings().doc_signing_gate,
            "deed_id": deed.id if deed else None,
            "deed_cid": deed.cid if deed else None,
            "deed_signed": bool(deed_sigs and deed_sigs["complete"]),
            "registry": (deed_sigs or {}).get("registry"),
        },
        "verification": check,
        "rules": rules,
        "chain": chain_info,
    }


def _doc_dict(doc: PropertyDocument) -> dict:
    return {
        "id": doc.id,
        "filename": doc.filename,
        "cid": doc.cid,
        "sha256": doc.sha256,
        "content_type": doc.content_type,
        "size_bytes": doc.size_bytes,
        "doc_type": doc.doc_type or "supporting",
    }


def _stored_docs(row: RealEstate, db: Session) -> list[dict]:
    docs = (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id == row.id)
        .order_by(PropertyDocument.id)
        .all()
    )
    return [_doc_dict(d) for d in docs]


def _valuation_state(row: RealEstate, token) -> dict | None:
    """On-chain valuation; refreshes the DB cache when the chain differs."""
    try:
        value = int(token.functions.valuation().call())
        updated = int(token.functions.valuationUpdatedAt().call())
        per_token = int(token.functions.valuationPerToken().call())
        supply = int(token.functions.totalSupply().call())
    except Exception:
        return None
    cached = str(value) if value else ""
    if (row.valuation or "") != cached:
        row.valuation = cached
    return {
        "valuation": str(value),
        "valuation_updated_at": updated,
        "valuation_per_token": str(per_token),
        "total_supply": str(supply),
    }


@router.post("/{asset_id}/valuation")
def update_valuation(
    asset_id: int,
    body: ValuationBody,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row, token = _token_for_asset(asset_id, db)
    if row.issuer_id != issuer.id:
        raise HTTPException(status_code=403, detail="Chỉ nhà phát hành của tài sản mới được cập nhật định giá")
    value = parse_positive_int(body.valuation, "valuation")
    old = int(token.functions.valuation().call())
    tx_hash = _set_valuation_onchain(row, value, issuer, db)
    db.commit()
    # Tell current holders (best effort: only lab accounts are known here).
    for user in db.query(User).all():
        if user.id == issuer.id:
            continue
        try:
            bal = int(token.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
        except Exception:
            continue
        if bal > 0:
            notify(
                db,
                user.id,
                "asset",
                f"Định giá mới cho {row.symbol}",
                f"«{row.title}» được định giá lại: {fmt_usdc(old) if old else 'chưa định giá'} → {fmt_usdc(value)}.",
                tx_hash=tx_hash,
                link=f"/dashboard/assets/{row.id}",
            )
    return {"id": row.id, "old_valuation": str(old), "valuation": str(value), "tx_hash": tx_hash}


@router.get("/{asset_id}/valuations")
def valuation_history(asset_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """ValuationUpdated events of the token, newest first (the chain is the history)."""
    row, token = _token_for_asset(asset_id, db)
    w3 = get_web3()
    logs = token.events.ValuationUpdated().get_logs(from_block=0, to_block="latest")
    out = []
    for ev in logs:
        block = w3.eth.get_block(ev["blockNumber"])
        out.append(
            {
                "old_valuation": str(ev["args"]["oldValuation"]),
                "valuation": str(ev["args"]["newValuation"]),
                "issuer": ev["args"]["issuer"],
                "block": ev["blockNumber"],
                "timestamp": int(block["timestamp"]),
                "tx_hash": "0x" + ev["transactionHash"].hex().removeprefix("0x"),
            }
        )
    out.reverse()
    return out


def _unit_price(amount_str: str | None, cost_str: str | None, fallback: str | None = None) -> str:
    if fallback and fallback != "0":
        return str(fallback)
    try:
        amt = int(amount_str or "0")
        cost = int(cost_str or "0")
        if amt > 0 and cost >= 0:
            return str((cost * 10**18) // amt)
    except Exception:
        pass
    return "0"


@router.get("/{asset_id}/trades")
def asset_trades(
    asset_id: int,
    limit: int = 100,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Primary Sale and Secondary Marketplace trade history for one tokenized property.

    Auto-indexes fresh on-chain logs incrementally on read and returns anonymized
    wallet addresses only (no display names or personal data).
    """
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài sản hoặc token")

    capped = max(1, min(limit, 500))
    try:
        from app.services.aml.indexer import index_from_chain

        index_from_chain(db)
    except Exception:
        pass

    token_lower = row.token_address.lower()
    sale_row = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == row.id).first()
    primary_seller = sale_row.seller_address if sale_row else None

    # Resolve Marketplace listing_id -> (seller_address, listed_price) for this asset
    asset_listings: dict[int, tuple[str | None, str | None]] = {}
    for lst in db.query(MarketListing).filter(MarketListing.real_estate_id == row.id).all():
        asset_listings[int(lst.chain_id)] = (lst.seller_address, lst.price_per_token)
    listed_events = (
        db.query(ChainEvent)
        .filter(ChainEvent.event_name == "Listed")
        .all()
    )
    for ev in listed_events:
        if ev.listing_id is None:
            continue
        matches_asset = ev.real_estate_id == row.id or (
            ev.token_address and ev.token_address.lower() == token_lower
        )
        if matches_asset and int(ev.listing_id) not in asset_listings:
            asset_listings[int(ev.listing_id)] = (ev.from_addr, ev.price_per_token)

    trades: list[dict] = []

    primary_events = (
        db.query(ChainEvent)
        .filter(ChainEvent.event_name == "PrimaryPurchased")
        .all()
    )
    for ev in primary_events:
        matches = ev.real_estate_id == row.id or (
            ev.token_address and ev.token_address.lower() == token_lower
        )
        if not matches:
            continue
        trades.append(
            {
                "id": ev.id,
                "tx_hash": ev.tx_hash,
                "log_index": ev.log_index,
                "kind": "primary",
                "block_number": ev.block_number,
                "timestamp": ev.block_timestamp,
                "amount": ev.amount or "0",
                "cost": ev.cost or "0",
                "price_per_token": _unit_price(ev.amount, ev.cost, ev.price_per_token),
                "buyer": ev.to_addr or "",
                "seller": primary_seller or ev.from_addr or "",
                "listing_id": None,
            }
        )

    if asset_listings:
        market_events = (
            db.query(ChainEvent)
            .filter(
                ChainEvent.event_name == "MarketPurchased",
                ChainEvent.listing_id.in_(list(asset_listings.keys())),
            )
            .all()
        )
        for ev in market_events:
            lid = int(ev.listing_id) if ev.listing_id is not None else None
            seller, listed_price = asset_listings.get(lid, (None, None)) if lid is not None else (None, None)
            trades.append(
                {
                    "id": ev.id,
                    "tx_hash": ev.tx_hash,
                    "log_index": ev.log_index,
                    "kind": "market",
                    "block_number": ev.block_number,
                    "timestamp": ev.block_timestamp,
                    "amount": ev.amount or "0",
                    "cost": ev.cost or "0",
                    "price_per_token": _unit_price(ev.amount, ev.cost, listed_price),
                    "buyer": ev.to_addr or "",
                    "seller": seller or "",
                    "listing_id": lid,
                }
            )

    trades.sort(key=lambda t: (t["block_number"], t["log_index"]), reverse=True)
    return trades[:capped]


@router.post("/{asset_id}/documents")
async def upload_documents(
    asset_id: int,
    files: list[UploadFile] | None = File(default=None),
    area_m2: float | None = Form(default=None),
    legal_status: str | None = Form(default=None),
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row = _asset_row(asset_id, issuer, db)
    if row.issuer_id != issuer.id:
        raise HTTPException(status_code=403, detail="Chỉ nhà phát hành của tài sản mới được tải hồ sơ")
    uploads = [item for item in (files or []) if item.filename]
    if not uploads and area_m2 is None and legal_status is None:
        raise HTTPException(status_code=400, detail="Hãy chọn tệp hoặc cập nhật diện tích / pháp lý")
    if area_m2 is not None and area_m2 < 0:
        raise HTTPException(status_code=400, detail="Diện tích không được âm")
    if legal_status is not None and len(legal_status) > 512:
        raise HTTPException(status_code=400, detail="Thông tin pháp lý quá dài")

    if area_m2 is not None:
        row.area_m2 = area_m2
    if legal_status is not None:
        row.legal_status = legal_status

    new_rows: list[PropertyDocument] = []
    for upload in uploads:
        data = await upload.read()
        if not data:
            raise HTTPException(status_code=400, detail=f"Tệp rỗng: {upload.filename}")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail=f"Tệp vượt quá 8MB: {upload.filename}")
        filename = safe_filename(upload.filename)
        cid = add_bytes(data, filename)
        new_rows.append(
            PropertyDocument(
                real_estate_id=row.id,
                filename=filename,
                cid=cid,
                sha256=hashlib.sha256(data).hexdigest(),
                content_type=(upload.content_type or "application/octet-stream")[:128],
                size_bytes=len(data),
            )
        )
    for doc in new_rows:
        db.add(doc)
    db.flush()
    docs = (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id == row.id)
        .order_by(PropertyDocument.id)
        .all()
    )
    # A draft only stores the files; they go into the metadata when it is tokenized.
    tx_hash = publish_metadata(row, docs, issuer, db) if row.token_address else None
    db.commit()
    return {
        "id": row.id,
        "metadata_uri": row.metadata_uri,
        "metadata_cid": row.metadata_cid,
        "metadata_sha256": row.metadata_sha256,
        "tx_hash": tx_hash,
        "documents": [
            {"filename": doc.filename, "cid": doc.cid, "sha256": doc.sha256, "size_bytes": doc.size_bytes}
            for doc in docs
        ],
    }


@router.post("/{asset_id}/cover")
async def upload_cover(
    asset_id: int,
    file: UploadFile = File(...),
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    """Upload a property cover image (JPEG/PNG/WebP <= 5MB) and pin it to local IPFS."""
    row = _asset_row(asset_id, issuer, db)
    if row.issuer_id != issuer.id:
        raise HTTPException(status_code=403, detail="Chỉ nhà phát hành của tài sản mới được cập nhật ảnh đại diện")
    mime = (file.content_type or "").split(";")[0].strip().lower()
    if mime not in COVER_MIME_TYPES:
        raise HTTPException(status_code=400, detail="Ảnh đại diện chỉ hỗ trợ định dạng JPG, PNG hoặc WebP")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Tệp ảnh bị rỗng")
    if len(data) > MAX_COVER_BYTES:
        raise HTTPException(status_code=400, detail="Ảnh đại diện tối đa 5MB")
    filename = safe_filename(file.filename or "cover.jpg")
    cid = add_bytes(data, filename)
    row.cover_cid = cid
    row.cover_mime = mime
    db.add(
        AuditSign(
            user_id=issuer.id,
            role_label=issuer.role_label,
            action="uploadCover",
            contract="off-chain",
            tx_hash="",
            payload=json.dumps({"asset_id": row.id, "cid": cid, "size": len(data)}),
        )
    )
    db.commit()
    return {"id": row.id, "cover_cid": cid, "cover_url": cover_url_for(row)}


@router.get("/{asset_id}/cover")
def get_cover(asset_id: int, db: Session = Depends(get_db)):
    """Serve an uploaded property cover image directly from local IPFS (public for <img> tags)."""
    row = db.get(RealEstate, asset_id)
    if not row or not getattr(row, "cover_cid", ""):
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh đại diện")
    data = cat(row.cover_cid)
    return Response(
        content=data,
        media_type=row.cover_mime or "image/jpeg",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/{asset_id}/documents/{cid}")
def download_document(
    asset_id: int,
    cid: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    try:
        row = _asset_row(asset_id, _, db)
        doc = (
            db.query(PropertyDocument)
            .filter(PropertyDocument.real_estate_id == row.id, PropertyDocument.cid == cid)
            .first()
        )
        if doc is None and cid != (row.metadata_cid or ""):
            raise HTTPException(status_code=404, detail="Hồ sơ không thuộc tài sản này")
        data = cat(cid)
        if doc is None:
            media = "application/json"
            filename = f"asset-{row.id}-metadata.json"
        else:
            media = doc.content_type or "application/octet-stream"
            if not media.isascii():
                media = "application/octet-stream"
            filename = doc.filename
        return Response(
            content=data,
            media_type=media,
            headers={"Content-Disposition": content_disposition(filename)},
        )
    except HTTPException:
        raise
    except (IpfsUnavailable, IpfsError):
        raise
    except Exception as exc:
        return JSONResponse(status_code=500, content={"detail": f"Không tải được hồ sơ: {exc}"})


def _asset_row(asset_id: int, user: User, db: Session) -> RealEstate:
    """Tokenized asset, or a draft visible to its own issuer only."""
    row = db.get(RealEstate, asset_id)
    if not row or (not row.token_address and row.issuer_id != user.id):
        raise HTTPException(status_code=404, detail="Không tìm thấy tài sản hoặc token")
    return row


def _network_label() -> str:
    s = get_settings()
    chain_id = s.chain_id
    if s.chain == "besu":
        return f"Hyperledger Besu QBFT riêng (Chain ID: {chain_id or 2026})"
    return f"Local EVM Anvil (Chain ID: {chain_id or 31337})"


@router.post("/{asset_id}/documents/deed")
def generate_deed(
    asset_id: int,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    """Generate the Word legal deed, pin it to the local Kubo node and (if tokenized) publish
    the new metadata hash on-chain, exactly like an uploaded document."""
    row = _asset_row(asset_id, issuer, db)
    if row.issuer_id != issuer.id:
        raise HTTPException(status_code=403, detail="Chỉ nhà phát hành của tài sản mới được lập hồ sơ")
    value = int(row.valuation) if row.valuation else 0
    supply = 0
    if row.token_address:
        try:
            supply = int(asset_token(row.token_address).functions.totalSupply().call())
        except Exception:
            supply = 0
    data = generate_legal_deed_docx(
        {
            "name": row.title,
            "symbol": row.symbol,
            "address_text": row.location,
            "area_m2": row.area_m2 or 0,
            "property_kind": row.subtype,
            "description": row.description,
            "valuation": value / 10**6,
            "total_shares": supply / 10**18,
            "doc_cid": row.metadata_cid or "Chưa ghim metadata (bản nháp)",
            "metadata_sha256": row.metadata_sha256,
            "token_address": row.token_address or "Chưa phát hành (bản nháp)",
            "issuer_name": issuer.display_name,
            "issuer_address": issuer.address,
            "legal_status": row.legal_status,
            "network_label": _network_label(),
            "created_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        }
    )
    filename = safe_filename(f"Ho_so_phap_ly_{row.symbol}_{datetime.utcnow():%Y%m%d%H%M%S}.docx")
    cid = add_bytes(data, filename)
    doc = PropertyDocument(
        real_estate_id=row.id,
        filename=filename,
        cid=cid,
        sha256=hashlib.sha256(data).hexdigest(),
        content_type=DOCX_MIME_TYPE,
        size_bytes=len(data),
        doc_type="legal_deed",
    )
    db.add(doc)
    db.flush()
    tx_hash = None
    if row.token_address:
        docs = (
            db.query(PropertyDocument)
            .filter(PropertyDocument.real_estate_id == row.id)
            .order_by(PropertyDocument.id)
            .all()
        )
        tx_hash = publish_metadata(row, docs, issuer, db)
    db.commit()
    return {"document": _doc_dict(doc), "tx_hash": tx_hash, "metadata_sha256": row.metadata_sha256}


@router.get("/{asset_id}/documents/{cid}/preview")
def preview_document(
    asset_id: int,
    cid: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """A4 viewer data: .docx rendered to escaped HTML, plus an integrity check of the IPFS bytes
    against the sha256 recorded when the file was pinned (and listed in the on-chain metadata)."""
    row = _asset_row(asset_id, user, db)
    doc = (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id == row.id, PropertyDocument.cid == cid)
        .first()
    )
    if doc is None:
        raise HTTPException(status_code=404, detail="Hồ sơ không thuộc tài sản này")
    data = cat(cid)
    computed = hashlib.sha256(data).hexdigest()
    detected = detect_document_type(data)
    out = {
        "asset_id": row.id,
        "title": row.title,
        "symbol": row.symbol,
        "filename": doc.filename,
        "cid": cid,
        "content_type": doc.content_type,
        "size_bytes": len(data),
        "sha256_recorded": doc.sha256,
        "sha256_computed": computed,
        "integrity": "verified" if computed == doc.sha256 else "mismatch",
        "format": detected["format"],
        "html": None,
        "paragraph_count": 0,
        "table_count": 0,
        "doc_type": doc.doc_type or "supporting",
        "signatures": document_signatures(row, doc, db) if row.token_address else None,
    }
    if detected["format"] == "docx":
        try:
            parsed = docx_bytes_to_html(data)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=422, detail=f"Không đọc được tệp Word: {exc}") from exc
        out.update(
            html=parsed["html"],
            paragraph_count=parsed["paragraph_count"],
            table_count=parsed["table_count"],
        )
    return out


def _token_for_asset(asset_id: int, db: Session):
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài sản hoặc token")
    w3 = get_web3()
    token = w3.eth.contract(
        address=Web3.to_checksum_address(row.token_address),
        abi=load_abi("AssetToken"),
    )
    return row, token


@router.get("/{asset_id}/balance/{address}")
def read_balance(asset_id: int, address: str, db: Session = Depends(get_db)):
    """balanceOf qua RPC env (Anvil tuần 1; sau có thể trỏ Besu)."""
    row, token = _token_for_asset(asset_id, db)
    addr = Web3.to_checksum_address(address)
    bal = token.functions.balanceOf(addr).call()
    free = token.functions.transferableBalanceOf(addr).call()
    return {
        "token_address": row.token_address,
        "address": address,
        "balance": str(bal),
        "transferable": str(free),
    }


@router.post("/{asset_id}/mint")
def mint_tokens(
    asset_id: int,
    body: MintBody,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row, token = _token_for_asset(asset_id, db)
    to = parse_address(body.to)
    amount = parse_positive_int(body.amount, "amount")
    tx_hash = send_role_tx(
        role="issuer",
        user_id=issuer.id,
        action="mint",
        contract_name="AssetToken",
        fn=token.functions.mint(to, amount),
        db=db,
    )
    return {"token_address": row.token_address, "to": to, "amount": str(amount), "tx_hash": tx_hash}


@router.post("/{asset_id}/transfer")
def transfer_tokens(
    asset_id: int,
    body: TransferBody,
    user: User = Depends(require_role("issuer", "investor")),
    db: Session = Depends(get_db),
):
    """Server-side transfer bằng lab key của user đang đăng nhập (cần KYC on-chain)."""
    row, token = _token_for_asset(asset_id, db)
    to = parse_address(body.to)
    amount = parse_positive_int(body.amount, "amount")
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="transfer",
        contract_name="AssetToken",
        fn=token.functions.transfer(to, amount),
        db=db,
    )
    return {
        "token_address": row.token_address,
        "from": user.address,
        "to": to,
        "amount": str(amount),
        "tx_hash": tx_hash,
    }
