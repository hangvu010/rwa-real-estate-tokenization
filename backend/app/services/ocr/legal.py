"""Extract GCN / legal-deed fields from plain text and compare them with the asset form."""

from __future__ import annotations

import re
from typing import Any

from app.services.ocr.normalize import collapse, fold_case, names_equal, parse_area, similar_address, strip_diacritics

# Serial examples: CS-ABC-2026-VN, CT 123456, Hn 1234567, or "Số vào sổ cấp GCN: ..."
_RE_SERIAL = re.compile(
    r"(?:số\s*(?:giấy\s*)?(?:cn|chứng\s*nhận)?\s*(?:qsđđ|qsdd|qsdđ)?|so\s*gcn|serial|số\s*vào\s*sổ(?:\s*cấp\s*gcn)?|số\s*hiệu\s*hồ\s*sơ)\s*[:.]?\s*([A-Z]{0,4}-?[A-Z0-9]{2,}(?:-[A-Z0-9]+)+|[A-Z]{1,3}\s?\d{5,}|RWA-DEED-[A-Z0-9-]+)",
    re.IGNORECASE,
)
_RE_PARCEL = re.compile(r"(?:thửa\s*đất\s*số|thua\s*dat\s*so|parcel(?:\s*no\.?)?|số\s*thửa)\s*[:.]?\s*([0-9]{1,6})", re.IGNORECASE)
_RE_MAP = re.compile(r"(?:tờ\s*bản\s*đồ\s*số|to\s*ban\s*do\s*so|map\s*sheet|số\s*tờ(?:\s*bản\s*đồ)?)\s*[:.]?\s*([0-9]{1,6})", re.IGNORECASE)
_RE_AREA = re.compile(
    r"(?:diện\s*tích(?:\s*(?:sử\s*dụng|đất))?|dien\s*tich|area)\s*[:.]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:m²|m2)?",
    re.IGNORECASE,
)
_RE_ADDRESS = re.compile(
    r"(?:địa\s*chỉ(?:\s*pháp\s*lý(?:\s*thực\s*tế)?)?|dia\s*chi|address)\s*[:.]?\s*(.+)",
    re.IGNORECASE,
)
_RE_OWNER = re.compile(
    r"(?:chủ\s*sở\s*hữu|chu\s*so\s*huu|owner|họ\s*tên\s*chủ(?:\s*sử\s*dụng)?)\s*[:.]?\s*(.+)",
    re.IGNORECASE,
)
_RE_META = re.compile(
    r"(?:sha-?256\s*metadata(?:\s*on-chain)?|metadata(?:hash|_sha256)?)\s*[:.]?\s*(0x)?([0-9a-fA-F]{64})",
    re.IGNORECASE,
)


def _next_or_group(lines: list[str], pattern: re.Pattern, group: int = 1) -> str | None:
    blob = "\n".join(lines)
    m = pattern.search(blob)
    if not m:
        return None
    val = collapse(m.group(group))
    if val:
        return val.rstrip(" .;|")
    return None


def _marks(text: str) -> str:
    """Drop combining marks but keep line breaks (unlike strip_diacritics)."""
    import unicodedata
    from app.services.ocr.normalize import nfc
    raw = nfc(text).replace("Đ", "D").replace("đ", "d")
    return "".join(ch for ch in unicodedata.normalize("NFD", raw) if unicodedata.category(ch) != "Mn")


def _search_stripped(text: str, label_ascii: str, value_re: str) -> str | None:
    stripped = _marks(text)
    pattern = re.compile(label_ascii + r"\s*:?\s*(" + value_re + ")", re.IGNORECASE)
    m = pattern.search(stripped)
    return collapse(m.group(1)) if m else None



_NEXT_LABEL = re.compile(
    r"^(chu\s*so\s*huu|dia\s*chi|thua\s*dat|to\s*ban\s*do|dien\s*tich|"
    r"so\s*giay|sha-?256|serial|owner|address|chu\s*so\s*huu|metadata)\b",
    re.IGNORECASE,
)


