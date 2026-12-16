"""OCR endpoints: POST /kyc/ocr (prefill) and POST /assets/{id}/documents/ocr."""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.i18n import tr
from app.models.db import KycApplication, OcrExtraction, PropertyDocument, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.ocr.engine import OcrUnavailable, ocr_available
from app.services.ocr.pipeline import extraction_payload, persist_extraction, read_cccd_pair, read_legal
from app.services.crypto import decrypt_pii

router = APIRouter(tags=["ocr"])


def _owner_name(asset: RealEstate, db: Session) -> str | None:
    issuer = db.get(User, asset.issuer_id)
    if not issuer:
        return None
    kyc = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == issuer.id, KycApplication.status == "approved")
        .order_by(KycApplication.id.desc())
        .first()
    )
    return (kyc.full_name if kyc else None) or issuer.full_name or issuer.display_name


def _read_upload(file: UploadFile | None) -> tuple[bytes, str, str]:
    if file is None:
        return b"", "", ""
    data = file.file.read()
    return data, file.filename or "", file.content_type or ""


@router.get("/kyc/ocr/status")
def ocr_status(_: User = Depends(get_current_user)):
    from app.services.ocr.engine import mrz_tesseract_lang
    from app.services.ocr.vietocr_engine import vietocr_available, vietocr_unavailable_reason

    return {
        "available": ocr_available(),
        "engine": "tesseract-vie",
        "qr": True,
        "qr_backend": "opencv",
        "mrz_lang": mrz_tesseract_lang(),
        "vietocr": vietocr_available(),
        "vietocr_reason": None if vietocr_available() else vietocr_unavailable_reason(),
    }


