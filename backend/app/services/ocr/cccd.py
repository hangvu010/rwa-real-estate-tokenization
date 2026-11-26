"""Front-side regex extraction for Vietnamese CCCD and front↔MRZ cross-check."""

from __future__ import annotations

import re
from datetime import datetime

from app.services.ocr.mrz import parse_td1
from app.services.ocr.normalize import collapse, digits_only, fold_case, names_equal, nfc, strip_diacritics

# Labels appear in Vietnamese and/or English on 2021+ chip cards.
_RE_ID = re.compile(
    r"(?:số|so|no\.?|number)\s*[:/.-]*\s*([0-9]{12})",
    re.IGNORECASE,
)
_RE_ID_BARE = re.compile(r"\b(\d{12})\b")
_RE_NAME = re.compile(
    r"(?:họ\s*và\s*tên|ho\s*va\s*ten|full\s*name|họ\s*tên|ho\s*ten)\s*[:/.-]*\s*(.+)",
    re.IGNORECASE,
)
_RE_DOB = re.compile(
    r"(?:ngày\s*sinh|ngay\s*sinh|date\s*of\s*birth|d\.?o\.?b\.?)\s*[:/.-]*\s*([0-3]?\d\s*[/\-.]\s*[0-1]?\d\s*[/\-.]\s*(?:19|20)\d{2})",
    re.IGNORECASE,
)
_RE_DATE = re.compile(r"\b([0-3]?\d)[/\-.]([0-1]?\d)[/\-.]((?:19|20)\d{2})\b")
_RE_SEX = re.compile(
    r"(?:giới\s*tính|gioi\s*tinh|sex)\s*[:/.-]*\s*(nam|nữ|nu|male|female|m|f)\b",
    re.IGNORECASE,
)
_RE_NAT = re.compile(
    r"(?:quốc\s*tịch|quoc\s*tich|nationality)\s*[:/.-]*\s*(.+)",
    re.IGNORECASE,
)
_RE_RES = re.compile(
    r"(?:nơi\s*thường\s*trú|noi\s*thuong\s*tru|place\s*of\s*residence|nơi\s*cư\s*trú|noi\s*cu\s*tru)\s*[:/.-]*\s*(.+)",
    re.IGNORECASE,
)


def _line_list(text: str) -> list[str]:
    return [collapse(l) for l in (text or "").splitlines() if collapse(l)]


def _norm_date(raw: str) -> str | None:
    m = _RE_DATE.search(raw.replace(" ", ""))
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return datetime(y, mo, d).strftime("%d/%m/%Y")
    except ValueError:
        return None


def _norm_sex(raw: str | None) -> str | None:
    if not raw:
        return None
    t = fold_case(strip_diacritics(raw))
    if t in {"nam", "male", "m"}:
        return "M"
    if t in {"nu", "nữ", "female", "f", "n"}:
        return "F"
    return raw.strip().upper()[:1]


_EN_LABELS = (
    r"full\s*name|no\.?|number|date\s*of\s*birth|d\.?o\.?b\.?|"
    r"sex|nationality|place\s*of\s*residence|place\s*of\s*origin"
)


