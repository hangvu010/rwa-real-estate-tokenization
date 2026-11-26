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


# Confusable OCR pairs used for checksum-guided repair (plan: O/0, I/1, B/8, S/5, Z/2, G/6, D/0).
_TO_DIGIT = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "G": "6", "B": "8"})
_DIGIT_ALTS = {
    "0": ("0", "O", "D", "Q"),
    "O": ("0", "O", "D"),
    "Q": ("0", "Q"),
    "D": ("0", "D"),
    "1": ("1", "I", "L"),
    "I": ("1", "I"),
    "L": ("1", "L"),
    "2": ("2", "Z"),
    "Z": ("2", "Z"),
    "5": ("5", "S"),
    "S": ("5", "S"),
    "6": ("6", "G"),
    "G": ("6", "G"),
    "8": ("8", "B"),
    "B": ("8", "B"),
}
_ALPHA_ALTS = {
    "0": ("O", "D", "0"),
    "1": ("I", "1"),
    "2": ("Z", "2"),
    "5": ("S", "5"),
    "6": ("G", "6"),
    "8": ("B", "8"),
    "O": ("O", "0"),
    "I": ("I", "1"),
    "Z": ("Z", "2"),
    "S": ("S", "5"),
    "G": ("G", "6"),
    "B": ("B", "8"),
    "D": ("D", "0"),
}


def _alts(ch: str, *, numeric: bool) -> tuple[str, ...]:
    table = _DIGIT_ALTS if numeric else _ALPHA_ALTS
    return table.get(ch, (ch,))


def force_digits(text: str) -> str:
    return (text or "").upper().translate(_TO_DIGIT)


def _valid_yymmdd(raw: str) -> bool:
    if len(raw) != 6 or not raw.isdigit():
        return False
    month, day = int(raw[2:4]), int(raw[4:6])
    return 1 <= month <= 12 and 1 <= day <= 31


def correct_checked_field(data: str, check: str, *, numeric: bool = True, date: bool = False) -> tuple[str, str, bool]:
    """Return ``(field, check_digit, changed)`` satisfying the ICAO check if possible."""
    data = (data or "").upper()
    check = (check or "?")[:1].upper()
    if numeric:
        data = force_digits(data)
        check_try = force_digits(check)
    else:
        check_try = check
    # Fast path
    if (not date or _valid_yymmdd(data)) and verify_check(data, check_try if numeric else check):
        return data, (check_try if numeric and check_try.isdigit() else check), (data + check != (data and check))

    # Collect uncertain indices (confusable chars + the check digit)
    body = list(data)
    options = [_alts(ch, numeric=numeric) for ch in body]
    check_opts = _alts(check, numeric=True)  # check digit is always 0-9
    check_opts = tuple(c for c in check_opts if c.isdigit()) or tuple(force_digits(check)) or ("0",)

    # If every body alt is a singleton, only the check digit may be wrong
    # Bounded search: start with forced-digit body, vary positions that still fail.
    from itertools import product

    # Limit: at most 6 uncertain body positions (2^6 * |check| is fine)
    uncertain = [i for i, opts in enumerate(options) if len(set(opts)) > 1]
    if len(uncertain) > 6:
        # Keep the first 6 uncertain; lock the rest to the preferred (first) alt
        for i, opts in enumerate(options):
            if i not in uncertain[:6]:
                options[i] = (opts[0],)
        uncertain = uncertain[:6]

    best = None
    for chars in product(*options):
        cand = "".join(chars)
        if numeric and not cand.isdigit():
            continue
        if date and not _valid_yymmdd(cand):
            continue
        # Prefer a candidate that matches an existing (possibly repaired) check digit
        try:
            expect = check_digit(cand)
        except ValueError:
            continue
        if expect in check_opts or expect == force_digits(check):
            changes = sum(a != b for a, b in zip(cand, data)) + (expect != check)
            if best is None or changes < best[0]:
                best = (changes, cand, expect)
                if changes == 0 or (changes == 1 and expect == force_digits(check)):
                    break
    if best is None:
        return data, check, False
    _, cand, expect = best
    changed = cand != data or expect != check
    return cand, expect, changed


def correct_nationality(code: str) -> str:
    raw = (code or "").upper().replace("<", "")
    raw = force_digits(raw)  # no: VNM has no digits; but 0/O may appear? VNM
    # Restore letters that were forced? Don't force digits on nationality.
    raw = (code or "").upper().replace("<", "")
    if raw == "VNM":
        return "VNM"
    # Edit distance 1 toward VNM, honouring confusable pairs
    if len(raw) != 3:
        raw = (raw + "<<<")[:3]
    target = "VNM"
    dist = sum(a != b for a, b in zip(raw, target))
    if dist <= 1:
        return "VNM"
    # Confusable substitutions
    repaired = []
    for ch, exp in zip(raw, target):
        alts = _alts(ch, numeric=False)
        repaired.append(exp if exp in alts else ch)
    cand = "".join(repaired)
    return "VNM" if cand == "VNM" or cand in {"VN0", "VNQ", "VNM"} else (raw or "VNM")


