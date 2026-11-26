"""Run OCR, extract fields, optionally persist an OcrExtraction row."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.services.crypto import encrypt_pii, mask_tail
from app.services.docx_service import is_docx_bytes
from app.services.ocr.address import normalize_address
from app.services.ocr.cccd import _conf_from_page, cross_check, extract_front, merge_cccd, merge_front_and_mrz, sex_label
from app.services.ocr.docx_text import docx_to_text
from app.services.ocr.engine import OcrUnavailable, ocr_available, ocr_crop, ocr_image, ocr_mrz_region, render_pdf_pages
from app.services.ocr.fields_hash import hash_fields
from app.services.ocr.legal import compare_legal, extract_legal
from app.services.ocr.mrz import parse_td1
from app.services.ocr.normalize import collapse
from app.services.ocr.preprocess import CCCD_SIZE, flatten_document
from app.services.ocr.qr import (
    classify_payload,
    decode_qr_payloads,
    parse_cccd_qr,
    parse_meta_qr,
)
from app.services.ocr.roi import CCCD_BACK_ROIS, CCCD_FRONT_ROIS, GCN_ROIS, crop_rois
from app.services.ocr.vietocr_engine import ocr_crop_vietocr, vietocr_available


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


def _ocr_front_rois(flat: bytes) -> tuple[dict, str, float]:
    """OCR template ROIs on a flattened CCCD front; return field dict, blob text, mean conf."""
    crops = crop_rois(flat, CCCD_FRONT_ROIS)
    texts: dict[str, str] = {}
    confs: list[float] = []
    for name, blob in crops.items():
        if name == "qr":
            continue
        whitelist = None
        lang = "vie+eng"
        psm = 7
        if name == "id_number":
            whitelist, lang = "0123456789", "eng"
        elif name == "birth_date":
            whitelist, lang = "0123456789/", "eng"
        elif name == "sex":
            psm = 6
        text = ""
        # Optional VietOCR on name/address crops
        if name in {"full_name", "residence"} and vietocr_available():
            text = ocr_crop_vietocr(blob) or ""
        if not text:
            page = ocr_crop(blob, lang=lang, psm=psm, whitelist=whitelist)
            text = (page.text or "").strip()
            confs.append(page.mean_confidence)
        texts[name] = text
    # Assemble a bilingual-labelled blob so extract_front regexes still apply
    blob = "\n".join(
        [
            f"Số / No.: {texts.get('id_number') or ''}",
            f"Họ và tên / Full name: {texts.get('full_name') or ''}",
            f"Ngày sinh / Date of birth: {texts.get('birth_date') or ''}",
            f"Giới tính / Sex: {texts.get('sex') or ''}",
            f"Quốc tịch / Nationality:",  # left empty on purpose — nationality comes from MRZ/QR
            f"Nơi thường trú / Place of residence: {texts.get('residence') or ''}",
        ]
    )
    mean = sum(confs) / len(confs) if confs else 0.0
    return texts, blob, mean


def _decode_cccd_qr(*images: bytes | None) -> dict:
    """Try each image (original, flattened, ROI) and return the first valid CCCD QR parse."""
    last: dict = {"ok": False, "errors": ["qr_empty"], "payload": None}
    for img in images:
        if not img:
            continue
        for payload in decode_qr_payloads(img):
            if classify_payload(payload) != "cccd":
                continue
            parsed = parse_cccd_qr(payload)
            if parsed.get("ok"):
                return parsed
            last = parsed
    return last


def read_cccd_pair(front_bytes: bytes, back_bytes: bytes | None = None) -> dict:
    if not ocr_available():
        raise OcrUnavailable("Tesseract chưa sẵn sàng (cần tesseract-ocr và tesseract-ocr-vie).")
    try:
        flat_front = flatten_document(front_bytes, target=CCCD_SIZE)
    except Exception:
        flat_front = front_bytes

    qr = _decode_cccd_qr(front_bytes, flat_front)
    try:
        rois = crop_rois(flat_front, CCCD_FRONT_ROIS)
        qr = _decode_cccd_qr(front_bytes, flat_front, rois.get("qr")) or qr
    except Exception:
        rois = {}

    roi_fields, roi_blob, roi_conf = _ocr_front_rois(flat_front)
    # Full-page pass as a fallback for fields the ROI missed
    front_page = ocr_image(flat_front, lang="vie+eng", psm=6)
    front = extract_front(roi_blob + "\n" + front_page.text)
    # Prefer ROI values when the regex left a field empty
    for key in ("id_number", "full_name", "birth_date", "sex", "residence"):
        if not front.get(key) and roi_fields.get(key):
            if key == "id_number":
                from app.services.ocr.normalize import digits_only

                digits = digits_only(roi_fields[key])
                front[key] = digits if len(digits) == 12 else front.get(key)
            elif key == "birth_date":
                from app.services.ocr.cccd import _norm_date

                front[key] = _norm_date(roi_fields[key]) or front.get(key)
            else:
                front[key] = roi_fields[key]

    mrz: dict = {"ok": False, "ok_raw": False, "errors": ["mrz_not_provided"], "lines": []}
    mrz_text = ""
    if back_bytes:
        try:
            flat_back = flatten_document(back_bytes, target=CCCD_SIZE)
        except Exception:
            flat_back = back_bytes
        mrz_text = ocr_mrz_region(flat_back)
        back_page = ocr_image(flat_back, lang="eng", psm=6, whitelist="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<\n ")
        mrz_text = mrz_text + "\n" + back_page.text
        mrz = parse_td1(mrz_text)

    qr_ok = bool(qr.get("ok"))
    mrz_ok = bool(mrz.get("ok"))
    warnings = cross_check(front, mrz, qr=qr)
    fields = merge_cccd(qr, front, mrz, mrz_ok=mrz_ok, qr_ok=qr_ok)

    # Normalize residence against the bundled administrative-units list
    if fields.get("residence"):
        norm = normalize_address(fields["residence"])
        if norm.get("matched") and norm.get("canonical"):
            fields["residence_raw"] = fields["residence"]
            fields["residence"] = norm["canonical"]
            fields["residence_normalized"] = True
            fields.setdefault("sources", {})["residence_admin"] = "vn_admin_units"

    filled = sum(1 for k in ("id_number", "full_name", "birth_date", "sex", "nationality", "residence") if fields.get(k))
    conf = 0.5 * max(roi_conf, front_page.mean_confidence) + 0.5 * (filled / 6) * 100
    if qr_ok:
        conf = min(100.0, conf + 12)
    if back_bytes and mrz_ok:
        conf = min(100.0, conf + 8)
    elif back_bytes and not mrz_ok:
        conf = max(0.0, conf - 8)
    fields["qr_ok"] = qr_ok
    fields["mrz_ok"] = mrz_ok
    fields["mrz_ok_raw"] = bool(mrz.get("ok_raw"))
    fields_hash = hash_fields(fields, kind="cccd")
    engine = "tesseract-vie"
    if qr_ok:
        engine = "qr+tesseract-vie"
    if vietocr_available():
        engine = engine + "+vietocr"
    return {
        "kind": "cccd",
        "fields": fields,
        "front": front,
        "qr": {k: v for k, v in qr.items() if k != "payload"} | {"payload_present": bool(qr.get("payload"))},
        "mrz": {k: v for k, v in mrz.items() if k != "lines"} | {"lines": mrz.get("lines") or []},
        "warnings": warnings,
        "confidence": round(conf, 2),
        "engine": engine,
        "raw_text": (roi_blob or "") + "\n" + front_page.text,
        "mrz_text": mrz_text,
        "fields_hash": fields_hash,
        "image_sha256": sha256_hex(front_bytes),
        "back_image_sha256": sha256_hex(back_bytes) if back_bytes else None,
        "qr_ok": qr_ok,
        "mrz_ok": mrz_ok,
        "mrz_ok_raw": bool(mrz.get("ok_raw")),
    }


def _decode_meta_qr(*images: bytes | None) -> dict:
    last: dict = {"ok": False, "errors": ["qr_empty"], "metadata_sha256": None}
    for img in images:
        if not img:
            continue
        for payload in decode_qr_payloads(img):
            if classify_payload(payload) != "meta":
                continue
            parsed = parse_meta_qr(payload)
            if parsed.get("ok"):
                return parsed
            last = parsed
    return last


def _ocr_legal_rois(flat: bytes) -> tuple[dict, str, float]:
    crops = crop_rois(flat, GCN_ROIS)
    texts: dict[str, str] = {}
    confs: list[float] = []
    for name, blob in crops.items():
        if name == "qr":
            continue
        text = ""
        if name in {"address", "owner"} and vietocr_available():
            text = ocr_crop_vietocr(blob) or ""
        whitelist = None
        lang, psm = "vie+eng", 6
        if name in {"parcel_number", "map_sheet"}:
            whitelist, lang, psm = "0123456789", "eng", 7
        elif name == "area_m2":
            whitelist, lang, psm = "0123456789.,m²2 ", "vie+eng", 7
        if not text:
            page = ocr_crop(blob, lang=lang, psm=psm, whitelist=whitelist)
            text = (page.text or "").strip()
            confs.append(page.mean_confidence)
        texts[name] = text
    blob = "\n".join(
        [
            f"Số Giấy CN QSDĐ (serial): {texts.get('serial') or ''}",
            f"Thửa đất số: {texts.get('parcel_number') or ''}",
            f"Tờ bản đồ số: {texts.get('map_sheet') or ''}",
            f"Diện tích: {texts.get('area_m2') or ''}",
            f"Địa chỉ: {texts.get('address') or ''}",
            f"Chủ sở hữu: {texts.get('owner') or ''}",
        ]
    )
    mean = sum(confs) / len(confs) if confs else 0.0
    return texts, blob, mean


def _extract_qr_from_docx(data: bytes) -> dict:
    """Decode a metadata QR embedded in a .docx (word/media/*)."""
    import zipfile, io

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in zf.namelist():
                lower = name.lower()
                if not lower.startswith("word/media/"):
                    continue
                if not lower.endswith((".png", ".jpg", ".jpeg")):
                    continue
                parsed = _decode_meta_qr(zf.read(name))
                if parsed.get("ok"):
                    return parsed
    except Exception:
        pass
    return {"ok": False, "errors": ["qr_empty"], "metadata_sha256": None}



def read_legal(data: bytes, *, filename: str = "", content_type: str = "", asset=None, owner_name: str | None = None) -> dict:
    qr = {"ok": False, "metadata_sha256": None}
    roi_conf = None
    extra_text = ""
    if is_docx_bytes(data) or (filename or "").lower().endswith(".docx"):
        qr = _extract_qr_from_docx(data)
        got = text_from_upload(data, filename=filename, content_type=content_type)
    else:
        if not ocr_available():
            raise OcrUnavailable(
                "Tesseract chưa sẵn sàng (cần tesseract-ocr và tesseract-ocr-vie). "
                "Tệp .docx vẫn đọc trực tiếp, không cần OCR."
            )
        images = []
        if data[:5] == b"%PDF-" or (filename or "").lower().endswith(".pdf"):
            images = render_pdf_pages(data)
        else:
            images = [data]
        texts = []
        confs = []
        for img in images:
            # Light deskew only: a hard warp to GCN_SIZE often distorts printed
            # labels on already-full-page scans and hurts field regexes.
            try:
                from app.services.ocr.preprocess import decode_bgr, encode_png, _deskew
                bgr = decode_bgr(img)
                work = encode_png(_deskew(bgr)) if bgr is not None else img
            except Exception:
                work = img
            qr = _decode_meta_qr(img, work)
            try:
                rois = crop_rois(work, GCN_ROIS)
                got_qr = _decode_meta_qr(img, work, rois.get("qr"))
                if got_qr.get("ok"):
                    qr = got_qr
            except Exception:
                pass
            page = ocr_image(work, lang="vie+eng", psm=6)
            texts.append(page.text)
            confs.append(page.mean_confidence)
            extra_text = page.text
        got = {
            "text": "\n".join(texts),
            "source": "ocr",
            "confidence": (sum(confs) / len(confs)) if confs else 0.0,
            "engine": "tesseract-vie",
            "pages": len(images),
        }
        if qr.get("ok"):
            got["engine"] = "qr+tesseract-vie"

    extracted = extract_legal(got["text"], metadata_sha256=qr.get("metadata_sha256") if qr.get("ok") else None)
    if extracted.get("address"):
        norm = normalize_address(extracted["address"])
        if norm.get("matched") and norm.get("canonical"):
            extracted["address_raw"] = extracted["address"]
            extracted["address"] = norm["canonical"]
    warnings = compare_legal(extracted, asset=asset, owner_name=owner_name)
    fields = {k: extracted.get(k) for k in ("serial", "parcel_number", "map_sheet", "area_m2", "address", "owner", "metadata_sha256")}
    if extracted.get("metadata_sha256_source"):
        fields["metadata_sha256_source"] = extracted["metadata_sha256_source"]
    fields["qr_ok"] = bool(qr.get("ok"))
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
        "qr_ok": bool(qr.get("ok")),
        "qr": {"ok": bool(qr.get("ok")), "metadata_sha256": qr.get("metadata_sha256")},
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
    sources = fields.get("sources") if isinstance(fields.get("sources"), dict) else {}
    return {
        "id": row.id,
        "kind": row.kind,
        "fields": fields,
        "warnings": json.loads(row.warnings_json or "[]"),
        "confidence": row.confidence,
        "fields_hash": row.fields_hash,
        "engine": row.engine,
        "status": row.status,
        "qr_ok": bool(fields.get("qr_ok")),
        "mrz_ok": bool(fields.get("mrz_ok")),
        "sources": sources,
        "image_sha256": row.image_sha256,
        "back_image_sha256": row.back_image_sha256,
        "image_kept": bool(row.image_enc),
        "kyc_application_id": row.kyc_application_id,
        "real_estate_id": row.real_estate_id,
        "property_document_id": row.property_document_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "confirmed_at": row.confirmed_at.isoformat() if row.confirmed_at else None,
    }
