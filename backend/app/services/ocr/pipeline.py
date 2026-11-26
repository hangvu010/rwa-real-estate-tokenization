"""Run OCR, extract fields, optionally persist an OcrExtraction row."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.services.crypto import encrypt_pii, mask_tail
from app.services.docx_service import is_docx_bytes
from app.services.ocr.cccd import _conf_from_page, cross_check, extract_front, merge_front_and_mrz, sex_label
from app.services.ocr.docx_text import docx_to_text
from app.services.ocr.engine import OcrUnavailable, ocr_available, ocr_image, ocr_mrz_region, render_pdf_pages
from app.services.ocr.fields_hash import hash_fields
from app.services.ocr.legal import compare_legal, extract_legal
from app.services.ocr.mrz import parse_td1
from app.services.ocr.normalize import collapse


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_pdf(data: bytes, filename: str = "", content_type: str = "") -> bool:
    if data[:5] == b"%PDF-":
        return True
    name = (filename or "").lower()
    return name.endswith(".pdf") or "pdf" in (content_type or "").lower()


def _is_image(data: bytes, filename: str = "", content_type: str = "") -> bool:
    if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:4] == b"RIFF":
        return True
    name = (filename or "").lower()
    return any(name.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp")) or (
        content_type or ""
    ).startswith("image/")


def text_from_upload(data: bytes, *, filename: str = "", content_type: str = "") -> dict:
    """Return {text, source, confidence, engine} from docx (no OCR) or image/PDF (OCR)."""
    if is_docx_bytes(data) or (filename or "").lower().endswith(".docx"):
        text = docx_to_text(data)
        return {"text": text, "source": "docx", "confidence": 100.0, "engine": "docx-xml", "pages": 1}
    if not ocr_available():
        raise OcrUnavailable(
            "Tesseract chưa sẵn sàng (cần tesseract-ocr và tesseract-ocr-vie). "
            "Tệp .docx vẫn đọc trực tiếp, không cần OCR."
        )
    pages_text: list[str] = []
    confs: list[float] = []
    if _is_pdf(data, filename, content_type):
        images = render_pdf_pages(data)
        for img in images:
            page = ocr_image(img, lang="vie+eng", psm=6)
            pages_text.append(page.text)
            confs.append(page.mean_confidence)
    else:
        page = ocr_image(data, lang="vie+eng", psm=6)
        pages_text.append(page.text)
        confs.append(page.mean_confidence)
    text = "\n".join(pages_text)
    return {
        "text": text,
        "source": "ocr",
        "confidence": (sum(confs) / len(confs)) if confs else 0.0,
        "engine": "tesseract-vie",
        "pages": len(pages_text),
    }


def read_cccd_pair(front_bytes: bytes, back_bytes: bytes | None = None) -> dict:
    if not ocr_available():
        raise OcrUnavailable("Tesseract chưa sẵn sàng (cần tesseract-ocr và tesseract-ocr-vie).")
    front_page = ocr_image(front_bytes, lang="vie+eng", psm=6)
    front = extract_front(front_page.text)
    mrz = {"ok": False, "errors": ["mrz_not_provided"], "lines": []}
    mrz_text = ""
    if back_bytes:
        mrz_text = ocr_mrz_region(back_bytes)
        # Also run a full-page pass; merge texts so we don't miss lines
        back_page = ocr_image(back_bytes, lang="eng", psm=6, whitelist="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<\n ")
        mrz_text = mrz_text + "\n" + back_page.text
        mrz = parse_td1(mrz_text)
    warnings = cross_check(front, mrz) if back_bytes else []
    fields = merge_front_and_mrz(front, mrz, front_conf=front_page.mean_confidence, mrz_ok=bool(mrz.get("ok")))
    filled = sum(1 for k in ("id_number", "full_name", "birth_date", "sex", "nationality", "residence") if fields.get(k))
    conf = 0.6 * front_page.mean_confidence + 0.4 * (filled / 6) * 100
    if back_bytes and mrz.get("ok"):
        conf = min(100.0, conf + 8)
    elif back_bytes and not mrz.get("ok"):
        conf = max(0.0, conf - 10)
    fields_hash = hash_fields(fields, kind="cccd")
    return {
        "kind": "cccd",
        "fields": fields,
        "front": front,
        "mrz": {k: v for k, v in mrz.items() if k != "lines"} | {"lines": mrz.get("lines") or []},
        "warnings": warnings,
        "confidence": round(conf, 2),
        "engine": "tesseract-vie",
        "raw_text": front_page.text,
        "mrz_text": mrz_text,
        "fields_hash": fields_hash,
        "image_sha256": sha256_hex(front_bytes),
        "back_image_sha256": sha256_hex(back_bytes) if back_bytes else None,
    }


def read_legal(data: bytes, *, filename: str = "", content_type: str = "", asset=None, owner_name: str | None = None) -> dict:
    got = text_from_upload(data, filename=filename, content_type=content_type)
    extracted = extract_legal(got["text"])
    warnings = compare_legal(extracted, asset=asset, owner_name=owner_name)
    fields = {k: extracted.get(k) for k in ("serial", "parcel_number", "map_sheet", "area_m2", "address", "owner", "metadata_sha256")}
    return {
        "kind": "legal",
        "fields": fields,
        "warnings": warnings,
        "confidence": got["confidence"],
        "engine": got["engine"],
        "source": got["source"],
        "raw_text": got["text"],
        "fields_hash": hash_fields(fields, kind="legal"),
        "image_sha256": sha256_hex(data),
        "pages": got.get("pages"),
    }


def _public_cccd_fields(fields: dict) -> dict:
    out = dict(fields)
    if out.get("id_number"):
        out["id_number_masked"] = mask_tail(str(out["id_number"]))
        out["id_number"] = out["id_number_masked"]
    if out.get("sex"):
        out["sex_label"] = sex_label(out["sex"])
    return out


def persist_extraction(db: Session, result: dict, *, user_id=None, kyc_id=None, asset_id=None, doc_id=None, keep_image: bool = False, front=None, back=None) -> "OcrExtraction":
    from app.models.db import OcrExtraction
    from app.services.crypto import encrypt_bytes

    kind = result["kind"]
    extracted = result["fields"]
    public = _public_cccd_fields(extracted) if kind == "cccd" else extracted
    row = OcrExtraction(
        kind=kind,
        user_id=user_id,
        kyc_application_id=kyc_id,
        real_estate_id=asset_id,
        property_document_id=doc_id,
        image_sha256=result.get("image_sha256") or "",
        back_image_sha256=result.get("back_image_sha256"),
        extracted_json=json.dumps(public, ensure_ascii=False),
        extracted_enc=encrypt_pii(json.dumps(extracted, ensure_ascii=False)) if kind == "cccd" else None,
        warnings_json=json.dumps(result.get("warnings") or [], ensure_ascii=False),
        raw_text=(result.get("raw_text") or "")[:20000],
        confidence=float(result.get("confidence") or 0),
        fields_hash=result.get("fields_hash"),
        engine=result.get("engine") or "tesseract-vie",
        status="pending",
        created_at=datetime.utcnow(),
    )
    if keep_image:
        if front:
            row.image_enc = encrypt_bytes(front)
        if back:
            row.back_image_enc = encrypt_bytes(back)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def extraction_payload(row, *, reveal: bool = False) -> dict:
    fields = json.loads(row.extracted_json or "{}")
    if reveal and row.extracted_enc:
        try:
            from app.services.crypto import decrypt_pii

            fields = json.loads(decrypt_pii(row.extracted_enc))
        except Exception:
            pass
    return {
        "id": row.id,
        "kind": row.kind,
        "fields": fields,
        "warnings": json.loads(row.warnings_json or "[]"),
        "confidence": row.confidence,
        "fields_hash": row.fields_hash,
        "engine": row.engine,
        "status": row.status,
        "image_sha256": row.image_sha256,
        "back_image_sha256": row.back_image_sha256,
        "image_kept": bool(row.image_enc),
        "kyc_application_id": row.kyc_application_id,
        "real_estate_id": row.real_estate_id,
        "property_document_id": row.property_document_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "confirmed_at": row.confirmed_at.isoformat() if row.confirmed_at else None,
    }
