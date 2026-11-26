"""Per-field accuracy, CER, and MRZ checksum pass rate on synthetic data."""

from __future__ import annotations

import statistics
from typing import Iterable

from app.services.ocr.cccd import cross_check, extract_front, merge_front_and_mrz
from app.services.ocr.engine import ocr_available, ocr_image, ocr_mrz_region
from app.services.ocr.legal import extract_legal
from app.services.ocr.mrz import parse_td1
from app.services.ocr.normalize import digits_only, fold_case, names_equal, strip_diacritics


def cer(ref: str | None, hyp: str | None) -> float:
    """Character error rate (Levenshtein / len(ref)). Empty ref with empty hyp is 0."""
    a = (ref or "")
    b = (hyp or "")
    if a == b:
        return 0.0
    if not a:
        return 1.0 if b else 0.0
    return _lev(a, b) / len(a)


def cer_folded(ref: str | None, hyp: str | None) -> float:
    return cer(fold_case(strip_diacritics(ref)), fold_case(strip_diacritics(hyp)))


def _lev(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            ins, delete, sub = prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)
            cur.append(min(ins, delete, sub))
        prev = cur
    return prev[-1]


def field_equal(kind: str, key: str, expected, got) -> bool:
    if expected in (None, "") and got in (None, ""):
        return True
    if key in {"full_name", "owner", "mrz_name"} or kind == "name":
        return names_equal(str(expected or ""), str(got or ""))
    if key in {"id_number"}:
        return digits_only(expected) == digits_only(got)
    if key in {"area_m2"}:
        try:
            return abs(float(expected) - float(got)) <= 0.05
        except (TypeError, ValueError):
            return False
    if key in {"metadata_sha256"}:
        return str(expected or "").lower().removeprefix("0x") == str(got or "").lower().removeprefix("0x")
    if key in {"address", "residence"}:
        from app.services.ocr.normalize import similar_address

        return similar_address(str(expected or ""), str(got or "")) or fold_case(expected) == fold_case(got)
    return fold_case(strip_diacritics(str(expected or ""))) == fold_case(strip_diacritics(str(got or "")))


def summarize(rows: list[dict], keys: Iterable[str]) -> dict:
    keys = list(keys)
    per: dict = {}
    for key in keys:
        vals = [r["match"][key] for r in rows if key in r["match"]]
        per[key] = {
            "n": len(vals),
            "correct": int(sum(vals)),
            "accuracy": (sum(vals) / len(vals)) if vals else None,
        }
    cers = [r["cer"] for r in rows if r.get("cer") is not None]
    return {
        "n": len(rows),
        "per_field": per,
        "mean_cer": statistics.mean(cers) if cers else None,
        "median_cer": statistics.median(cers) if cers else None,
    }
