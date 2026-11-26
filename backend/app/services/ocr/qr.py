"""Decode and encode QR codes for chip-CCCD payloads and GCN metadata hashes.

Primary decoder is OpenCV ``QRCodeDetector`` (already a project dependency).
``pyzbar`` is an optional fallback if ``libzbar`` is installed; tests do not require it.
"""

from __future__ import annotations

import io
import logging
import re
from datetime import datetime

log = logging.getLogger("rwa.ocr.qr")

CCCD_QR_FIELDS = (
    "id_number",
    "old_id",
    "full_name",
    "birth_date_raw",
    "sex_raw",
    "residence",
    "issue_date_raw",
)

META_QR_PREFIXES = ("TTCS-META:", "SHA256:", "METADATA:", "META:")


def encode_qr_png(payload: str, *, box: int = 6, border: int = 2) -> bytes:
    """Render a high-ECC QR as PNG bytes (UTF-8 capable)."""
    import cv2
    import numpy as np
    from PIL import Image

    params = cv2.QRCodeEncoder_Params()
    params.correction_level = cv2.QRCodeEncoder_CORRECT_LEVEL_H
    enc = cv2.QRCodeEncoder_create(params)
    mat = enc.encode(payload)
    if mat is None or mat.size == 0:
        raise RuntimeError("không tạo được mã QR")
    if mat.ndim == 3:
        mat = cv2.cvtColor(mat, cv2.COLOR_BGR2GRAY)
    # Add quiet zone, then upscale so modules stay crisp
    pad = max(int(border), 0)
    mat = np.pad(mat, pad, mode="constant", constant_values=255)
    scale = max(int(box), 1)
    big = cv2.resize(mat, (mat.shape[1] * scale, mat.shape[0] * scale), interpolation=cv2.INTER_NEAREST)
    img = Image.fromarray(big).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def encode_qr_array(payload: str, *, pixel: int = 220) -> "object":
    """Return a square RGB uint8 array of size ``pixel`` for pasting onto a card."""
    import cv2
    import numpy as np
    from PIL import Image

    png = encode_qr_png(payload, box=8, border=2)
    img = Image.open(io.BytesIO(png)).convert("RGB")
    img = img.resize((pixel, pixel), Image.Resampling.NEAREST)
    return np.array(img)


def _bgr(data: bytes):
    import cv2
    import numpy as np

    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    return img


def _decode_cv2(bgr) -> list[str]:
    import cv2

    out: list[str] = []
    det = cv2.QRCodeDetector()
    try:
        data, pts, _ = det.detectAndDecode(bgr)
        if data:
            out.append(data)
    except Exception:
        log.debug("QRCodeDetector.detectAndDecode failed", exc_info=True)
    try:
        ok, decoded, *_rest = det.detectAndDecodeMulti(bgr)
        if ok and decoded is not None:
            for item in decoded:
                if item and item not in out:
                    out.append(item)
    except Exception:
        log.debug("QRCodeDetector.detectAndDecodeMulti failed", exc_info=True)
    if hasattr(cv2, "QRCodeDetectorAruco"):
        try:
            adet = cv2.QRCodeDetectorAruco()
            data, pts, _ = adet.detectAndDecode(bgr)
            if data and data not in out:
                out.append(data)
        except Exception:
            pass
    return out


def _decode_pyzbar(bgr) -> list[str]:
    try:
        from pyzbar.pyzbar import decode as zbar_decode
    except Exception:
        return []
    try:
        results = zbar_decode(bgr)
    except Exception:
        return []
    out = []
    for r in results:
        try:
            out.append(r.data.decode("utf-8"))
        except Exception:
            try:
                out.append(r.data.decode("latin-1"))
            except Exception:
                continue
    return out


def _variants(bgr) -> list:
    import cv2

    variants = [bgr]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    variants.append(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
    variants.append(cv2.cvtColor(255 - gray, cv2.COLOR_GRAY2BGR))
    # slight upscale helps damaged modules
    h, w = bgr.shape[:2]
    if max(h, w) < 1600:
        scaled = cv2.resize(bgr, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC)
        variants.append(scaled)
    # CLAHE on luminance
    try:
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l)
        variants.append(cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR))
    except Exception:
        pass
    return variants


def decode_qr_payloads(data: bytes) -> list[str]:
    """Return every distinct payload decoded from an image (may be empty)."""
    bgr = _bgr(data)
    if bgr is None:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for img in _variants(bgr):
        for payload in _decode_cv2(img) + _decode_pyzbar(img):
            text = (payload or "").strip()
            if text and text not in seen:
                seen.add(text)
                found.append(text)
        if found:
            break
    return found


def decode_first_qr(data: bytes) -> str | None:
    items = decode_qr_payloads(data)
    return items[0] if items else None


def _norm_ddmmyyyy(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) != 8:
        return None
    d, mo, y = int(digits[0:2]), int(digits[2:4]), int(digits[4:8])
    try:
        return datetime(y, mo, d).strftime("%d/%m/%Y")
    except ValueError:
        return None


