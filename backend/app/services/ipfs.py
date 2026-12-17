"""Local Kubo (IPFS) HTTP API. Loopback only — no Pinata or public gateway."""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings
from app.core.i18n import tr

_CID_RE = re.compile(r"^(?:Qm[1-9A-HJ-NP-Za-km-z]{44}|baf[a-z2-7]{20,})$")


class IpfsUnavailable(Exception):
    """The local Kubo daemon is not reachable. API maps this to HTTP 503."""


class IpfsError(Exception):
    """Kubo answered with an error, or the URL is not a local API. HTTP 502."""


def _api_base() -> str:
    base = get_settings().ipfs_api_url.rstrip("/")
    parsed = urlparse(base)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "http" or host not in {"127.0.0.1", "localhost"}:
        raise IpfsError(
            tr(
                "Cấu hình kho lưu trữ hồ sơ không hợp lệ. Vui lòng liên hệ quản trị viên.",
                "Document storage configuration is invalid. Please contact the administrator.",
            )
        )
    return base


def _post(method: str, *, params: dict | None = None, files=None, timeout: float = 30.0) -> httpx.Response:
    base = _api_base()
    url = f"{base}/api/v0/{method}"
    try:
        response = httpx.post(
            url,
            params=params,
            files=files,
            timeout=httpx.Timeout(timeout, connect=2.0),
            follow_redirects=False,
        )
    except httpx.ConnectError as exc:
        raise IpfsUnavailable(
            tr(
                "Kho lưu trữ hồ sơ hiện đang ngoại tuyến. Vui lòng thử lại sau.",
                "Document storage service is currently offline. Please try again later.",
            )
        ) from exc
    except httpx.TimeoutException as exc:
        raise IpfsUnavailable(
            tr(
                "Kho lưu trữ hồ sơ không phản hồi kịp thời. Vui lòng thử lại sau.",
                "Document storage service timed out. Please try again later.",
            )
        ) from exc
    if response.status_code >= 400:
        raise IpfsError(
            tr(
                "Không thể xử lý yêu cầu với kho lưu trữ hồ sơ. Vui lòng thử lại sau.",
                "Document storage could not process the request. Please try again later.",
            )
        )
    return response


def is_up() -> bool:
    try:
        _post("id", timeout=2.0)
    except (IpfsUnavailable, IpfsError):
        return False
    return True


def add_bytes(data: bytes, filename: str) -> str:
    """Pin `data` on the local node and return the CIDv1."""
    if not filename or "/" in filename or "\\" in filename:
        filename = "file.bin"
    response = _post(
        "add",
        params={"cid-version": "1", "pin": "true", "hash": "sha2-256"},
        files={"file": (filename, data)},
    )
    line = response.text.strip().splitlines()[-1] if response.text.strip() else ""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise IpfsError(
            tr("Kho lưu trữ hồ sơ trả về dữ liệu không hợp lệ.", "Document storage returned an invalid response.")
        ) from exc
    cid = payload.get("Hash") or payload.get("hash") or ""
    if not _CID_RE.match(cid):
        raise IpfsError(
            tr("Kho lưu trữ hồ sơ trả về mã tài liệu không hợp lệ.", "Document storage returned an invalid document ID.")
        )
    return cid


def cat(cid: str) -> bytes:
    if not _CID_RE.match(cid):
        raise IpfsError(tr("Mã tài liệu không hợp lệ.", "Invalid document ID."))
    return _post("cat", params={"arg": cid}).content