def correct_sex(ch: str) -> str:
    c = (ch or "").upper()[:1]
    if c in {"M", "F"}:
        return c
    # Common OCR misses: N, H, E... don't guess freely; only confusable
    if c in {"N", "W"}:  # N often a broken M on some fonts? skip
        return c
    return c


def correct_td1_lines(l1: str, l2: str, l3: str) -> tuple[str, str, str, list[str]]:
    """Checksum-guided repair of three 30-char TD1 lines. Returns lines + list of fix notes."""
    l1 = (l1 + "<" * 30)[:30].upper()
    l2 = (l2 + "<" * 30)[:30].upper()
    l3 = (l3 + "<" * 30)[:30].upper()
    notes: list[str] = []

    # Line 1 prefix IDVNM (I/1, 0/O confusions)
    prefix = l1[0:5]
    want = "IDVNM"
    fixed_prefix = []
    for ch, exp in zip(prefix, want):
        if ch == exp:
            fixed_prefix.append(ch)
        elif exp in _alts(ch, numeric=False) or ch in _alts(exp, numeric=False):
            fixed_prefix.append(exp)
        else:
            fixed_prefix.append(exp if ch in "01OIL" else ch)
    new_prefix = "".join(fixed_prefix)
    if new_prefix != prefix:
        notes.append(f"prefix:{prefix}->{new_prefix}")
        l1 = new_prefix + l1[5:]

    # Document number (9) + check (pos 14) — VN CCCD is digits
    doc, doc_cd, chg = correct_checked_field(l1[5:14], l1[14], numeric=True)
    if chg:
        notes.append("document_number")
        l1 = l1[:5] + doc + doc_cd + l1[15:]

    # Optional 1 should be last 3 digits of CCCD + filler. Force digits on first 3.
    opt1 = force_digits(l1[15:18]) + l1[18:30]
    opt1 = "".join(ch if ch in "0123456789<" else ("0" if ch in "OQDILZSGB" else ch) for ch in opt1)
    # fillers prefer '<'
    opt1 = opt1[:3] + "".join("<" if c in "CK<" else c for c in opt1[3:])
    if opt1 != l1[15:30]:
        notes.append("optional1")
        l1 = l1[:15] + (opt1 + "<" * 15)[:15]

    # Line 2: birth, sex, expiry, nationality, optional, composite
    birth, birth_cd, chg = correct_checked_field(l2[0:6], l2[6], numeric=True, date=True)
    if chg:
        notes.append("birth")
    sex = l2[7]
    if sex not in {"M", "F"}:
        # H/N/W near M?  E near F? only accept M/F confusable
        if sex in {"N", "H", "W"}:
            sex_fix = "M"
        elif sex in {"E", "P"}:
            sex_fix = "F"
        else:
            sex_fix = sex
        if sex_fix in {"M", "F"}:
            notes.append(f"sex:{sex}->{sex_fix}")
            sex = sex_fix
    exp, exp_cd, chg = correct_checked_field(l2[8:14], l2[14], numeric=True, date=True)
    if chg:
        notes.append("expiry")
    nat = correct_nationality(l2[15:18])
    if nat != l2[15:18].replace("<", ""):
        notes.append(f"nationality:{l2[15:18]}->{nat}")
    optional2 = l2[18:29]
    # VN CCCD: usually all fillers
    if any(c not in "<K" for c in optional2):
        # keep digits if present (optional data) but replace Latin confusions in filler positions
        optional2 = "".join("<" if c in "CKE" or c.isalpha() and c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" else c for c in optional2)
        # If mostly filler, snap to fillers
        if sum(c == "<" or c in "CK" for c in optional2) >= 8:
            optional2 = "<" * 11
            notes.append("optional2")

    mid_body = f"{birth}{birth_cd}{sex}{exp}{exp_cd}{nat}{optional2}"
    mid_body = (mid_body + "<" * 29)[:29]
    composite_data = l1[5:30] + mid_body[0:7] + mid_body[8:15] + mid_body[18:29]
    expect_cd = check_digit(composite_data)
    printed_cd = l2[29]
    if printed_cd != expect_cd:
        # Only rewrite the composite digit when it is a confusable OCR pair.
        # An arbitrary typo (or a tampered digit) stays a failure.
        if expect_cd in _alts(printed_cd, numeric=True) or printed_cd in _alts(expect_cd, numeric=True):
            notes.append(f"composite:{printed_cd}->{expect_cd}")
            printed_cd = expect_cd
    l2 = mid_body + printed_cd
    # Line 3: names, no check digit — just normalize alphabet and '<'
    l3n = []
    for ch in l3:
        if ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ<":
            l3n.append(ch)
        elif ch in _TO_DIGIT:
            # digits in the name line are almost certainly letters
            l3n.append({"0": "O", "1": "I", "8": "B", "5": "S", "2": "Z", "6": "G"}.get(force_digits(ch), "K"))
        else:
            l3n.append("<")
    l3 = "".join(l3n)
    return l1, l2, l3, notes


def _normalize_mrz_line(line: str) -> str:
    cand = (line or "").upper().replace(" ", "").replace("«", "<").replace("‹", "<").replace(">", "<")
    return re.sub(r"[^A-Z0-9<]", "", cand)


def _pad30(cand: str) -> str:
    if len(cand) < 30:
        cand = cand + "<" * (30 - len(cand))
    return cand[:30]


def _line1_variants(cand: str) -> list[str]:
    """Length-normalize a line that should start with IDVNM and be 30 chars."""
    cand = _normalize_mrz_line(cand)
    # Fix I/1, 0/O in the prefix
    if len(cand) >= 5:
        prefix = cand[:5]
        fixed = []
        for ch, exp in zip(prefix, "IDVNM"):
            if ch == exp or exp in _alts(ch, numeric=False) or ch in _alts(exp, numeric=False):
                fixed.append(exp)
            else:
                fixed.append(ch)
        cand = "".join(fixed) + cand[5:]
    def _force(s: str) -> str:
        if len(s) < 5:
            return s
        return s[:5] + force_digits(s[5:])

    raw_forms = [cand, _force(cand)]
    out = []
    for form in raw_forms:
        if len(form) == 30:
            out.append(form)
            continue
        if len(form) > 30:
            idx = form.find("IDVNM")
            base = form[idx:] if idx >= 0 else form
            out.append(_pad30(base))
            if len(base) > 30:
                for i in range(5, min(len(base), 40)):
                    out.append(_pad30(base[:i] + base[i + 1 :]))
            continue
        out.append(_pad30(form))
        if 18 <= len(form) < 30:
            out.append(_pad30(form[:18] + "<" * (30 - len(form)) + form[18:]))
    # Dedup
    seen, uniq = set(), []
    for v in out:
        v = _pad30(v)
        if v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq[:20]


def _line2_variants(cand: str) -> list[str]:
    cand = _normalize_mrz_line(cand)
    out = []
    if len(cand) == 30:
        out.append(cand)
    # A short line 2 is usually missing '<' in the optional field; keep the last char as composite
    if 20 <= len(cand) < 30:
        body, last = cand[:-1], cand[-1]
        # positions: 15 chars (birth+sex+exp+cds) + 3 nationality + optional + composite
        if len(body) >= 18:
            nat = body[15:18]
            mid = body[:18]
            opt = body[18:]
            opt = (opt + "<" * 11)[:11]
            out.append(_pad30(mid + opt + last))
        out.append(_pad30(cand))
        out.append(_pad30(body + "<" * (29 - len(body)) + last))
    if len(cand) > 30:
        for i in range(0, len(cand) - 29):
            out.append(cand[i : i + 30])
    if not out:
        out.append(_pad30(cand))
    seen, uniq = set(), []
    for v in out:
        v = _pad30(v)
        if v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq[:20]


def _line3_variants(cand: str) -> list[str]:
    cand = _normalize_mrz_line(cand)
    # Digits in the name line are usually letters
    digit_to_alpha = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B"}
    alt = "".join(digit_to_alpha.get(ch, ch) if ch.isdigit() else ch for ch in cand)
    return list(dict.fromkeys([_pad30(cand), _pad30(alt)]))


def _looks_line1(c: str) -> bool:
    return bool(re.match(r"I[D0O]VNM", c)) or (c.startswith("ID") and "VNM" in c[:8])


def _looks_line2(c: str) -> bool:
    d = force_digits(c[:6]) if len(c) >= 6 else ""
    if not (len(d) == 6 and d.isdigit()):
        return False
    if len(c) >= 8 and c[7] in "MF":
        return True
    # After forcing digits, sex might have been misread
    return len(c) >= 15


def _looks_line3(c: str) -> bool:
    # Name line has SURNAME<<GIVEN; a run of filler '<' alone is not enough
    # (document lines also end with '<<<<<<<<<<<<').
    if re.search(r"[A-Z]{2,}<<[A-Z]", c):
        return True
    return bool(re.search(r"[A-Z]{3,}", c) and not re.match(r"I[D0O]VNM", c) and not re.match(r"[0-9OILZSB]{6}", c))


def _score_lines(l1: str, l2: str, l3: str) -> tuple[int, int]:
    # Apply repair then count passing checks. Import late to avoid circularity at define time.
    a, b, c, _notes = correct_td1_lines(l1, l2, l3)
    parsed = _parse_td1_lines([a, b, c])
    checks = parsed.get("checks") or {}
    return (1 if parsed.get("ok") else 0, sum(1 for v in checks.values() if v))


def _clean_lines(text: str) -> list[str]:
    """Extract up to 3 lines of 30 MRZ characters from OCR noise."""
    raw_lines = [_normalize_mrz_line(l) for l in re.split(r"[\r\n]+", text or "")]
    candidates = [l for l in raw_lines if len(l) >= 18]
    # Also consider the whole blob split into 90-char windows
    blob = re.sub(r"[^A-Z0-9<]", "", (text or "").upper().replace(" ", "").replace("«", "<"))
    idx = blob.find("IDVNM")
    if idx < 0:
        idx = blob.find("I0VNM")
        if idx < 0:
            idx = blob.find("IOVNM")
    if len(candidates) < 3 and idx >= 0:
        chunk = blob[idx:]
        candidates.extend([chunk[0:30], chunk[30:60], chunk[60:90]])

    l1s, l2s, l3s = [], [], []
    for c in candidates:
        if _looks_line1(c):
            l1s.extend(_line1_variants(c))
        elif _looks_line3(c):
            l3s.extend(_line3_variants(c))
        elif _looks_line2(c):
            l2s.extend(_line2_variants(c))
        else:
            # Unknown: offer to every bucket
            l1s.extend(_line1_variants(c))
            l2s.extend(_line2_variants(c))
            l3s.extend(_line3_variants(c))

    # Dedup preserving order
    def uniq(xs):
        seen, out = set(), []
        for x in xs:
            if x not in seen:
                seen.add(x)
                out.append(x)
        return out

    l1s, l2s, l3s = uniq(l1s), uniq(l2s), uniq(l3s)

    def _l1_key(s: str) -> tuple:
        body, cd = force_digits(s[5:14]), force_digits(s[14:15] or "X")
        try:
            ok = body.isdigit() and len(body) == 9 and verify_check(body, cd)
        except Exception:
            ok = False
        return (0 if ok else 1, 0 if s.startswith("IDVNM") else 1)

    def _l2_key(s: str) -> tuple:
        b, bc = force_digits(s[0:6]), force_digits(s[6:7] or "X")
        e, ec = force_digits(s[8:14]), force_digits(s[14:15] or "X")
        sex_ok = len(s) > 7 and s[7] in "MF"
        try:
            n = int(verify_check(b, bc)) + int(verify_check(e, ec)) + int(sex_ok)
        except Exception:
            n = 0
        return (-n,)

    l1s = sorted(l1s, key=_l1_key)
    l2s = sorted(l2s, key=_l2_key)
    l3s = sorted(l3s, key=lambda s: (0 if re.search(r"[A-Z]{2,}<<[A-Z]", s) else 1, -s.count("<")))
    if not l1s or not l2s or not l3s:
        # Fall back to first three padded candidates
        padded = [_pad30(c) for c in candidates[:3]]
        while len(padded) < 3:
            padded.append("<" * 30)
        return padded[:3]

    best = None
    best_score = (-1, -1)
    # Bound the search
    for a in l1s[:8]:
        for b in l2s[:8]:
            for c in l3s[:6]:
                score = _score_lines(a, b, c)
                if score > best_score:
                    best_score = score
                    # Keep the uncorrected candidate so parse_td1 can record ok_raw.
                    best = [a, b, c]
                    if score == (1, 4):
                        return best
    return best or [_pad30(l1s[0]), _pad30(l2s[0]), _pad30(l3s[0])]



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


def _parse_td1_lines(lines: list[str]) -> dict:
    """Parse already-cleaned 30-char lines. Does not attempt repair."""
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
        "corrected": False,
        "corrections": [],
        "ok_raw": False,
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


def parse_td1(text: str) -> dict:
    """Parse a TD1 MRZ. Always returns a dict; `ok` is False when structure or checks fail.

    When raw checksums fail, confusable characters are repaired so the check
    digits hold (digits-only fields vs alpha fields). `ok_raw` is the verdict
    before repair; `corrections` lists the fields that changed.
    """
    lines = _clean_lines(text)
    raw = _parse_td1_lines(lines)
    raw["ok_raw"] = raw["ok"]
    if raw["ok"] or len(lines) < 3:
        return raw
    l1, l2, l3, notes = correct_td1_lines(lines[0], lines[1], lines[2])
    fixed = _parse_td1_lines([l1, l2, l3])
    fixed["ok_raw"] = raw["ok"]
    fixed["corrected"] = bool(notes)
    fixed["corrections"] = notes
    # Keep a copy of the uncorrected errors for metrics
    fixed["errors_raw"] = list(raw["errors"])
    return fixed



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
