"""Non-custodial signing for investors.

The backend never holds an investor key (outside the lab fallback LAB_CUSTODIAL_SIGNING). When an
endpoint reaches a transaction or an EIP-712 signature that belongs to an investor, it raises
WalletActionRequired; the API answers HTTP 409 with `detail.code = "wallet_action_required"` and
the unsigned transaction (`kind = "tx"`) or the typed data (`kind = "typed_data"`). The browser
wallet signs and the UI either

- retries the same request with `X-Wallet-Tx: <hash>` (or `X-Wallet-Signature` + `X-Wallet-Deadline`),
  for steps whose checks still hold after mining (approvals, cancel, faucet, votes, signatures), or
- calls `POST /wallet/actions/{action_id}/confirm {tx_hash}` when the 409 carries an `action_id`:
  the backend checks the mined transaction is exactly the prepared one, then runs that action's
  finalizer (indexing, notifications, receipts) and answers like the original endpoint.

A submitted transaction is accepted only if it was sent by the user's address to the prepared
contract with the prepared calldata, succeeded, and was not used before (audit_signs.tx_hash).
"""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from typing import Callable
from uuid import uuid4

from fastapi import Request
from web3 import Web3

from app.core.i18n import tr
from app.services.chain import ChainError, _revert_text, expected_chain_id, fee_fields, friendly_revert, get_web3

log = logging.getLogger("rwa.wallet")

_tx_hashes: ContextVar[tuple[str, ...]] = ContextVar("wallet_tx_hashes", default=())
_signature: ContextVar[tuple[str | None, int | None]] = ContextVar("wallet_signature", default=(None, None))

# kind -> finalizer(db, user, tx_hash, context) -> response body of the original endpoint
FINALIZERS: dict[str, Callable] = {}