def _norm_sex(raw: str | None) -> str | None:
    t = (raw or "").strip().casefold()
    if t in {"nam", "male", "m", "nam / male"}:
        return "M"
    if t in {"nữ", "nu", "nư", "female", "f", "nữ / female"}:
        return "F"
    return None


def is_cccd_qr_payload(text: str) -> bool:
    parts = (text or "").split("|")
    if len(parts) < 6:
        return False
    return bool(re.fullmatch(r"\d{12}", parts[0].strip()))


def parse_cccd_qr(payload: str) -> dict:
    """Parse the chip-CCCD QR format:

    ``số CCCD|số CMND cũ|họ tên|ngày sinh ddmmyyyy|giới tính|địa chỉ|ngày cấp ddmmyyyy``

    Extra trailing fields (checksum, etc.) are ignored. Always returns a dict;
    ``ok`` is True only when the 12-digit number and a name are present.
    """
    raw = (payload or "").strip()
    result: dict = {
        "ok": False,
        "payload": raw,
        "id_number": None,
        "old_id": None,
        "full_name": None,
        "birth_date": None,
        "sex": None,
        "residence": None,
        "issue_date": None,
        "nationality": None,
        "errors": [],
    }
    if not raw:
        result["errors"].append("qr_empty")
        return result
    parts = raw.split("|")
    if len(parts) < 6:
        result["errors"].append("qr_fields_missing")
        return result
    # Pad to 7
    while len(parts) < 7:
        parts.append("")
    id_number = re.sub(r"\D", "", parts[0])
    old_id = re.sub(r"\D", "", parts[1]) or None
    name = " ".join((parts[2] or "").split()) or None
    birth = _norm_ddmmyyyy(parts[3])
    sex = _norm_sex(parts[4])
    residence = " ".join((parts[5] or "").split()) or None
    issued = _norm_ddmmyyyy(parts[6])
    if len(id_number) != 12:
        result["errors"].append("qr_id_invalid")
    if not name:
        result["errors"].append("qr_name_missing")
    result.update(
        {
            "id_number": id_number or None,
            "old_id": old_id,
            "full_name": name,
            "birth_date": birth,
            "sex": sex,
            "residence": residence,
            "issue_date": issued,
            # A well-formed Vietnamese chip-CCCD QR implies nationality VNM.
            "nationality": "VNM" if len(id_number) == 12 else None,
            "ok": len(id_number) == 12 and bool(name),
        }
    )
    return result


def build_cccd_qr_payload(
    *,
    id_number: str,
    full_name: str,
    birth_ddmmyyyy: str,
    sex: str,
    residence: str,
    issue_ddmmyyyy: str,
    old_id: str = "",
) -> str:
    sex_label = "Nam" if str(sex).upper()[:1] in {"M"} or str(sex).upper() == "NAM" else "Nữ"
    return "|".join(
        [
            re.sub(r"\D", "", id_number),
            re.sub(r"\D", "", old_id or ""),
            " ".join(full_name.split()),
            re.sub(r"\D", "", birth_ddmmyyyy),
            sex_label,
            " ".join((residence or "").split()),
            re.sub(r"\D", "", issue_ddmmyyyy),
        ]
    )


def normalize_meta_hash(value: str | None) -> str | None:
    if not value:
        return None
    hexpart = re.sub(r"[^0-9a-fA-F]", "", value)
    # drop a leading "0x" already stripped by the regex; just require 64 hex
    if len(hexpart) >= 64:
        hexpart = hexpart[-64:]
        return "0x" + hexpart.lower()
    return None


def is_meta_qr_payload(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    upper = t.upper()
    if any(upper.startswith(p) for p in META_QR_PREFIXES):
        return normalize_meta_hash(t) is not None
    return bool(re.fullmatch(r"(0x)?[0-9a-fA-F]{64}", t))


def parse_meta_qr(payload: str) -> dict:
    raw = (payload or "").strip()
    result = {"ok": False, "payload": raw, "metadata_sha256": None, "errors": []}
    if not raw:
        result["errors"].append("qr_empty")
        return result
    text = raw
    upper = text.upper()
    for p in META_QR_PREFIXES:
        if upper.startswith(p):
            text = text[len(p) :]
            break
    digest = normalize_meta_hash(text)
    if not digest:
        result["errors"].append("qr_hash_invalid")
        return result
    result["ok"] = True
    result["metadata_sha256"] = digest
    return result


def build_meta_qr_payload(metadata_sha256: str) -> str:
    digest = normalize_meta_hash(metadata_sha256)
    if not digest:
        raise ValueError("metadata SHA-256 không hợp lệ")
    return "TTCS-META:" + digest


def classify_payload(text: str) -> str | None:
    if is_cccd_qr_payload(text):
        return "cccd"
    if is_meta_qr_payload(text):
        return "meta"
    return None
