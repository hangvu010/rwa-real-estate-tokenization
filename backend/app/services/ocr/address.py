"""Fuzzy-normalize Vietnamese addresses against a bundled administrative-units list."""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from app.services.ocr.normalize import collapse, fold_case, strip_diacritics

DATA_PATH = Path(__file__).resolve().parent / "data" / "vn_admin_units.json"

# Common printed abbreviations on CCCD / GCN
_ABBREV = [
    (re.compile(r"\btp\.?\s*hcm\b", re.I), "thanh pho ho chi minh"),
    (re.compile(r"\btphcm\b", re.I), "thanh pho ho chi minh"),
    (re.compile(r"\btp\.?\s*", re.I), "thanh pho "),
    (re.compile(r"\bthanh\s*pho\b", re.I), "thanh pho"),
    (re.compile(r"\bq\.\s*", re.I), "quan "),
    (re.compile(r"\bquan\b", re.I), "quan"),
    (re.compile(r"\bp\.\s*", re.I), "phuong "),
    (re.compile(r"\bphuong\b", re.I), "phuong"),
    (re.compile(r"\bh\.\s*", re.I), "huyen "),
    (re.compile(r"\btx\.\s*", re.I), "thi xa "),
    (re.compile(r"\btt\.\s*", re.I), "thi tran "),
    (re.compile(r"\bx\.\s*", re.I), "xa "),
]


def _fold(s: str) -> str:
    return fold_case(strip_diacritics(s))


def _ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.95 if min(len(a), len(b)) >= 5 else 0.85
    return SequenceMatcher(None, a, b).ratio()


@lru_cache(maxsize=1)
def load_units() -> dict:
    raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    provinces = []
    for p in raw.get("provinces") or []:
        names = [p["name"], *(p.get("aliases") or [])]
        provinces.append({"name": p["name"], "keys": [_fold(n) for n in names if n]})
    units = []
    for u in raw.get("units") or []:
        names = [u["name"], *(u.get("aliases") or [])]
        units.append(
            {
                "name": u["name"],
                "province": u.get("province"),
                "keys": [_fold(n) for n in names if n],
            }
        )
    return {"meta": {k: raw.get(k) for k in ("source", "source_urls", "retrieved")}, "provinces": provinces, "units": units}


def _expand(segment: str) -> str:
    s = _fold(segment)
    for pat, repl in _ABBREV:
        s = pat.sub(repl, s)
    return collapse(s)


def _best(needle: str, items: list[dict], *, key="keys", threshold=0.82) -> dict | None:
    needle = collapse(needle)
    if not needle:
        return None
    best, score = None, 0.0
    for item in items:
        for k in item[key]:
            r = _ratio(needle, k)
            if r > score:
                best, score = item, r
    if score >= threshold:
        return best
    return None


def normalize_address(text: str | None) -> dict:
    """Return ``{raw, canonical, province, unit, matched, score}``.

    Street-level tokens (house number, street name) are preserved; only the
    administrative tail is rewritten to the official bundled name when a
    confident fuzzy match exists.
    """
    raw = collapse(text)
    out = {
        "raw": raw or None,
        "canonical": raw or None,
        "province": None,
        "unit": None,
        "matched": False,
        "score": 0.0,
    }
    if not raw:
        return out
    data = load_units()
    parts = [collapse(p) for p in re.split(r",|;", raw) if collapse(p)]
    if not parts:
        return out

    province = None
    unit = None
    consumed: set[int] = set()

    # Prefer matching the last segment as a province
    for i in range(len(parts) - 1, -1, -1):
        cand = _best(_expand(parts[i]), data["provinces"], threshold=0.80)
        if cand:
            province = cand
            consumed.add(i)
            break
    # Remaining segments: ward/district (optionally scoped)
    scoped = [
        u
        for u in data["units"]
        if not province or not u.get("province") or u["province"] == province["name"]
    ]
    # Fall back to all units if scoped is empty
    pool = scoped or data["units"]
    for i in range(len(parts) - 1, -1, -1):
        if i in consumed:
            continue
        cand = _best(_expand(parts[i]), pool, threshold=0.84)
        if cand:
            unit = cand
            consumed.add(i)
            # If province still unknown, take the unit's province
            if not province and cand.get("province"):
                province = _best(_fold(cand["province"]), data["provinces"], threshold=0.8)
            break
        # A segment may contain both "P. X, Q. Y" already split; also try
        # "Phường X Quận Y" packed into one comma-part.
        tokens = _expand(parts[i])
        for u in pool:
            for k in u["keys"]:
                if k and k in tokens and len(k) >= 5:
                    unit = u
                    consumed.add(i)
                    break
            if unit:
                break
        if unit:
            break

    street = [parts[i] for i in range(len(parts)) if i not in consumed]
    tail = []
    if unit:
        tail.append(unit["name"])
    if province:
        tail.append(province["name"])
    if tail:
        canonical = ", ".join([*street, *tail]) if street else ", ".join(tail)
        out.update(
            {
                "canonical": canonical,
                "province": province["name"] if province else None,
                "unit": unit["name"] if unit else None,
                "matched": True,
                "score": 1.0 if province and unit else 0.85,
            }
        )
    return out