class WalletActionRequired(Exception):
    """The investor must sign this in their own wallet. Mapped to HTTP 409 by app.main."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("message", "wallet_action_required"))
        self.payload = payload


def finalizer(kind: str):
    def _reg(fn):
        FINALIZERS[kind] = fn
        return fn

    return _reg


def set_request_context(tx_hashes: tuple[str, ...], signature: str | None, deadline: int | None) -> None:
    _tx_hashes.set(tuple(tx_hashes))
    _signature.set((signature, deadline))


async def wallet_headers(request: Request) -> None:
    """App-wide dependency: copy the wallet headers into the request context."""
    raw = request.headers.get("X-Wallet-Tx", "")
    hashes = tuple(h.strip() for h in raw.split(",") if h.strip())[:8]
    sig = request.headers.get("X-Wallet-Signature") or None
    dl = request.headers.get("X-Wallet-Deadline") or None
    set_request_context(hashes, sig, int(dl) if dl and dl.isdigit() else None)


def submitted_tx_hashes() -> tuple[str, ...]:
    return _tx_hashes.get()


def submitted_signature() -> tuple[str | None, int | None]:
    return _signature.get()


def _hex(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    if hasattr(value, "hex") and not isinstance(value, str):
        h = value.hex()
        return h if h.startswith("0x") else "0x" + h
    return str(value)


def tx_request(fn, sender: str) -> dict:
    """The unsigned transaction for eth_sendTransaction. Estimating gas first turns a revert into
    the same friendly 400 the custodial path gives, before the wallet pops up."""
    w3 = get_web3()
    sender = Web3.to_checksum_address(sender)
    chain_id = expected_chain_id(w3)
    data = fn._encode_transaction_data()
    base = {"from": sender, "chainId": chain_id, **fee_fields(w3)}
    try:
        estimated = int(fn.estimate_gas(base))
    except Exception as exc:  # noqa: BLE001
        text = _revert_text(exc)
        friendly = friendly_revert(text)
        if not friendly:
            log.warning("unmapped wallet tx revert during gas estimation: %s", text)
        raise ChainError(
            friendly
            or tr(
                "Giao dịch không thể thực hiện. Vui lòng kiểm tra lại thông tin và thử lại.",
                "Transaction could not be completed. Please review the details and try again.",
            )
        ) from exc
    tx = {
        "from": sender,
        "to": Web3.to_checksum_address(fn.address),
        "data": data,
        "value": "0x0",
        "chainId": hex(chain_id),
        "gas": hex(int(estimated * 1.3) + 50_000),
    }
    fees = fee_fields(w3)
    for k, v in fees.items():
        tx[k] = hex(int(v))
    return tx


def _same(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and str(a).lower() == str(b).lower()


def _already_used(db, tx_hash: str) -> bool:
    from app.models.db import AuditSign

    return db.query(AuditSign).filter(AuditSign.tx_hash == tx_hash).first() is not None


def verify_submitted(db, *, sender: str, to: str, data: str, candidates: tuple[str, ...]):
    """First candidate hash whose transaction is exactly (sender, to, data) and unused.
    Returns (tx_hash, receipt) or None. A matching but reverted transaction raises ChainError."""
    w3 = get_web3()
    for h in candidates:
        h = h if h.startswith("0x") else "0x" + h
        if _already_used(db, h):
            continue
        try:
            tx = w3.eth.get_transaction(h)
        except Exception:  # noqa: BLE001 - unknown hash: not ours
            continue
        if not (_same(tx.get("from"), sender) and _same(tx.get("to"), to) and _same(_hex(tx.get("input")), data)):
            continue
        receipt = w3.eth.wait_for_transaction_receipt(h, timeout=120, poll_latency=0.25)
        if int(receipt["status"]) != 1:
            log.warning("wallet transaction reverted: %s", h)
            raise ChainError(
                tr(
                    "Giao dịch từ ví không thành công. Vui lòng thử lại.",
                    "Your wallet transaction did not succeed. Please try again.",
                )
            )
        return h, receipt
    return None


def require_tx(db, *, fn, sender: str, action: str, contract_name: str, user_id: int | None,
               wallet_action: tuple[str, dict] | None) -> None:
    """Raise WalletActionRequired for this call (stores a WalletAction when it has a finalizer)."""
    from app.models.db import WalletAction

    tx = tx_request(fn, sender)
    payload = {
        "code": "wallet_action_required",
        "kind": "tx",
        "action": action,
        "contract": contract_name,
        "tx": tx,
        "action_id": None,
        "message": tr(
            f"Vui lòng ký xác nhận giao dịch bằng ví của bạn ({tx['from']}).",
            f"Please sign and confirm this transaction in your wallet ({tx['from']}).",
        ),
    }
    if wallet_action is not None:
        kind, ctx = wallet_action
        row = WalletAction(
            public_id=uuid4().hex,
            user_id=user_id,
            kind=kind,
            action=action,
            contract=contract_name,
            from_address=tx["from"],
            to_address=tx["to"],
            data=tx["data"],
            context_json=json.dumps(ctx),
        )
        db.add(row)
        db.commit()
        payload["action_id"] = row.public_id
    raise WalletActionRequired(payload)


def wallet_safe_typed(typed: dict) -> dict:
    """Copy of EIP-712 typed data a browser wallet can JSON.parse without losing precision.

    Wallets parse the typed data as JSON, where numbers above 2**53 lose digits (and ethers
    refuses them), so every integer in `message` is sent as a decimal string, which EIP-712
    wallets accept for uint fields. The signature is verified against the original values.
    """
    out = dict(typed)
    out["message"] = {
        k: (str(v) if isinstance(v, int) and not isinstance(v, bool) else v)
        for k, v in (typed.get("message") or {}).items()
    }
    return out


def require_typed_signature(typed: dict, signer: str) -> None:
    raise WalletActionRequired(
        {
            "code": "wallet_action_required",
            "kind": "typed_data",
            "signer": Web3.to_checksum_address(signer),
            "typed_data": wallet_safe_typed(typed),
            "deadline": int(typed.get("message", {}).get("deadline") or 0),
            "action_id": None,
            "message": tr(
                "Vui lòng ký xác nhận số bằng ví của bạn.",
                "Please sign the digital confirmation in your wallet.",
            ),
        }
    )