def _value_after_label(lines: list[str], label_ascii: str, *, value_re: str | None = None) -> str | None:
    """Return the value after a (possibly typo'd) label, on this line or the next.

    Labels are matched against diacritic-stripped text so OCR forms like
    "Dia chỉ" or "Thửa dat số" still hit. The generator (and many scans)
    put the value on the following line when the label ends with a colon.
    """
    lab = re.compile(label_ascii, re.IGNORECASE)
    val_pat = re.compile(value_re, re.IGNORECASE) if value_re else None
    for i, line in enumerate(lines):
        marked = _marks(line)
        m = lab.search(marked)
        if not m:
            continue
        rest_marked = re.sub(r"^[\s:.,;·\-–—]+", "", marked[m.end():])
        rest_orig = ""
        if ":" in line:
            rest_orig = collapse(line.split(":", 1)[1])
        elif rest_marked:
            rest_orig = collapse(line[-len(rest_marked):]) if len(line) >= len(rest_marked) else collapse(rest_marked)
        if rest_orig:
            if val_pat is None or val_pat.search(_marks(rest_orig)):
                if val_pat and re.search(r"[0-9]", value_re or ""):
                    dm = re.search(r"[0-9]{1,6}(?:[.,][0-9]+)?", rest_orig)
                    return collapse(dm.group(0)) if dm else rest_orig
                return rest_orig
        if i + 1 >= len(lines):
            continue
        nxt = lines[i + 1]
        nxt_m = _marks(nxt)
        if _NEXT_LABEL.match(nxt_m):
            continue
        if val_pat:
            if not val_pat.search(nxt_m):
                continue
            if re.search(r"[0-9]", value_re or ""):
                dm = re.search(r"[0-9]{1,6}(?:[.,][0-9]+)?", nxt)
                if dm:
                    return collapse(dm.group(0))
            return collapse(nxt)
        if len(collapse(nxt)) >= 3:
            return collapse(nxt)
    return None


def extract_legal(text: str, *, metadata_sha256: str | None = None) -> dict:

    lines = [collapse(l) for l in (text or "").splitlines() if collapse(l)]
    blob = "\n".join(lines)
    serial = _next_or_group(lines, _RE_SERIAL) or _search_stripped(
        blob, r"so\s+giay(?:\s+cn)?(?:\s+qsdd)?|so\s+gcn|so\s+hieu\s+ho\s+so|\bserial\b",
        r"[A-Z]{1,4}-[A-Z0-9-]+|RWA-DEED-[A-Z0-9-]+|[A-Z]{1,3}\s?\d{5,}",
    )
    if not serial:
        m = re.search(r"\b(CS-[A-Z]{1,4}-\d{3,}-VN|RWA-DEED-[A-Z0-9-]+)\b", _marks(blob), re.IGNORECASE)
        if m:
            serial = m.group(1).upper()
    parcel = _next_or_group(lines, _RE_PARCEL) or _search_stripped(blob, r"thua\s*dat\s*so|so\s*thua|parcel(?:\s*no\.?)?", r"[0-9]{1,6}")
    parcel = parcel or _value_after_label(
        lines, r"th\w{0,5}a\s*d\w{0,3}t\s*s\w{0,2}|so\s*thua|parcel(?:\s*no\.?)?", value_re=r"[0-9]{1,6}"
    )
    sheet = _next_or_group(lines, _RE_MAP) or _search_stripped(blob, r"to\s*ban\s*do\s*so|so\s*to(?:\s*ban\s*do)?|map\s*sheet", r"[0-9]{1,6}")
    sheet = sheet or _value_after_label(
        lines, r"to\s*ban\s*do\s*so|so\s*to(?:\s*ban\s*do)?|map\s*sheet", value_re=r"[0-9]{1,6}"
    )
    area_raw = _next_or_group(lines, _RE_AREA) or _search_stripped(blob, r"dien\s*tich(?:\s*(?:su\s*dung|dat))?|area", r"[0-9]+(?:[.,][0-9]+)?")
    area_raw = area_raw or _value_after_label(
        lines, r"dien\s*tich(?:\s*(?:su\s*dung|dat))?|area", value_re=r"[0-9]+(?:[.,][0-9]+)?"
    )
    address = _clean_addr(_next_or_group(lines, _RE_ADDRESS))
    if not address:
        raw = _search_stripped(blob, r"dia\s*chi(?:\s*phap\s*ly)?|address", r".+")
        address = _clean_addr(raw)
        # recover original-case line
        if address:
            for line in lines:
                if fold_case(strip_diacritics(address[:20])) in fold_case(strip_diacritics(line)):
                    # prefer the original line without the label
                    rest = re.sub(r"^.*?:\s*", "", line)
                    if len(rest) >= 8:
                        address = _clean_addr(rest)
                    break
    if not address:
        address = _clean_addr(_value_after_label(lines, r"dia\s*chi(?:\s*phap\s*ly)?|address"))
    owner = _clean_owner(_next_or_group(lines, _RE_OWNER))
    if not owner:
        owner = _clean_owner(_search_stripped(blob, r"chu\s*so\s*huu|owner|ho\s*ten\s*chu", r".+"))
        if owner:
            for line in lines:
                if fold_case(strip_diacritics(owner[:12])) in fold_case(strip_diacritics(line)) and not re.search(r"chu so huu|chu so huu|owner", strip_diacritics(line), re.I):
                    owner = _clean_owner(line)
                    break
    if not owner:
        owner = _clean_owner(_value_after_label(lines, r"chu\s*so\s*huu|owner|ho\s*ten\s*chu"))
    sha_m = _RE_META.search(blob) or re.search(r"(0x)?([0-9a-fA-F]{64})", blob)
    meta = None
    if sha_m:
        hexpart = sha_m.group(2) if sha_m.lastindex and sha_m.lastindex >= 2 else sha_m.group(0)
        hexpart = re.sub(r"[^0-9a-fA-F]", "", hexpart)
        if len(hexpart) == 64:
            meta = "0x" + hexpart.lower()
    source = "ocr"
    if metadata_sha256:
        from app.services.ocr.qr import normalize_meta_hash

        digest = normalize_meta_hash(metadata_sha256)
        if digest:
            meta = digest
            source = "qr"
    return {
        "serial": serial,
        "parcel_number": parcel,
        "map_sheet": sheet,
        "area_m2": parse_area(area_raw) if area_raw else None,
        "area_raw": area_raw,
        "address": address,
        "owner": owner,
        "metadata_sha256": meta,
        "metadata_sha256_source": source if meta else None,
        "raw_text": text,
    }


