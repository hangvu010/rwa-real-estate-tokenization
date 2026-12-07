"""EIP-712 signatures on legal documents (DocumentRegistry).

- Issuer attests a document of its own asset, Compliance countersigns the same bytes.
- An investor signs a PurchaseAck (has read the deed, amount, price) before a primary buy.

Lab mode: the server signs with the lab key of the logged-in wallet (same keys that already
sign every transaction). A browser wallet may instead send its own `signature` for the typed
data from the GET endpoint; the server verifies it the same way. Every signature is verified
off-chain first, then submitted to DocumentRegistry, which verifies it again on-chain.
"""

from __future__ import annotations

import hashlib
import json
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, parse_positive_int
from app.core.config import get_settings
from app.models.db import DocumentSignature, PropertyDocument, RealEstate, User, get_db
from app.services import eip712
from app.services.auth import get_current_user
from app.services import wallet
from app.services.chain import ChainError, contract, key_for_address, relay_tx, send_address_tx
from app.services.ipfs import IpfsError, IpfsUnavailable, cat
from app.services.notify import notify

router = APIRouter(tags=["signatures"])

PURPOSE_LABELS = {
    eip712.PURPOSE_ISSUER: "Issuer xác nhận hồ sơ",
    eip712.PURPOSE_COMPLIANCE: "Compliance thẩm định",
    eip712.PURPOSE_ACK: "Nhà đầu tư xác nhận đã đọc hồ sơ",
}


class SignBody(BaseModel):
    purpose: str
    # Browser wallet: the signature over the typed data from GET .../typed-data, plus its deadline.
    signature: str | None = None
    deadline: int | None = None


class AckBody(BaseModel):
    amount: str
    signature: str | None = None
    deadline: int | None = None


# ------------------------------------------------------------------ lookups


def _asset(asset_id: int, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail="Chỉ ký được hồ sơ của tài sản đã token hóa")
    return row


def _document(row: RealEstate, cid: str, db: Session) -> PropertyDocument:
    doc = (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id == row.id, PropertyDocument.cid == cid)
        .first()
    )
    if doc is None:
        raise HTTPException(status_code=404, detail="Hồ sơ không thuộc tài sản này")
    return doc


def current_deed(row: RealEstate, db: Session) -> PropertyDocument | None:
    """Newest generated legal deed of the asset (the one a sale and a purchase refer to)."""
    return (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id == row.id, PropertyDocument.doc_type == "legal_deed")
        .order_by(PropertyDocument.id.desc())
        .first()
    )


def _hash0x(doc: PropertyDocument) -> str:
    return "0x" + doc.sha256.lower().removeprefix("0x")


def _check_role(purpose: str, row: RealEstate, user: User) -> None:
    if purpose == eip712.PURPOSE_ISSUER:
        if user.role_label != "issuer" or row.issuer_id != user.id:
            raise HTTPException(status_code=403, detail="Chỉ nhà phát hành của tài sản mới ký xác nhận hồ sơ")
    elif purpose == eip712.PURPOSE_COMPLIANCE:
        if user.role_label != "compliance":
            raise HTTPException(status_code=403, detail="Chỉ bộ phận tuân thủ mới ký thẩm định hồ sơ")
    else:
        raise HTTPException(status_code=400, detail="purpose phải là issuer_attest hoặc compliance_review")


def _ipfs_integrity(doc: PropertyDocument) -> None:
    """Never sign bytes we cannot see: the IPFS file must hash to the recorded SHA-256."""
    try:
        data = cat(doc.cid)
    except (IpfsUnavailable, IpfsError):
        raise
    got = hashlib.sha256(data).hexdigest()
    if got != doc.sha256.lower().removeprefix("0x"):
        raise HTTPException(
            status_code=409,
            detail=f"Tệp trên IPFS có SHA-256 {got[:16]}… khác bản ghi {doc.sha256[:16]}…: không ký tài liệu đã bị sửa",
        )


def _nonce(address: str) -> int:
    return int(eip712.registry_contract().functions.nonces(Web3.to_checksum_address(address)).call())


