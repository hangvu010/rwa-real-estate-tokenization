"""ICAO 9303 TD1 (3 x 30) MRZ parsing and check-digit validation.

Vietnamese chip CCCD (2021+) uses TD1:
  Line 1: IDVNM + first 9 digits of the 12-digit number + check + last 3 digits + filler
  Line 2: birth(YYMMDD)+check, sex, expiry(YYMMDD)+check, VNM, optional, composite check
  Line 3: SURNAME<<GIVEN<NAMES with '<' fillers (ASCII, no diacritics)
"""

from __future__ import annotations

import re
from datetime import datetime

_CHAR_VALUES = {str(i): i for i in range(10)}
_CHAR_VALUES["<"] = 0
for i, ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    _CHAR_VALUES[ch] = 10 + i
_WEIGHTS = (7, 3, 1)


def check_digit(data: str) -> str:
    total = 0
    for i, ch in enumerate((data or "").upper()):
        if ch not in _CHAR_VALUES:
            raise ValueError(f"ký tự MRZ không hợp lệ: {ch!r}")
        total += _CHAR_VALUES[ch] * _WEIGHTS[i % 3]
    return str(total % 10)


def verify_check(data: str, digit: str) -> bool:
    try:
        return check_digit(data) == str(digit)
    except ValueError:
        return False


def _clean_lines(text: str) -> list[str]:
    """Extract up to 3 lines of 30 MRZ characters from OCR noise."""
    raw = (text or "").upper().replace(" ", "").replace("«", "<").replace("‹", "<")
    raw = raw.replace(">", "<")
    # Common OCR confusions in MRZ
    # (applied only on candidate lines later)
    lines: list[str] = []
    for line in re.split(r"[\r\n]+", text or ""):
        cand = line.upper().replace(" ", "").replace("«", "<").replace("‹", "<").replace(">", "<")
        cand = re.sub(r"[^A-Z0-9<]", "", cand)
        if len(cand) < 26:
            continue
        if len(cand) > 30:
            # Prefer a window starting with ID / document-like prefix, else trim to 30
            m = re.search(r"I[D0]VNM[A-Z0-9<]{24,}", cand)
            if m:
                cand = m.group(0)[:30]
            else:
                cand = cand[:30]
        if len(cand) < 30:
            cand = cand + "<" * (30 - len(cand))
        lines.append(cand[:30])
    if len(lines) >= 3:
        return lines[:3]
    # Maybe everything was in one blob
    blob = re.sub(r"[^A-Z0-9<]", "", raw)
    if len(blob) >= 90:
        # Find IDVNM start
        idx = blob.find("IDVNM")
        if idx < 0:
            idx = blob.find("I0VNM")
        if idx >= 0 and idx + 90 <= len(blob) + 30:
            chunk = (blob[idx:] + "<" * 90)[:90]
            return [chunk[0:30], chunk[30:60], chunk[60:90]]
    return lines


def _fix_ocr_confusions(line: str, *, numeric_hint: bool = False) -> str:
    out = []
    for ch in line:
        if numeric_hint and ch in "OQ":
            out.append("0")
        elif numeric_hint and ch == "I":
            out.append("1")
        else:
            out.append(ch)
    return "".join(out)


def _parse_date(yymmdd: str) -> str | None:
    if len(yymmdd) != 6 or not yymmdd.isdigit():
        return None
    year = int(yymmdd[:2])
    # Identity documents: birth usually 19xx/20xx; expiry usually 20xx.
    month, day = int(yymmdd[2:4]), int(yymmdd[4:6])
    # Try both centuries; pick a date that exists
    for century in (2000, 1900):
        try:
            return datetime(century + year, month, day).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return None


def _birth_date(yymmdd: str) -> str | None:
    if len(yymmdd) != 6 or not yymmdd.isdigit():
        return None
    year = int(yymmdd[:2])
    month, day = int(yymmdd[2:4]), int(yymmdd[4:6])
    this_year = datetime.utcnow().year % 100
    century = 2000 if year <= this_year else 1900
    try:
        return datetime(century + year, month, day).strftime("%d/%m/%Y")
    except ValueError:
        return _parse_date(yymmdd)


def _expiry_date(yymmdd: str) -> str | None:
    if len(yymmdd) != 6 or not yymmdd.isdigit():
        return None
    year = int(yymmdd[:2])
    month, day = int(yymmdd[2:4]), int(yymmdd[4:6])
    # Expiry of current CCCD is in 20xx
    try:
        return datetime(2000 + year, month, day).strftime("%d/%m/%Y")
    except ValueError:
        return _parse_date(yymmdd)


def parse_name(line3: str) -> tuple[str, str]:
    body = (line3 or "").rstrip("<")
    parts = [p for p in body.split("<<") if p]
    surname = parts[0].replace("<", " ").strip() if parts else ""
    given = parts[1].replace("<", " ").strip() if len(parts) > 1 else ""
    return surname, given


