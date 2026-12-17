"""ValuationOracle access: EIP-712 Appraisal typed data, lab appraiser keys, relay, chain reads."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass

from eth_account import Account
from eth_account.messages import encode_typed_data
from web3 import Web3

from app.core.config import get_settings
from app.core.i18n import tr
from app.services.chain import contract, expected_chain_id, get_web3, load_deployments

APPRAISAL_FIELDS = [
    {"name": "asset", "type": "address"},
    {"name": "valueUSDC", "type": "uint256"},
    {"name": "aiEstimateUSDC", "type": "uint256"},
    {"name": "aiLowUSDC", "type": "uint256"},
    {"name": "aiHighUSDC", "type": "uint256"},
    {"name": "modelHash", "type": "bytes32"},
    {"name": "reportHash", "type": "bytes32"},
    {"name": "reportCid", "type": "string"},
    {"name": "issuedAt", "type": "uint64"},
    {"name": "validUntil", "type": "uint64"},
    {"name": "nonce", "type": "uint256"},
]
DOMAIN_FIELDS = [
    {"name": "name", "type": "string"},
    {"name": "version", "type": "string"},
    {"name": "chainId", "type": "uint256"},
    {"name": "verifyingContract", "type": "address"},
]
APPRAISER_ROLE = Web3.keccak(text="APPRAISER_ROLE")
UINT_FIELDS = ("valueUSDC", "aiEstimateUSDC", "aiLowUSDC", "aiHighUSDC", "issuedAt", "validUntil", "nonce")


class OracleError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def cs(addr: str) -> str:
    return Web3.to_checksum_address(addr)


def available() -> bool:
    return bool(load_deployments().get("ValuationOracle"))


def oracle():
    if not available():
        raise OracleError(
            tr(
                "Hệ thống ghi nhận thẩm định giá chưa khả dụng trên môi trường này.",
                "The valuation registry service is not available on this environment yet.",
            ),
            409,
        )
    return contract("ValuationOracle")


@dataclass(frozen=True)
class LabAppraiser:
    index: int
    label: str
    address: str
    key: str


def lab_appraisers() -> list[LabAppraiser]:
    keys = [k.strip() for k in get_settings().appraiser_private_keys.split(",") if k.strip()]
    return [LabAppraiser(i, f"Thẩm định viên {i + 1}", Account.from_key(k).address, k) for i, k in enumerate(keys)]


def lab_label(address: str) -> str | None:
    for a in lab_appraisers():
        if a.address.lower() == address.lower():
            return a.label
    return None


def vnd_to_usdc_raw(vnd: int | float) -> int:
    rate = int(get_settings().valuation_vnd_per_usdc)
    return int(round(float(vnd) * 10**6 / rate))


def head_timestamp() -> int:
    return int(get_web3().eth.get_block("latest")["timestamp"])


def message(row) -> dict:
    """Appraisal row (ORM) -> EIP-712 message with Python ints."""
    return {
        "asset": cs(row.asset_address),
        "valueUSDC": int(row.value_usdc),
        "aiEstimateUSDC": int(row.ai_estimate_usdc),
        "aiLowUSDC": int(row.ai_low_usdc),
        "aiHighUSDC": int(row.ai_high_usdc),
        "modelHash": row.model_hash,
        "reportHash": row.report_hash,
        "reportCid": row.report_cid or "",
        "issuedAt": int(row.issued_at),
        "validUntil": int(row.valid_until),
        "nonce": int(row.nonce),
    }


def typed_data(msg: dict, oracle_address: str | None = None, chain_id: int | None = None) -> dict:
    # Offline-safe when both are passed (unit tests encode without an RPC).
    cid = int(chain_id if chain_id is not None else expected_chain_id(get_web3()))
    verifying = cs(oracle_address) if oracle_address else cs(oracle().address)
    return {
        "types": {"EIP712Domain": DOMAIN_FIELDS, "Appraisal": APPRAISAL_FIELDS},
        "primaryType": "Appraisal",
        "domain": {
            "name": "ValuationOracle",
            "version": "1",
            "chainId": cid,
            "verifyingContract": verifying,
        },
        "message": msg,
    }


def typed_data_json(td: dict) -> dict:
    """Same typed data with big integers as decimal strings (eth_signTypedData_v4, cast wallet sign --data)."""
    out = json.loads(json.dumps(td))
    out["message"] = {k: (str(v) if k in UINT_FIELDS else v) for k, v in td["message"].items()}
    return out


def digest(td: dict) -> str:
    """keccak256(0x1901 || domainSeparator || structHash): what ValuationOracle.appraisalDigest returns."""
    signable = encode_typed_data(full_message=td)
    return "0x" + bytes(Web3.keccak(b"\x19" + signable.version + signable.header + signable.body)).hex().removeprefix("0x")


def sign(td: dict, private_key: str) -> str:
    sig = Account.sign_message(encode_typed_data(full_message=td), private_key=private_key).signature
    return "0x" + bytes(sig).hex().removeprefix("0x")


def recover(td: dict, signature: str) -> str:
    return Account.recover_message(encode_typed_data(full_message=td), signature=signature)


def new_nonce() -> int:
    return secrets.randbits(64)


def report_bytes(report: dict) -> tuple[bytes, str]:
    raw = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return raw, "0x" + hashlib.sha256(raw).hexdigest()


def license_of(address: str) -> dict:
    lic_id, until, active = oracle().functions.license(cs(address)).call()
    return {"license_id": lic_id, "licensed_until": int(until), "active": bool(active)}


def params() -> dict:
    o = oracle()
    return {
        "address": o.address,
        "min_appraisers": int(o.functions.minAppraisers().call()),
        "max_spread_bps": int(o.functions.maxSpreadBps().call()),
        "max_validity_seconds": int(o.functions.maxValidity().call()),
    }


def latest(asset_address: str) -> dict | None:
    o = oracle()
    v = o.functions.latestValuation(cs(asset_address)).call()
    value, ai, issued, valid_until, recorded, n, flagged, model_hash, report_hash = v
    if int(value) == 0:
        return None
    now = head_timestamp()
    return {
        "value_usdc": str(value),
        "ai_estimate_usdc": str(ai),
        "issued_at": int(issued),
        "valid_until": int(valid_until),
        "recorded_at": int(recorded),
        "appraisers": int(n),
        "flagged": bool(flagged),
        "model_hash": "0x" + bytes(model_hash).hex(),
        "report_hash": "0x" + bytes(report_hash).hex(),
        "fresh": now <= int(valid_until),
        "count": int(o.functions.valuationCount(cs(asset_address)).call()),
        "deviation_from_ai_pct": round((int(value) - int(ai)) * 100 / int(ai), 1) if int(ai) else None,
    }


LOG_CHUNK = 2_000


def _get_logs_chunked(
    event,
    *,
    from_block: int = 0,
    to_block: int | str = "latest",
    argument_filters: dict | None = None,
) -> list:
    end = int(get_web3().eth.block_number) if to_block == "latest" else int(to_block)
    if end < from_block:
        return []
    logs: list = []
    kw = {"argument_filters": argument_filters} if argument_filters is not None else {}
    for lo in range(from_block, end + 1, LOG_CHUNK):
        hi = min(lo + LOG_CHUNK - 1, end)
        logs.extend(event.get_logs(from_block=lo, to_block=hi, **kw))
    return logs


def history(asset_address: str) -> list[dict]:
    """ValuationRecorded + AppraisalAccepted events of one asset, newest first (the chain is the history)."""
    o = oracle()
    asset = cs(asset_address)
    recorded = _get_logs_chunked(o.events.ValuationRecorded(), from_block=0, to_block="latest", argument_filters={"asset": asset})
    accepted = _get_logs_chunked(o.events.AppraisalAccepted(), from_block=0, to_block="latest", argument_filters={"asset": asset})
    by_tx: dict[str, list[dict]] = {}
    for ev in accepted:
        a = ev["args"]
        by_tx.setdefault(ev["transactionHash"].hex(), []).append(
            {
                "appraiser": a["appraiser"],
                "label": lab_label(a["appraiser"]),
                "nonce": str(a["nonce"]),
                "value_usdc": str(a["valueUSDC"]),
                "ai_estimate_usdc": str(a["aiEstimateUSDC"]),
                "ai_low_usdc": str(a["aiLowUSDC"]),
                "ai_high_usdc": str(a["aiHighUSDC"]),
                "model_hash": "0x" + bytes(a["modelHash"]).hex(),
                "report_hash": "0x" + bytes(a["reportHash"]).hex(),
                "report_cid": a["reportCid"],
            }
        )
    out = []
    w3 = get_web3()
    for ev in recorded:
        a = ev["args"]
        txh = ev["transactionHash"].hex()
        block = w3.eth.get_block(ev["blockNumber"])
        out.append(
            {
                "index": int(a["index"]),
                "value_usdc": str(a["valueUSDC"]),
                "ai_estimate_usdc": str(a["aiEstimateUSDC"]),
                "appraisers": int(a["appraisers"]),
                "flagged": bool(a["flagged"]),
                "valid_until": int(a["validUntil"]),
                "relayer": a["relayer"],
                "tx_hash": txh if txh.startswith("0x") else "0x" + txh,
                "block": int(ev["blockNumber"]),
                "timestamp": int(block["timestamp"]),
                "signed_by": by_tx.get(txh, []),
            }
        )
    out.sort(key=lambda r: -r["index"])
    return out


def registry() -> list[dict]:
    """Every address that ever held APPRAISER_ROLE (events), with its current licence state."""
    o = oracle()
    seen: dict[str, dict] = {}
    for ev in _get_logs_chunked(o.events.AppraiserAdded(), from_block=0, to_block="latest"):
        seen[ev["args"]["appraiser"]] = {}
    for lab in lab_appraisers():
        seen.setdefault(lab.address, {})
    out = []
    for addr in seen:
        has_role = bool(o.functions.hasRole(APPRAISER_ROLE, cs(addr)).call())
        lic = license_of(addr)
        status = "active" if lic["active"] else ("expired" if has_role else ("suspended" if lic["license_id"] else "unregistered"))
        out.append({"address": cs(addr), "label": lab_label(addr), "lab_key": lab_label(addr) is not None, "status": status, **lic})
    return out
