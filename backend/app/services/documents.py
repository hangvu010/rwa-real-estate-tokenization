"""Property metadata JSON on the local IPFS node, with the sha256 stored on AssetToken."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import PurePosixPath
from urllib.parse import quote, unquote

from app.core.i18n import tr
from app.models.db import PropertyDocument, RealEstate
from app.services import ipfs
from app.services.chain import asset_token, send_role_tx

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
ALLOWED_TYPES = {"apartment", "land", "house", "building"}


def canonical_metadata(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def metadata_payload(asset: RealEstate, docs: list[PropertyDocument]) -> dict:
    return {
        "name": asset.title,
        "description": asset.description or "",
        "asset_type": asset.subtype,
        "location": asset.location,
        "area_m2": asset.area_m2,
        "legal_status": asset.legal_status or "",
        "symbol": asset.symbol,
        "documents": [
            {
                "name": doc.filename,
                "cid": doc.cid,
                "sha256": doc.sha256,
                "content_type": doc.content_type,
            }
            for doc in docs
        ],
    }


def pin_metadata(asset: RealEstate, docs: list[PropertyDocument]) -> tuple[str, str, bytes]:
    """Returns (cid, ipfs_uri, sha256_bytes) of the canonical metadata JSON."""
    blob = canonical_metadata(metadata_payload(asset, docs))
    digest = hashlib.sha256(blob).digest()
    cid = ipfs.add_bytes(blob, f"asset-{asset.id or 'new'}-meta.json")
    return cid, f"ipfs://{cid}", digest


def publish_metadata(asset: RealEstate, docs: list[PropertyDocument], issuer, db) -> str:
    cid, uri, digest = pin_metadata(asset, docs)
    token = asset_token(asset.token_address)
    tx_hash = send_role_tx(
        role="issuer",
        user_id=issuer.id,
        action="setMetadata",
        contract_name="AssetToken",
        fn=token.functions.setMetadata(uri, digest),
        db=db,
    )
    asset.metadata_uri = uri
    asset.metadata_cid = cid
    asset.metadata_sha256 = "0x" + digest.hex()
    return tx_hash


def safe_filename(name: str | None) -> str:
    base = PurePosixPath(name or "document").name.replace("\\", "_").strip() or "document"
    return base[:200]


def content_disposition(filename: str) -> str:
    """RFC 6266 header. The whole value is latin-1, which is what Starlette sends.

    Vietnamese names such as ``sổ hồng căn hộ.pdf`` cannot go in ``filename=""``.
    They are percent-encoded in ``filename*`` (RFC 5987). ``filename`` is an ASCII fallback.
    """
    original = (filename or "document").replace("\r", " ").replace("\n", " ").strip() or "document"
    folded = original.replace("đ", "d").replace("Đ", "D")
    ascii_chars: list[str] = []
    for ch in unicodedata.normalize("NFKD", folded):
        if unicodedata.combining(ch):
            continue
        if 32 <= ord(ch) < 127 and ch not in {'"', "\\", ";"}:
            ascii_chars.append(ch)
        else:
            ascii_chars.append("_")
    fallback = "".join(ascii_chars).strip(" .") or "document"
    value = f"attachment; filename=\"{fallback[:180]}\"; filename*=UTF-8''{quote(original, safe='')}"
    value.encode("latin-1")
    return value


def filename_from_content_disposition(header: str) -> str:
    """Decode ``filename*`` (UTF-8 percent-encoding), then the ASCII ``filename``."""
    star = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)", header, re.IGNORECASE)
    if star:
        raw = star.group(1).strip().strip('"')
        try:
            name = unquote(raw)
        except Exception:
            name = ""
        if name:
            return name
    plain = re.search(r'filename\s*=\s*"([^"]*)"|filename\s*=\s*([^;]+)', header, re.IGNORECASE)
    if plain:
        return (plain.group(1) or plain.group(2) or "").strip()
    return ""


def _hash_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _onchain_hash(raw) -> bytes:
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw)
    text = str(raw)
    if text.startswith("0x"):
        text = text[2:]
    return bytes.fromhex(text)


def verification(asset: RealEstate) -> dict:
    """Compare IPFS bytes to the hash stored on the token. Never raises if the daemon is down."""
    token = asset_token(asset.token_address)
    onchain_uri = token.functions.metadataURI().call()
    onchain_hash = _onchain_hash(token.functions.metadataHash().call())
    cid = onchain_uri[len("ipfs://") :] if isinstance(onchain_uri, str) and onchain_uri.startswith("ipfs://") else ""
    result: dict = {
        "onchain_uri": onchain_uri,
        "onchain_sha256": "0x" + onchain_hash.hex(),
        "metadata_cid": cid,
        "status": "missing",
        "computed_sha256": None,
        "metadata": None,
        "documents": [],
        "error": None,
    }
    if not cid or onchain_hash == bytes(32):
        result["error"] = tr(
            "Tài sản chưa có thông tin hồ sơ xác thực.",
            "This asset does not have verified document metadata yet.",
        )
        return result
    try:
        blob = ipfs.cat(cid)
    except ipfs.IpfsUnavailable as exc:
        result["status"] = "unavailable"
        result["error"] = str(exc)
        return result
    except ipfs.IpfsError as exc:
        result["status"] = "unavailable"
        result["error"] = str(exc)
        return result

    computed = hashlib.sha256(blob).digest()
    result["computed_sha256"] = "0x" + computed.hex()
    result["status"] = "verified" if computed == onchain_hash else "mismatch"
    try:
        meta = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        result["error"] = tr(
            "Dữ liệu mô tả hồ sơ không đúng định dạng JSON.",
            "Document metadata is not valid JSON.",
        )
        return result
    if not isinstance(meta, dict):
        result["error"] = tr(
            "Dữ liệu mô tả hồ sơ không hợp lệ.",
            "Document metadata has an invalid structure.",
        )
        return result
    result["metadata"] = meta

    checked = []
    for doc in meta.get("documents") or []:
        if not isinstance(doc, dict):
            continue
        item = {
            "name": doc.get("name"),
            "cid": doc.get("cid"),
            "sha256": doc.get("sha256"),
            "content_type": doc.get("content_type"),
            "status": "unavailable",
        }
        expect = str(doc.get("sha256") or "").lower().removeprefix("0x")
        doc_cid = str(doc.get("cid") or "")
        try:
            file_bytes = ipfs.cat(doc_cid)
        except (ipfs.IpfsUnavailable, ipfs.IpfsError) as exc:
            item["error"] = str(exc)
        else:
            got = _hash_hex(file_bytes)
            item["status"] = "verified" if got == expect else "mismatch"
            item["size_bytes"] = len(file_bytes)
        checked.append(item)
    result["documents"] = checked
    return result