def parse_td1(text: str) -> dict:
    """Parse a TD1 MRZ. Always returns a dict; `ok` is False when structure or checks fail."""
    lines = _clean_lines(text)
    result: dict = {
        "ok": False,
        "lines": lines,
        "document_code": None,
        "issuing_state": None,
        "document_number": None,
        "document_number_check_ok": False,
        "id_number": None,
        "birth_date": None,
        "birth_date_raw": None,
        "birth_check_ok": False,
        "sex": None,
        "expiry_date": None,
        "expiry_date_raw": None,
        "expiry_check_ok": False,
        "nationality": None,
        "composite_check_ok": False,
        "surname": None,
        "given_names": None,
        "full_name": None,
        "checks": {},
        "errors": [],
    }
    if len(lines) < 3:
        result["errors"].append("mrz_lines_missing")
        return result
    l1, l2, l3 = lines[0], lines[1], lines[2]
    result["document_code"] = l1[0:2].replace("<", "")
    result["issuing_state"] = l1[2:5]
    doc = l1[5:14]
    doc_cd = l1[14]
    optional1 = l1[15:30]
    result["document_number"] = doc.replace("<", "")
    result["document_number_check_ok"] = verify_check(doc, doc_cd)
    result["checks"]["document_number"] = result["document_number_check_ok"]
    if not result["document_number_check_ok"]:
        result["errors"].append("mrz_document_number_check")

    # Vietnam CCCD: 9 + 3 digits
    optional_digits = re.sub(r"[^0-9]", "", optional1)
    digits = re.sub(r"[^0-9]", "", doc) + optional_digits
    if len(digits) >= 12:
        result["id_number"] = digits[:12]
    elif len(digits) == 9:
        result["id_number"] = digits
    else:
        result["id_number"] = digits or None

    birth_raw, birth_cd = l2[0:6], l2[6]
    sex = l2[7]
    exp_raw, exp_cd = l2[8:14], l2[14]
    nationality = l2[15:18]
    optional2 = l2[18:29]
    composite = l2[29]

    result["birth_date_raw"] = birth_raw
    result["birth_date"] = _birth_date(birth_raw)
    result["birth_check_ok"] = verify_check(birth_raw, birth_cd)
    result["checks"]["birth_date"] = result["birth_check_ok"]
    if not result["birth_check_ok"]:
        result["errors"].append("mrz_birth_check")

    result["sex"] = "M" if sex == "M" else ("F" if sex == "F" else sex)
    result["expiry_date_raw"] = exp_raw
    result["expiry_date"] = _expiry_date(exp_raw)
    result["expiry_check_ok"] = verify_check(exp_raw, exp_cd)
    result["checks"]["expiry_date"] = result["expiry_check_ok"]
    if not result["expiry_check_ok"]:
        result["errors"].append("mrz_expiry_check")

    result["nationality"] = nationality.replace("<", "")

    composite_data = l1[5:30] + l2[0:7] + l2[8:15] + l2[18:29]
    result["composite_check_ok"] = verify_check(composite_data, composite)
    result["checks"]["composite"] = result["composite_check_ok"]
    if not result["composite_check_ok"]:
        result["errors"].append("mrz_composite_check")

    surname, given = parse_name(l3)
    result["surname"] = surname
    result["given_names"] = given
    result["full_name"] = collapse_name(surname, given)
    result["ok"] = not result["errors"]
    return result


def collapse_name(surname: str, given: str) -> str:
    return " ".join(p for p in (surname, given) if p)


def build_td1(
    *,
    id_number: str,
    surname: str,
    given_names: str,
    birth_yymmdd: str,
    sex: str,
    expiry_yymmdd: str,
    nationality: str = "VNM",
    issuing_state: str = "VNM",
) -> tuple[str, str, str]:
    """Build a valid Vietnamese CCCD TD1 (3 lines of 30). Used by the synthetic generator."""
    digits = re.sub(r"\D", "", id_number)
    if len(digits) != 12:
        raise ValueError("CCCD phải đủ 12 số")
    doc = digits[:9]
    doc_cd = check_digit(doc)
    optional1 = (digits[9:12] + "<" * 15)[:15]
    l1 = f"ID{issuing_state}{doc}{doc_cd}{optional1}"
    assert len(l1) == 30
    sex_ch = "M" if str(sex).upper()[:1] in "M" or str(sex).upper() == "NAM" else "F"
    birth_cd = check_digit(birth_yymmdd)
    exp_cd = check_digit(expiry_yymmdd)
    optional2 = "<" * 11
    mid = f"{birth_yymmdd}{birth_cd}{sex_ch}{expiry_yymmdd}{exp_cd}{nationality}{optional2}"
    assert len(mid) == 29
    composite = check_digit(l1[5:30] + mid[0:7] + mid[8:15] + mid[18:29])
    l2 = mid + composite
    # Name: SURNAME<<GIVEN<NAMES
    def mrz_name(s: str) -> str:
        t = re.sub(r"[^A-Z ]", "", s.upper())
        return t.strip().replace(" ", "<")

    name = f"{mrz_name(surname)}<<{mrz_name(given_names)}"
    l3 = (name + "<" * 30)[:30]
    return l1, l2, l3