def _clean_addr(value: str | None) -> str | None:
    if not value:
        return None
    value = re.split(r"\s{2,}|\s\|\s", value)[0]
    return collapse(value) or None


def _clean_owner(value: str | None) -> str | None:
    if not value:
        return None
    value = re.split(r"\(|\s\|\s|,\s*địa", value)[0]
    return collapse(value) or None


def compare_legal(
    extracted: dict,
    *,
    asset: Any | None = None,
    owner_name: str | None = None,
    metadata_sha256: str | None = None,
    legal_status: str | None = None,
    location: str | None = None,
    area_m2: float | None = None,
    title: str | None = None,
) -> list[dict]:
    if asset is not None:
        location = location if location is not None else getattr(asset, "location", None)
        area_m2 = area_m2 if area_m2 is not None else getattr(asset, "area_m2", None)
        legal_status = legal_status if legal_status is not None else getattr(asset, "legal_status", None)
        title = title if title is not None else getattr(asset, "title", None)
        metadata_sha256 = metadata_sha256 or getattr(asset, "metadata_sha256", None)

    warnings: list[dict] = []

    def warn(code, field, got, expected, message):
        warnings.append({"code": code, "field": field, "extracted": got, "expected": expected, "message": message})

    if extracted.get("address") and location and not similar_address(extracted["address"], location):
        warn("address_mismatch", "address", extracted["address"], location, "Địa chỉ trên hồ sơ khác địa chỉ trên form tài sản")

    ex_area = extracted.get("area_m2")
    if ex_area is not None and area_m2 is not None and area_m2 > 0:
        rel = abs(ex_area - float(area_m2)) / float(area_m2)
        if rel > 0.02 and abs(ex_area - float(area_m2)) > 0.05:
            warn("area_mismatch", "area_m2", ex_area, area_m2, "Diện tích trên hồ sơ lệch so với form tài sản (>2%)")

    if extracted.get("owner") and owner_name and not names_equal(extracted["owner"], owner_name):
        warn("owner_mismatch", "owner", extracted["owner"], owner_name, "Chủ sở hữu trên hồ sơ khác tên KYC / tên người phát hành")

    got_hash = (extracted.get("metadata_sha256") or "").lower()
    exp_hash = (metadata_sha256 or "").lower()
    if got_hash and exp_hash:
        a = got_hash.removeprefix("0x")
        b = exp_hash.removeprefix("0x")
        if a != b and a in b or b in a:
            pass
        elif a != b:
            warn("metadata_hash_mismatch", "metadata_sha256", got_hash, exp_hash, "SHA-256 metadata trong hồ sơ khác metadataHash on-chain / form")

    if extracted.get("serial") and legal_status:
        if fold_case(strip_diacritics(extracted["serial"])) not in fold_case(strip_diacritics(legal_status)) and fold_case(
            strip_diacritics(legal_status)
        ) not in fold_case(strip_diacritics(extracted["serial"])):
            # Only warn when legal_status looks like it contains a serial, otherwise informational
            if re.search(r"[A-Z]{1,4}[- ]?\d|[A-Z0-9]-20\d{2}", legal_status, re.IGNORECASE):
                warn("serial_mismatch", "serial", extracted["serial"], legal_status, "Số GCN / số hiệu hồ sơ khác tình trạng pháp lý trên form")

    return warnings
