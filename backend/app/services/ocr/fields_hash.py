"""Canonical keccak256 of confirmed extracted fields (off-chain record; EIP-712 message)."""

from __future__ import annotations

import json

from web3 import Web3

from app.services.ocr.normalize import collapse

# Stable field order for CCCD and legal documents. Missing keys become empty strings.
CCCD_KEYS = ("id_number", "full_name", "birth_date", "sex", "nationality", "residence")
LEGAL_KEYS = ("serial", "parcel_number", "map_sheet", "area_m2", "address", "owner", "metadata_sha256")


def canonical_payload(fields: dict, keys: tuple[str, ...] | list[str]) -> str:
    parts = []
    for key in keys:
        val = fields.get(key)
        if val is None:
            text = ""
        elif isinstance(val, float):
            text = f"{val:.4f}".rstrip("0").rstrip(".")
        else:
            text = collapse(str(val))
        parts.append(f"{key}={text}")
    return "|".join(parts)


def hash_fields(fields: dict, *, kind: str = "cccd") -> str:
    keys = LEGAL_KEYS if kind == "legal" else CCCD_KEYS
    payload = canonical_payload(fields, keys)
    return "0x" + Web3.keccak(text=payload).hex().removeprefix("0x")


def payload_json(fields: dict, keys: tuple[str, ...] | list[str]) -> str:
    out = {k: fields.get(k) for k in keys}
    return json.dumps(out, ensure_ascii=False, sort_keys=True)
