"""String helpers shared by CCCD, legal-doc comparison and field hashing."""

from __future__ import annotations

import re
import unicodedata


def nfc(text: str | None) -> str:
    return unicodedata.normalize("NFC", (text or "").strip())


def collapse(text: str | None) -> str:
    return re.sub(r"\s+", " ", nfc(text))


def fold_case(text: str | None) -> str:
    return collapse(text).casefold()


def strip_diacritics(text: str | None) -> str:
    """NFD then drop combining marks. Đ/đ become D/d."""
    raw = nfc(text).replace("Đ", "D").replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", raw)
    return collapse("".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn"))


def alnum_upper(text: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", strip_diacritics(text).upper())


def digits_only(text: str | None) -> str:
    return re.sub(r"\D+", "", text or "")


def parse_area(text: str | None) -> float | None:
    if text is None:
        return None
    raw = collapse(text).lower().replace("m²", "").replace("m2", "").replace(",", ".")
    raw = re.sub(r"[^\d.]", " ", raw)
    raw = collapse(raw)
    if not raw:
        return None
    try:
        return float(raw.split()[0])
    except ValueError:
        return None


def names_equal(a: str | None, b: str | None) -> bool:
    if not collapse(a) or not collapse(b):
        return False
    if fold_case(a) == fold_case(b):
        return True
    return fold_case(strip_diacritics(a)) == fold_case(strip_diacritics(b))


def similar_address(a: str | None, b: str | None) -> bool:
    """Loose address compare: folded, no punctuation, token containment."""
    def tokens(s: str) -> set[str]:
        cleaned = re.sub(r"[^\w\s]", " ", strip_diacritics(s).lower())
        return {t for t in cleaned.split() if len(t) > 1}

    ta, tb = tokens(a or ""), tokens(b or "")
    if not ta or not tb:
        return False
    inter = ta & tb
    return len(inter) >= min(3, min(len(ta), len(tb))) or ta <= tb or tb <= ta
