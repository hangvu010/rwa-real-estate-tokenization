import hashlib

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import parse_address, parse_positive_int
from app.models.db import PropertyDocument, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import (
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
from app.services.ipfs import IpfsError, IpfsUnavailable, add_bytes, cat

router = APIRouter(prefix="/assets", tags=["assets"])


class CreateAsset(BaseModel):
    title: str
    subtype: str = "apartment"
    location: str
    description: str = ""
    symbol: str
    area_m2: float | None = Field(default=None, ge=0)
    legal_status: str = ""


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
    }


@router.get("")
def list_assets(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.query(RealEstate).order_by(RealEstate.id.desc()).all()
    return [_asset_dict(r) for r in rows]


@router.post("")
def create_asset(
    body: CreateAsset,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    subtype = body.subtype.strip().lower()
    if subtype not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail="Loại tài sản phải là căn hộ, đất hoặc nhà")
    if len(body.legal_status) > 512:
        raise HTTPException(status_code=400, detail="Thông tin pháp lý quá dài")

    # Pin metadata before the token exists so createAssetWithHash can store the sha256.
    draft = RealEstate(
        title=body.title,
        subtype=subtype,
        location=body.location,
        description=body.description,
        area_m2=body.area_m2,
        legal_status=body.legal_status,
        symbol=body.symbol,
        issuer_id=issuer.id,
    )
    cid, uri, digest = pin_metadata(draft, [])
    factory = contract("AssetFactory")
    name = body.title[:32]

    before = factory.functions.assetCount().call()

    tx_hash = send_role_tx(
        role="issuer",
        user_id=issuer.id,
        action="createAsset",
        contract_name="AssetFactory",
        fn=factory.functions.createAssetWithHash(name, body.symbol, uri, digest),
        db=db,
    )

    # Resolve created token address
    after = factory.functions.assetCount().call()
    if after <= before:
        raise HTTPException(status_code=500, detail="Không tạo được token cho tài sản")
    token_addr = factory.functions.allAssets(after - 1).call()

    row = RealEstate(
        title=body.title,
        subtype=subtype,
        location=body.location,
        description=body.description,
        area_m2=body.area_m2,
        legal_status=body.legal_status,
        metadata_uri=uri,
        metadata_cid=cid,
        metadata_sha256="0x" + digest.hex(),
        token_address=Web3.to_checksum_address(token_addr),
        symbol=body.symbol,
        issuer_id=issuer.id,
        create_tx_hash=tx_hash,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "token_address": row.token_address,
        "metadata_uri": row.metadata_uri,
        "metadata_cid": row.metadata_cid,
        "metadata_sha256": row.metadata_sha256,
        "tx_hash": tx_hash,
    }


@router.get("/{asset_id}")
def asset_detail(
    asset_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from app.api.rules import rule_state

    row, token = _token_for_asset(asset_id, db)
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
    return {
        **_asset_dict(row),
        "stored_documents": [
            {
                "id": doc.id,
                "filename": doc.filename,
                "cid": doc.cid,
                "sha256": doc.sha256,
                "content_type": doc.content_type,
                "size_bytes": doc.size_bytes,
            }
            for doc in docs
        ],
        "verification": check,
        "rules": rules,
    }


@router.post("/{asset_id}/documents")
async def upload_documents(
    asset_id: int,
    files: list[UploadFile] | None = File(default=None),
    area_m2: float | None = Form(default=None),
    legal_status: str | None = Form(default=None),
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row, _token = _token_for_asset(asset_id, db)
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
    tx_hash = publish_metadata(row, docs, issuer, db)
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


@router.get("/{asset_id}/documents/{cid}")
def download_document(
    asset_id: int,
    cid: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    try:
        row, _token = _token_for_asset(asset_id, db)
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