def onchain_attestation(token_address: str, doc_hash: str, purpose: str) -> dict | None:
    reg = eip712.registry_contract()
    signer, signed_at, _doc_type = reg.functions.attestationOf(
        Web3.to_checksum_address(token_address),
        bytes.fromhex(doc_hash[2:]),
        bytes.fromhex(eip712.tag(eip712.PURPOSE_TAGS[purpose])[2:]),
    ).call()
    if int(signer, 16) == 0:
        return None
    return {"signer": Web3.to_checksum_address(signer), "signed_at": int(signed_at)}


def deed_fully_signed(row: RealEstate, deed: PropertyDocument) -> bool:
    reg = eip712.registry_contract()
    return bool(
        reg.functions.isFullyAttested(
            Web3.to_checksum_address(row.token_address), bytes.fromhex(_hash0x(deed)[2:])
        ).call()
    )


def _sig_dict(sig: DocumentSignature, db: Session) -> dict:
    user = db.get(User, sig.signer_user_id) if sig.signer_user_id else None
    return {
        "id": sig.id,
        "purpose": sig.purpose,
        "purpose_label": PURPOSE_LABELS.get(sig.purpose, sig.purpose),
        "signer_address": sig.signer_address,
        "signer_name": user.display_name if user else None,
        "signer_role": user.role_label if user else None,
        "document_hash": sig.document_hash,
        "cid": sig.cid,
        "digest": sig.digest,
        "signature": sig.signature,
        "nonce": sig.nonce,
        "deadline": sig.deadline,
        "signed_via": sig.signed_via,
        "status": sig.status,
        "tx_hash": sig.tx_hash,
        "amount": sig.amount,
        "created_at": sig.created_at.isoformat() + "Z" if sig.created_at else None,
    }


def document_signatures(row: RealEstate, doc: PropertyDocument, db: Session) -> dict:
    """Signatures of one document: DB rows plus what DocumentRegistry says right now."""
    rows = (
        db.query(DocumentSignature)
        .filter(
            DocumentSignature.document_id == doc.id,
            DocumentSignature.purpose.in_([eip712.PURPOSE_ISSUER, eip712.PURPOSE_COMPLIANCE]),
            DocumentSignature.status.in_(["onchain", "used"]),
        )
        .order_by(DocumentSignature.id)
        .all()
    )
    out = {"items": [_sig_dict(s, db) for s in rows], "issuer": None, "compliance": None, "complete": False,
           "registry": None, "error": None}
    if not row.token_address:
        return out
    try:
        out["registry"] = eip712.registry_contract().address
        out["issuer"] = onchain_attestation(row.token_address, _hash0x(doc), eip712.PURPOSE_ISSUER)
        out["compliance"] = onchain_attestation(row.token_address, _hash0x(doc), eip712.PURPOSE_COMPLIANCE)
        out["complete"] = bool(out["issuer"] and out["compliance"])
    except Exception as exc:  # noqa: BLE001 — a page must still render without the registry
        out["error"] = str(exc)
    return out


# ------------------------------------------------------------------ typed data


def _attestation_typed(row: RealEstate, doc: PropertyDocument, purpose: str, signer: str, deadline: int) -> dict:
    return eip712.attestation_typed_data(
        eip712.domain(),
        asset_token=row.token_address,
        document_hash=_hash0x(doc),
        cid=doc.cid,
        doc_type=doc.doc_type or "supporting",
        purpose=purpose,
        nonce=_nonce(signer),
        deadline=deadline,
    )


def _wallet_signature(body_signature: str | None, body_deadline: int | None) -> tuple[str | None, int | None]:
    """Signature + deadline from the body, else from the X-Wallet-Signature / X-Wallet-Deadline retry."""
    if body_signature:
        return body_signature, body_deadline
    return wallet.submitted_signature()


def _sign_or_verify(typed: dict, user: User, signature: str | None) -> tuple[str, str]:
    if signature:
        via = "wallet"
    else:
        # Only operator keys (issuer / compliance) are on the server, plus the lab investor wallets
        # with LAB_CUSTODIAL_SIGNING. Everyone else signs in the browser wallet (HTTP 409).
        key = key_for_address(user.address)
        if not key:
            wallet.require_typed_signature(typed, user.address)
        signature = eip712.sign(typed, key)
        via = "server" if user.role_label in ("issuer", "compliance", "admin") else "lab"
    try:
        eip712.verify(typed, signature, user.address)
    except eip712.SignatureError as exc:
        raise HTTPException(status_code=400, detail=f"Chữ ký EIP-712 không hợp lệ: {exc}") from exc
    return signature, via