def _clean_value(value: str) -> str:
    value = collapse(value)
    # Bilingual cards: "Họ và tên / Full name: NGUYỄN VĂN A"
    value = re.sub(rf"^(?:/\s*)?(?:{_EN_LABELS})\s*[:/.-]*\s*", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\s+/\s*(?:%s)\s*:?.*" % _EN_LABELS, "", value, flags=re.IGNORECASE)
    return value.strip(" :-/")



def _label_kind(line: str) -> str | None:
    s = fold_case(strip_diacritics(line))
    if re.search(r"\b(so|no|number)\b", s) and re.search(r"\d{12}", line):
        return "id_number"
    if re.search(r"ho\s*va\s*ten|full\s*name", s):
        return "full_name"
    if re.search(r"ngay\s*sinh|date\s*of\s*birth|d\.?o\.?b", s):
        return "birth_date"
    if re.search(r"gioi\s*tinh|\bsex\b", s):
        return "sex"
    if re.search(r"quoc\s*tich|nationality", s):
        return "nationality"
    if re.search(r"thuong\s*tru|cu\s*tru|place\s*of\s*residence", s):
        return "residence"
    return None


def _value_after_label(line: str) -> str:
    # split on the last colon, or on bilingual slash+english label
    raw = collapse(line)
    raw = re.sub(r"^.*?/\s*(?:full\s*name|no\.?|number|date\s*of\s*birth|sex|nationality|place\s*of\s*residence)\s*", "", raw, flags=re.IGNORECASE)
    if ":" in raw:
        raw = raw.split(":", 1)[1]
    return _clean_value(raw)


def extract_front(text: str) -> dict:
    lines = _line_list(text)
    blob = "\n".join(lines)
    out = {
        "id_number": None,
        "full_name": None,
        "birth_date": None,
        "sex": None,
        "nationality": None,
        "residence": None,
        "raw_text": text,
    }
    m = _RE_ID.search(blob) or _RE_ID_BARE.search(blob)
    if m:
        out["id_number"] = m.group(1)

    for i, line in enumerate(lines):
        kind = _label_kind(line)
        if not kind or out.get(kind):
            continue
        val = _value_after_label(line)
        if kind != "id_number" and (not val or _label_kind(val)):
            # value likely on the next line
            if i + 1 < len(lines) and not _label_kind(lines[i + 1]):
                val = _clean_value(lines[i + 1])
        if kind == "id_number":
            digits = re.search(r"\d{12}", line) or (re.search(r"\d{12}", lines[i + 1]) if i + 1 < len(lines) else None)
            if digits:
                out["id_number"] = digits.group(0)
        elif kind == "birth_date":
            out["birth_date"] = _norm_date(val or line) or ( _norm_date(lines[i + 1]) if i + 1 < len(lines) else None)
        elif kind == "sex":
            # "Nam / Male" should stay Nam
            token = val or (lines[i + 1] if i + 1 < len(lines) else "")
            out["sex"] = _norm_sex(token.split("/")[0] if token else token)
        elif kind in out:
            out[kind] = val or None

    # Fallbacks from the original regexes if a field is still empty
    if not out["full_name"]:
        m = _RE_NAME.search(blob)
        if m:
            out["full_name"] = _clean_value(m.group(1)) or None
    if not out["birth_date"]:
        m = _RE_DOB.search(blob)
        if m:
            out["birth_date"] = _norm_date(m.group(1))
    if not out["sex"]:
        m = _RE_SEX.search(blob)
        if m:
            out["sex"] = _norm_sex(m.group(1))
    if not out["nationality"]:
        m = _RE_NAT.search(blob)
        if m:
            out["nationality"] = _clean_value(m.group(1)) or None
    if not out["residence"]:
        m = _RE_RES.search(blob)
        if m:
            out["residence"] = _clean_value(m.group(1)) or None
    return out


def _conf_from_page(mean: float, filled: int, total: int) -> float:
    fill = filled / total if total else 0.0
    # Mix Tesseract word confidence (0-100) with field coverage
    return round(0.6 * max(mean, 0.0) + 0.4 * fill * 100.0, 2)


def cross_check(front: dict, mrz: dict, qr: dict | None = None) -> list[dict]:
    """Warnings when QR, front-side OCR and MRZ disagree.

    ``qr=None`` means the caller did not attempt a QR read (unit tests / no image).
    An empty or failed payload should be passed as a dict so we can flag ``qr_unreadable``.
    """
    warnings: list[dict] = []
    qr_attempted = qr is not None
    qr = qr or {}

    def warn(code: str, field: str, a, b, message: str, **extra) -> None:
        item = {"code": code, "field": field, "front": a, "mrz": b, "message": message}
        item.update(extra)
        warnings.append(item)

    fid, mid = digits_only(front.get("id_number")), digits_only(mrz.get("id_number"))
    if fid and mid and fid != mid:
        warn("id_mismatch", "id_number", fid, mid, "Số CCCD mặt trước khác số tái tạo từ MRZ")

    if front.get("full_name") and mrz.get("full_name") and not names_equal(front["full_name"], mrz["full_name"]):
        warn(
            "name_mismatch",
            "full_name",
            front["full_name"],
            mrz["full_name"],
            "Họ tên mặt trước không khớp tên MRZ (sau khi bỏ dấu)",
        )

    if front.get("birth_date") and mrz.get("birth_date") and front["birth_date"] != mrz["birth_date"]:
        warn("dob_mismatch", "birth_date", front["birth_date"], mrz["birth_date"], "Ngày sinh mặt trước khác MRZ")

    fs, ms = _norm_sex(front.get("sex")), _norm_sex(mrz.get("sex"))
    if fs and ms and fs != ms:
        warn("sex_mismatch", "sex", front.get("sex"), mrz.get("sex"), "Giới tính mặt trước khác MRZ")

    fnat = fold_case(strip_diacritics(front.get("nationality") or ""))
    mnat = (mrz.get("nationality") or "").upper()
    if fnat and mnat:
        vn = "viet nam" in fnat or fnat in {"vn", "vnm", "vietnam"}
        if (vn and mnat not in {"VNM", "VN"}) or (not vn and mnat in {"VNM", "VN"} and "viet" not in fnat):
            warn("nationality_mismatch", "nationality", front.get("nationality"), mrz.get("nationality"), "Quốc tịch mặt trước khác MRZ")

    for err in mrz.get("errors") or []:
        warnings.append(
            {
                "code": err,
                "field": "mrz",
                "front": None,
                "mrz": None,
                "message": {
                    "mrz_lines_missing": "Không đọc đủ 3 dòng MRZ",
                    "mrz_document_number_check": "Sai check digit số giấy tờ (dòng 1)",
                    "mrz_birth_check": "Sai check digit ngày sinh (dòng 2)",
                    "mrz_expiry_check": "Sai check digit ngày hết hạn (dòng 2)",
                    "mrz_composite_check": "Sai check digit tổng (dòng 2, ký tự cuối)",
                }.get(err, err),
            }
        )
    if mrz.get("corrected"):
        warnings.append(
            {
                "code": "mrz_corrected",
                "field": "mrz",
                "front": None,
                "mrz": mrz.get("corrections"),
                "message": "MRZ đã được sửa theo check digit (ký tự dễ nhầm O/0, I/1, B/8, …)",
            }
        )

    if qr.get("ok") or qr.get("id_number"):
        qid, mid = digits_only(qr.get("id_number")), digits_only(mrz.get("id_number"))
        if qid and mid and qid != mid:
            warn("qr_mrz_id_mismatch", "id_number", qid, mid, "Số CCCD trên QR khác số tái tạo từ MRZ", qr=qid)
        fid = digits_only(front.get("id_number"))
        if qid and fid and qid != fid:
            warn("qr_ocr_id_mismatch", "id_number", fid, qid, "Số CCCD đọc OCR khác số trên QR", qr=qid)
        if qr.get("full_name") and front.get("full_name") and not names_equal(qr["full_name"], front["full_name"]):
            warn("qr_ocr_name_mismatch", "full_name", front["full_name"], qr["full_name"], "Họ tên OCR khác họ tên trên QR", qr=qr["full_name"])
        if qr.get("full_name") and mrz.get("full_name") and not names_equal(qr["full_name"], mrz["full_name"]):
            warn("qr_mrz_name_mismatch", "full_name", qr["full_name"], mrz["full_name"], "Họ tên trên QR không khớp tên MRZ (sau khi bỏ dấu)", qr=qr["full_name"])
        if qr.get("birth_date") and mrz.get("birth_date") and qr["birth_date"] != mrz["birth_date"]:
            warn("qr_mrz_dob_mismatch", "birth_date", qr["birth_date"], mrz["birth_date"], "Ngày sinh trên QR khác MRZ", qr=qr["birth_date"])
        qs, ms = _norm_sex(qr.get("sex")), _norm_sex(mrz.get("sex"))
        if qs and ms and qs != ms:
            warn("qr_mrz_sex_mismatch", "sex", qr.get("sex"), mrz.get("sex"), "Giới tính trên QR khác MRZ", qr=qr.get("sex"))
    elif qr_attempted and not (qr.get("ok") or qr.get("id_number")):
        warnings.append(
            {
                "code": "qr_unreadable",
                "field": "qr",
                "front": None,
                "mrz": None,
                "message": "Không đọc được mã QR CCCD — đã fallback sang OCR/MRZ",
            }
        )
    return warnings


def nationality_from_codes(*codes: str | None) -> str | None:
    """Nationality is taken from MRZ/QR (VNM), never from the bilingual printed line."""
    for code in codes:
        if not code:
            continue
        raw = str(code).strip().upper().replace("<", "")
        folded = fold_case(strip_diacritics(str(code)))
        if raw in {"VNM", "VN"} or folded in {"vnm", "vn"}:
            return "Việt Nam"
    return None


def merge_cccd(qr: dict | None, front: dict, mrz: dict, *, mrz_ok: bool = False, qr_ok: bool = False) -> dict:
    """QR is the primary source; OCR/MRZ fill gaps and feed the cross-check."""
    qr = qr or {}
    sources: dict[str, str] = {}

    def take(field: str, *candidates: tuple[object, str]):
        for value, src in candidates:
            if value not in (None, ""):
                sources[field] = src
                return value
        return None

    id_number = take(
        "id_number",
        (qr.get("id_number") if qr_ok else None, "qr"),
        (mrz.get("id_number") if mrz_ok else None, "mrz"),
        (front.get("id_number"), "ocr"),
        (qr.get("id_number"), "qr"),
        (mrz.get("id_number"), "mrz"),
    )
    full_name = take(
        "full_name",
        (qr.get("full_name") if qr_ok else None, "qr"),
        (front.get("full_name"), "ocr"),
        (mrz.get("full_name"), "mrz"),
        (qr.get("full_name"), "qr"),
    )
    birth_date = take(
        "birth_date",
        (qr.get("birth_date") if qr_ok else None, "qr"),
        (mrz.get("birth_date") if mrz_ok else None, "mrz"),
        (front.get("birth_date"), "ocr"),
        (qr.get("birth_date"), "qr"),
        (mrz.get("birth_date"), "mrz"),
    )
    sex = take(
        "sex",
        (_norm_sex(qr.get("sex")) if qr_ok else None, "qr"),
        (_norm_sex(mrz.get("sex")) if mrz_ok else None, "mrz"),
        (_norm_sex(front.get("sex")), "ocr"),
        (_norm_sex(qr.get("sex")), "qr"),
        (_norm_sex(mrz.get("sex")), "mrz"),
    )
    residence = take(
        "residence",
        (qr.get("residence") if qr_ok else None, "qr"),
        (front.get("residence"), "ocr"),
        (qr.get("residence"), "qr"),
    )
    # Nationality: MRZ or QR only (VNM → Việt Nam). Do not use the printed bilingual line.
    nationality = nationality_from_codes(
        mrz.get("nationality") if (mrz_ok or mrz.get("nationality")) else None,
        qr.get("nationality") if qr_ok else None,
    )
    if nationality:
        sources["nationality"] = "mrz" if (mrz.get("nationality") in {"VNM", "VN"} or (mrz.get("nationality") or "").upper() == "VNM") else "qr"

    fields = {
        "id_number": id_number,
        "full_name": full_name,
        "birth_date": birth_date,
        "sex": sex,
        "nationality": nationality,
        "residence": residence,
        "expiry_date": mrz.get("expiry_date"),
        "issue_date": qr.get("issue_date"),
        "old_id": qr.get("old_id"),
        "mrz_name": mrz.get("full_name"),
        "sources": sources,
    }
    return fields


def merge_front_and_mrz(front: dict, mrz: dict, *, front_conf: float = 0.0, mrz_ok: bool = False, qr: dict | None = None, qr_ok: bool = False) -> dict:
    """Back-compat wrapper; prefer ``merge_cccd``."""
    return merge_cccd(qr, front, mrz, mrz_ok=mrz_ok, qr_ok=qr_ok)


def sex_label(code: str | None) -> str | None:
    if code == "M":
        return "Nam"
    if code == "F":
        return "Nữ"
    return code
