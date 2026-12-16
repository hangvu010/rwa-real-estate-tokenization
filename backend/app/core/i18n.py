"""Request-scoped VI/EN localization driven by the `Accept-Language` header.

Default language is Vietnamese (`vi`). Any `Accept-Language` whose highest-priority
supported tag starts with `en` switches the request context to English (`en`).
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Iterator

from fastapi import Request

SUPPORTED_LANGS = ("vi", "en")
DEFAULT_LANG = "vi"

_lang_var: ContextVar[str] = ContextVar("rwa_accept_language", default=DEFAULT_LANG)


def normalize_lang(value: str | None) -> str:
    if not value:
        return DEFAULT_LANG
    cleaned = value.strip().lower()
    if cleaned.startswith("en"):
        return "en"
    return DEFAULT_LANG


def parse_accept_language(header: str | None) -> str:
    """Parse an HTTP `Accept-Language` header into `'vi'` or `'en'` (default `'vi'`)."""
    if not header or not header.strip():
        return DEFAULT_LANG

    candidates: list[tuple[float, int, str]] = []
    for idx, raw_part in enumerate(header.split(",")):
        part = raw_part.strip()
        if not part:
            continue
        pieces = [p.strip() for p in part.split(";")]
        tag = pieces[0].lower()
        q = 1.0
        for param in pieces[1:]:
            if param.lower().startswith("q="):
                try:
                    q = float(param[2:].strip())
                except ValueError:
                    q = 0.0
                break
        if q <= 0:
            continue
        candidates.append((q, -idx, tag))

    candidates.sort(reverse=True)
    for _q, _neg_idx, tag in candidates:
        if tag.startswith("en"):
            return "en"
        if tag.startswith("vi"):
            return "vi"
    return DEFAULT_LANG


def get_lang() -> str:
    return _lang_var.get()


def set_lang(lang: str | None) -> Token[str]:
    return _lang_var.set(normalize_lang(lang))


def reset_lang(token: Token[str]) -> None:
    _lang_var.reset(token)


@contextmanager
def use_lang(lang: str | None) -> Iterator[str]:
    token = set_lang(lang)
    try:
        yield get_lang()
    finally:
        reset_lang(token)


def tr(vi: str, en: str) -> str:
    """Return `en` when the active request language is English, otherwise `vi`."""
    return en if get_lang() == "en" else vi


async def accept_language_dependency(request: Request) -> None:
    """Optional FastAPI dependency mirror of the middleware for direct router mounting."""
    set_lang(parse_accept_language(request.headers.get("Accept-Language")))