@router.post("/kyc/ocr")
def ocr_kyc_prefill(
    front: UploadFile = File(...),
    back: UploadFile | None = File(default=None),
    keep_image: bool = Form(default=False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """OCR CCCD front (+ optional MRZ back). Prefills fields; does not approve KYC.

    CCCD images are not sent to IPFS or the chain. By default they are discarded after
    extraction; only SHA-256 and (encrypted) fields are stored.
    """
    front_bytes, _, _ = _read_upload(front)
    back_bytes, _, _ = _read_upload(back) if back is not None else (b"", "", "")
    if not front_bytes:
        raise HTTPException(
            status_code=400,
            detail=tr("Hãy chọn ảnh mặt trước CCCD.", "Please select the front image of your ID card."),
        )
    if len(front_bytes) > 12 * 1024 * 1024 or (back_bytes and len(back_bytes) > 12 * 1024 * 1024):
        raise HTTPException(
            status_code=400,
            detail=tr("Ảnh CCCD tối đa 12 MB mỗi mặt.", "Each ID card image must be 12 MB or smaller."),
        )
    try:
        result = read_cccd_pair(front_bytes, back_bytes or None)
    except OcrUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=tr(f"Không thể đọc ảnh CCCD: {exc}", f"Could not read the ID card image: {exc}"),
        ) from exc
    row = persist_extraction(
        db,
        result,
        user_id=user.id,
        keep_image=bool(keep_image),
        front=front_bytes if keep_image else None,
        back=back_bytes if keep_image else None,
    )
    payload = extraction_payload(row, reveal=True)  # the applicant already holds the card
    payload["message"] = tr(
        "Kết quả quét chỉ mang tính gợi ý. Vui lòng kiểm tra lại thông tin trước khi nộp hồ sơ; bộ phận Tuân thủ sẽ xem xét và phê duyệt.",
        "Scan results are suggestions only. Please review all fields before submitting; Compliance makes the final decision.",
    )
    return payload


@router.get("/kyc/ocr/{extraction_id}")
def get_kyc_ocr(
    extraction_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(OcrExtraction, extraction_id)
    if not row or row.kind != "cccd":
        raise HTTPException(
            status_code=404,
            detail=tr("Không tìm thấy kết quả quét hồ sơ.", "Document scan result not found."),
        )
    reveal = user.role_label == "compliance" or row.user_id == user.id
    if not reveal and user.role_label not in {"compliance", "admin"}:
        raise HTTPException(
            status_code=403,
            detail=tr("Bạn không có quyền xem kết quả quét này.", "You do not have permission to view this scan result."),
        )
    if user.role_label == "compliance" and reveal and row.user_id != user.id:
        # Audit a compliance peek the same way as revealCccd
        from app.models.db import AuditSign

        db.add(
            AuditSign(
                user_id=user.id,
                role_label=user.role_label,
                action="revealOcrCccd",
                contract="off-chain",
                tx_hash="",
                payload=f"ocr_id={row.id} user_id={row.user_id}",
            )
        )
        db.commit()
    return extraction_payload(row, reveal=reveal)


@router.post("/assets/{asset_id}/documents/ocr")
def ocr_asset_document(
    asset_id: int,
    file: UploadFile | None = File(default=None),
    document_id: int | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """OCR a scanned legal document (image/PDF) or extract text from an existing .docx."""
    if user.role_label not in {"issuer", "compliance", "admin"}:
        raise HTTPException(
            status_code=403,
            detail=tr(
                "Chỉ Nhà phát hành hoặc bộ phận Tuân thủ mới được quét hồ sơ pháp lý.",
                "Only the Issuer or Compliance team can scan legal documents.",
            ),
        )
    asset = db.get(RealEstate, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản.", "Asset not found."))
    filename, content_type, data, doc_row = "", "", b"", None
    if document_id:
        doc_row = db.get(PropertyDocument, document_id)
        if not doc_row or doc_row.real_estate_id != asset.id:
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy tệp hồ sơ.", "Document file not found."))
        from app.services.ipfs import cat

        try:
            data = cat(doc_row.cid)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=502,
                detail=tr(
                    f"Không thể tải tệp từ kho lưu trữ hồ sơ: {exc}",
                    f"Could not retrieve the file from document storage: {exc}",
                ),
            ) from exc
        filename, content_type = doc_row.filename, doc_row.content_type
    else:
        data, filename, content_type = _read_upload(file)
        if not data:
            raise HTTPException(
                status_code=400,
                detail=tr(
                    "Vui lòng tải lên tệp .docx, PDF hoặc ảnh, hoặc chọn một hồ sơ đã lưu.",
                    "Please upload a .docx, PDF, or image file, or choose an existing document.",
                ),
            )
    try:
        result = read_legal(
            data,
            filename=filename,
            content_type=content_type,
            asset=asset,
            owner_name=_owner_name(asset, db),
        )
    except OcrUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=tr(f"Không thể đọc nội dung hồ sơ: {exc}", f"Could not read the document: {exc}"),
        ) from exc
    row = persist_extraction(db, result, user_id=user.id, asset_id=asset.id, doc_id=doc_row.id if doc_row else None)
    payload = extraction_payload(row, reveal=True)
    payload["message"] = tr(
        "Kết quả quét chỉ gợi ý và đánh dấu sai lệch. Bộ phận Tuân thủ quyết định khi ký xác nhận thẩm định.",
        "Scan results only highlight suggestions and discrepancies. Compliance makes the final decision upon signing.",
    )
    payload["asset"] = {
        "id": asset.id,
        "title": asset.title,
        "location": asset.location,
        "area_m2": asset.area_m2,
        "legal_status": asset.legal_status,
        "metadata_sha256": asset.metadata_sha256,
    }
    return payload


@router.get("/assets/{asset_id}/documents/ocr")
def list_asset_ocr(
    asset_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    asset = db.get(RealEstate, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản.", "Asset not found."))
    rows = (
        db.query(OcrExtraction)
        .filter(OcrExtraction.real_estate_id == asset_id, OcrExtraction.kind == "legal")
        .order_by(OcrExtraction.id.desc())
        .limit(20)
        .all()
    )
    return [extraction_payload(r, reveal=True) for r in rows]