@router.get("/assets/{asset_id}/documents/{cid}/typed-data")
def attestation_typed_data(
    asset_id: int,
    cid: str,
    purpose: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _asset(asset_id, db)
    _check_role(purpose, row, user)
    doc = _document(row, cid, db)
    typed = _attestation_typed(row, doc, purpose, user.address, eip712.default_deadline())
    return {"typed_data": typed, **eip712.parts(typed), "signer": user.address}


@router.post("/assets/{asset_id}/documents/{cid}/sign")
def sign_document(
    asset_id: int,
    cid: str,
    body: SignBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _asset(asset_id, db)
    _check_role(body.purpose, row, user)
    doc = _document(row, cid, db)
    doc_hash = _hash0x(doc)

    if onchain_attestation(row.token_address, doc_hash, body.purpose):
        raise HTTPException(status_code=400, detail="Tài liệu này đã được ký cho vai trò này")
    if body.purpose == eip712.PURPOSE_COMPLIANCE and not onchain_attestation(
        row.token_address, doc_hash, eip712.PURPOSE_ISSUER
    ):
        raise HTTPException(status_code=400, detail="Issuer cần ký xác nhận hồ sơ trước khi Compliance thẩm định")
    _ipfs_integrity(doc)

    w_sig, w_deadline = _wallet_signature(body.signature, body.deadline)
    if w_sig and not w_deadline:
        raise HTTPException(status_code=400, detail="Chữ ký từ ví cần kèm deadline của typed data")
    typed = _attestation_typed(row, doc, body.purpose, user.address, w_deadline or eip712.default_deadline())
    signature, via = _sign_or_verify(typed, user, w_sig)
    digest = eip712.digest_of(typed)

    ocr_hash = None
    if body.purpose == eip712.PURPOSE_COMPLIANCE:
        from app.models.db import OcrExtraction

        ext = (
            db.query(OcrExtraction)
            .filter(
                OcrExtraction.kind == "legal",
                (OcrExtraction.property_document_id == doc.id) | (OcrExtraction.real_estate_id == row.id),
            )
            .order_by(OcrExtraction.id.desc())
            .first()
        )
        if ext and ext.fields_hash:
            ocr_hash = ext.fields_hash
            if ext.status == "pending":
                ext.status = "confirmed"
                ext.confirmed_by = user.id
                ext.confirmed_at = __import__("datetime").datetime.utcnow()
    sig = DocumentSignature(
        real_estate_id=row.id,
        document_id=doc.id,
        signer_user_id=user.id,
        signer_address=Web3.to_checksum_address(user.address),
        purpose=body.purpose,
        document_hash=doc_hash,
        cid=doc.cid,
        digest=digest,
        signature=signature,
        typed_data_json=json.dumps(typed, sort_keys=True),
        nonce=int(typed["message"]["nonce"]),
        deadline=int(typed["message"]["deadline"]),
        signed_via=via,
        status="verified",
        ocr_fields_hash=ocr_hash,
    )
    db.add(sig)
    db.commit()

    reg = eip712.registry_contract()
    action = "attestDocument" if body.purpose == eip712.PURPOSE_ISSUER else "reviewDocument"
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action=action,
        contract_name="DocumentRegistry",
        fn=reg.functions.attest(eip712.tx_args_attestation(typed), bytes.fromhex(signature[2:])),
        db=db,
    )
    sig.status = "onchain"
    sig.tx_hash = tx_hash
    db.commit()

    link = f"/dashboard/assets/{row.id}"
    if body.purpose == eip712.PURPOSE_ISSUER:
        for c in db.query(User).filter(User.role_label == "compliance").all():
            notify(db, c.id, "asset", f"{row.symbol}: hồ sơ chờ thẩm định",
                   f"Issuer đã ký EIP-712 tệp {doc.filename}. Hãy kiểm tra và ký thẩm định.", tx_hash, link)
    else:
        notify(db, row.issuer_id, "asset", f"{row.symbol}: Compliance đã ký thẩm định",
               f"Tệp {doc.filename} đã đủ chữ ký Issuer + Compliance.", tx_hash, link)

    return {
        "signature": _sig_dict(sig, db),
        "typed_data": typed,
        **eip712.parts(typed),
        "tx_hash": tx_hash,
        "signatures": document_signatures(row, doc, db),
    }


@router.get("/assets/{asset_id}/documents/{cid}/signatures")
def list_document_signatures(
    asset_id: int,
    cid: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _asset(asset_id, db)
    doc = _document(row, cid, db)
    return document_signatures(row, doc, db)


@router.get("/documents/pending-review")
def pending_review(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Compliance inbox: documents the issuer has signed that compliance has not countersigned."""
    if user.role_label != "compliance":
        raise HTTPException(status_code=403, detail="Chỉ bộ phận tuân thủ xem được hồ sơ chờ thẩm định")
    issuer_rows = (
        db.query(DocumentSignature)
        .filter(DocumentSignature.purpose == eip712.PURPOSE_ISSUER, DocumentSignature.status == "onchain")
        .order_by(DocumentSignature.id.desc())
        .all()
    )
    reviewed = {
        r.document_id
        for r in db.query(DocumentSignature)
        .filter(DocumentSignature.purpose == eip712.PURPOSE_COMPLIANCE, DocumentSignature.status == "onchain")
        .all()
    }
    out = []
    for sig in issuer_rows:
        if sig.document_id in reviewed:
            continue
        doc = db.get(PropertyDocument, sig.document_id) if sig.document_id else None
        row = db.get(RealEstate, sig.real_estate_id)
        if doc is None or row is None:
            continue
        out.append(
            {
                "asset_id": row.id,
                "title": row.title,
                "symbol": row.symbol,
                "document_id": doc.id,
                "filename": doc.filename,
                "cid": doc.cid,
                "doc_type": doc.doc_type,
                "issuer_signed_at": sig.created_at.isoformat() + "Z" if sig.created_at else None,
                "issuer_tx_hash": sig.tx_hash,
            }
        )
    return out


# ------------------------------------------------------------------ purchase acknowledgement


def _sale_terms(row: RealEstate) -> tuple[int, bool]:
    sale = contract("PrimarySale")
    _seller, price, _receiver, _inventory, is_open = sale.functions.sales(
        Web3.to_checksum_address(row.token_address)
    ).call()
    return int(price), bool(is_open)


def _signed_deed_or_400(row: RealEstate, db: Session) -> PropertyDocument:
    deed = current_deed(row, db)
    if deed is None or not deed_fully_signed(row, deed):
        raise HTTPException(
            status_code=400,
            detail="Hồ sơ pháp lý (.docx) của tài sản chưa có đủ chữ ký EIP-712 của Issuer và Compliance",
        )
    return deed


def _ack_typed(row: RealEstate, deed: PropertyDocument, amount: int, price: int, signer: str, deadline: int) -> dict:
    return eip712.ack_typed_data(
        eip712.domain(),
        asset_token=row.token_address,
        document_hash=_hash0x(deed),
        cid=deed.cid,
        amount=amount,
        price_per_token=price,
        nonce=_nonce(signer),
        deadline=deadline,
    )


@router.get("/sales/{asset_id}/ack-typed-data")
def ack_typed_data(
    asset_id: int,
    amount: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _asset(asset_id, db)
    value = parse_positive_int(amount, "amount")
    price, is_open = _sale_terms(row)
    if not is_open:
        raise HTTPException(status_code=400, detail="Đợt bán đã đóng")
    deed = _signed_deed_or_400(row, db)
    typed = _ack_typed(row, deed, value, price, user.address, eip712.default_deadline())
    return {
        "typed_data": typed,
        **eip712.parts(typed),
        "signer": user.address,
        "deed": {"filename": deed.filename, "cid": deed.cid, "sha256": deed.sha256},
    }


@router.post("/sales/{asset_id}/ack")
def acknowledge_purchase(
    asset_id: int,
    body: AckBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role_label not in ("investor", "issuer"):
        raise HTTPException(status_code=403, detail="Vai trò của bạn không được phép thao tác này")
    row = _asset(asset_id, db)
    amount = parse_positive_int(body.amount, "amount")
    price, is_open = _sale_terms(row)
    if not is_open:
        raise HTTPException(status_code=400, detail="Đợt bán đã đóng")
    deed = _signed_deed_or_400(row, db)
    registry = contract("IdentityRegistry")
    if not registry.functions.isVerified(Web3.to_checksum_address(user.address)).call():
        raise HTTPException(status_code=400, detail="Ví chưa được KYC / whitelist nên chưa thể xác nhận mua")
    w_sig, w_deadline = _wallet_signature(body.signature, body.deadline)
    if w_sig and not w_deadline:
        raise HTTPException(status_code=400, detail="Chữ ký từ ví cần kèm deadline của typed data")

    typed = _ack_typed(row, deed, amount, price, user.address, w_deadline or eip712.default_deadline())
    signature, via = _sign_or_verify(typed, user, w_sig)
    digest = eip712.digest_of(typed)
    sig = DocumentSignature(
        real_estate_id=row.id,
        document_id=deed.id,
        signer_user_id=user.id,
        signer_address=Web3.to_checksum_address(user.address),
        purpose=eip712.PURPOSE_ACK,
        document_hash=_hash0x(deed),
        cid=deed.cid,
        digest=digest,
        signature=signature,
        typed_data_json=json.dumps(typed, sort_keys=True),
        nonce=int(typed["message"]["nonce"]),
        deadline=int(typed["message"]["deadline"]),
        amount=str(amount),
        price_per_token=str(price),
        signed_via=via,
        status="verified",
    )
    db.add(sig)
    db.commit()
    reg = eip712.registry_contract()
    # DocumentRegistry checks the buyer's EIP-712 signature itself, so the admin wallet only relays
    # (pays gas); it cannot acknowledge for anyone.
    tx_hash = relay_tx(
        role_label=user.role_label,
        user_id=user.id,
        action="acknowledgePurchase",
        contract_name="DocumentRegistry",
        fn=reg.functions.acknowledge(eip712.tx_args_ack(typed), bytes.fromhex(signature[2:])),
        db=db,
    )
    sig.status = "onchain"
    sig.tx_hash = tx_hash
    db.commit()
    return {
        "ack": _sig_dict(sig, db),
        "typed_data": typed,
        **eip712.parts(typed),
        "tx_hash": tx_hash,
        "summary": f"Xác nhận mua {fmt_tokens(amount, row.symbol)} theo hồ sơ {deed.filename}",
    }


def consume_purchase_ack(row: RealEstate, user: User, amount: int, price: int, db: Session) -> DocumentSignature | None:
    """The PurchaseAck a primary buy needs: same buyer, asset, amount, price and the current
    fully signed deed, still before its deadline and recorded on-chain. Raises 400 otherwise.
    Returns None when the gate is switched off (DOC_SIGNING_GATE=false)."""
    if not get_settings().doc_signing_gate:
        return None
    deed = _signed_deed_or_400(row, db)
    now = int(time.time())
    candidates = (
        db.query(DocumentSignature)
        .filter(
            DocumentSignature.real_estate_id == row.id,
            DocumentSignature.signer_user_id == user.id,
            DocumentSignature.purpose == eip712.PURPOSE_ACK,
            DocumentSignature.status == "onchain",
            DocumentSignature.amount == str(amount),
            DocumentSignature.price_per_token == str(price),
            DocumentSignature.document_hash == _hash0x(deed),
        )
        .order_by(DocumentSignature.id.desc())
        .all()
    )
    reg = eip712.registry_contract()
    for sig in candidates:
        if sig.deadline < now:
            continue
        rec = reg.functions.ackOf(bytes.fromhex(sig.digest[2:])).call()
        if Web3.to_checksum_address(rec[0]) == Web3.to_checksum_address(user.address):
            return sig
    raise HTTPException(
        status_code=400,
        detail=(
            "Cần ký xác nhận đã đọc hồ sơ pháp lý (EIP-712 PurchaseAck) với đúng số lượng "
            f"{fmt_tokens(amount, row.symbol)} trước khi thanh toán"
        ),
    )


def require_signed_deed_for_sale(row: RealEstate, db: Session) -> None:
    if not get_settings().doc_signing_gate:
        return
    _signed_deed_or_400(row, db)


__all__ = [
    "router",
    "consume_purchase_ack",
    "require_signed_deed_for_sale",
    "document_signatures",
    "current_deed",
    "ChainError",
]
