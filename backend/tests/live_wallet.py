"""Live-test helpers for the non-custodial lab (LAB_CUSTODIAL_SIGNING=false).

The demo lab lets investors sign in their own wallet: when an endpoint needs an investor
transaction or EIP-712 signature it answers 409 wallet_action_required. `call_with_wallet`
completes that the way the browser / E2E `apiWithWallet` does: sign with the lab private key of
the prepared signer, send the transaction (or attach the signature) and retry.

`legacy_transfer` moves legacy-asset tokens straight on chain, signed by the lab key of the
sender. It replaces POST /assets/{id}/transfer in fixture setup, because off-market P2P transfers
are disabled by default (P2-04) and the free-mint API was removed.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from eth_account import Account
from web3 import Web3

from app.core.config import LAB_DEFAULTS, get_settings
from app.services.chain import load_abi

API = os.environ.get("LAB_API_URL", "http://127.0.0.1:8000")


def _w3() -> Web3:
    s = get_settings()
    return Web3(Web3.HTTPProvider(s.chain_rpc_url or s.anvil_rpc_url))


def lab_key_for(address: str) -> str | None:
    """Private key of a public lab account (Anvil defaults, extra lab wallets, board, appraisers)."""
    want = address.lower()
    keys: list[str] = []
    for name in ("admin_private_key", "issuer_private_key", "compliance_private_key", "investor_a_private_key",
                 "investor_b_private_key", "extra_lab_keys", "board_private_keys", "appraiser_private_keys"):
        keys += [k.strip() for k in LAB_DEFAULTS.get(name, "").split(",") if k.strip()]
    for k in keys:
        if Account.from_key(k).address.lower() == want:
            return k
    # Registered test investors use a key derived from their username in some suites; not handled here.
    return None


def _raw_call(method: str, path: str, body, token: str | None, extra: dict[str, str]):
    headers = {"content-type": "application/json", **extra}
    if token:
        headers["authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"{API}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        raw = exc.read() or b"{}"
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"detail": raw.decode(errors="replace")}


def call_with_wallet(method: str, path: str, body=None, token: str | None = None, keys: dict[str, str] | None = None):
    """Same contract as the suites' `_call`, but completes 409 wallet_action_required client-side.

    `keys` maps lowercase address -> private key for wallets that are not public lab defaults.
    If the signer key is unknown, the 409 is returned unchanged.
    """
    tx_hashes: list[str] = []
    sig: str | None = None
    deadline: str | None = None
    w3 = None
    for _ in range(8):
        extra: dict[str, str] = {}
        if tx_hashes:
            extra["X-Wallet-Tx"] = ",".join(tx_hashes)
        if sig:
            extra["X-Wallet-Signature"] = sig
        if deadline is not None:
            extra["X-Wallet-Deadline"] = deadline
        status, res = _raw_call(method, path, body, token, extra)
        detail = res.get("detail") if isinstance(res, dict) else None
        if status != 409 or not isinstance(detail, dict) or detail.get("code") != "wallet_action_required":
            return status, res
        if detail.get("kind") == "typed_data" and detail.get("typed_data"):
            signer = (detail.get("signer") or "").lower()
            key = (keys or {}).get(signer) or lab_key_for(signer)
            if not key:
                return status, res
            td = detail["typed_data"]
            signed = Account.sign_typed_data(key, full_message={
                "types": td["types"], "primaryType": td.get("primaryType") or next(
                    k for k in td["types"] if k != "EIP712Domain"),
                "domain": td["domain"], "message": td["message"]})
            sig = signed.signature.hex()
            if not sig.startswith("0x"):
                sig = "0x" + sig
            deadline = str(detail.get("deadline") or "")
            continue
        if detail.get("kind") == "tx" and detail.get("tx"):
            tx = detail["tx"]
            key = (keys or {}).get(tx["from"].lower()) or lab_key_for(tx["from"])
            if not key:
                return status, res
            w3 = w3 or _w3()
            acct = Account.from_key(key)
            sent = {
                "from": acct.address,
                "to": Web3.to_checksum_address(tx["to"]),
                "data": tx.get("data") or "0x",
                "value": int(tx.get("value") or 0, 16) if isinstance(tx.get("value"), str) else int(tx.get("value") or 0),
                "nonce": w3.eth.get_transaction_count(acct.address, "pending"),
                "chainId": w3.eth.chain_id,
            }
            if tx.get("gas"):
                sent["gas"] = int(tx["gas"], 16) if isinstance(tx["gas"], str) else int(tx["gas"])
            else:
                sent["gas"] = int(w3.eth.estimate_gas(sent) * 1.3)
            if tx.get("maxFeePerGas"):
                sent["maxFeePerGas"] = int(tx["maxFeePerGas"], 16)
                sent["maxPriorityFeePerGas"] = int(tx.get("maxPriorityFeePerGas") or tx["maxFeePerGas"], 16)
            else:
                sent["gasPrice"] = int(tx["gasPrice"], 16) if tx.get("gasPrice") else w3.eth.gas_price
            h = w3.eth.send_raw_transaction(acct.sign_transaction(sent).raw_transaction)
            rc = w3.eth.wait_for_transaction_receipt(h, timeout=120)
            assert rc.status == 1, f"wallet tx reverted: {h.hex()}"
            hx = h.hex() if h.hex().startswith("0x") else "0x" + h.hex()
            if detail.get("action_id"):
                return call_with_wallet("POST", f"/wallet/actions/{detail['action_id']}/confirm", {"tx_hash": hx}, token, keys)
            tx_hashes.append(hx)
            continue
        return status, res
    return status, res


def legacy_transfer(token_address: str, sender_key: str, to: str, amount: int) -> tuple[int, dict]:
    """AssetToken.transfer(to, amount) signed by `sender_key`, shaped like the API response.

    Returns (200, {...}) on success, or (400, {"detail": <revert text/selector>}) on revert, so
    tests that expect a compliance revert keep checking the same selector.
    """
    w3 = _w3()
    acct = Account.from_key(sender_key)
    token = w3.eth.contract(address=Web3.to_checksum_address(token_address), abi=load_abi("AssetToken"))
    fn = token.functions.transfer(Web3.to_checksum_address(to), int(amount))
    try:
        fn.call({"from": acct.address})
    except Exception as exc:  # noqa: BLE001 - compliance revert
        return 400, {"detail": str(exc)}
    tx = fn.build_transaction({
        "from": acct.address, "nonce": w3.eth.get_transaction_count(acct.address, "pending"),
        "chainId": w3.eth.chain_id, "gas": 400_000, "gasPrice": w3.eth.gas_price})
    h = w3.eth.send_raw_transaction(acct.sign_transaction(tx).raw_transaction)
    rc = w3.eth.wait_for_transaction_receipt(h, timeout=120)
    hx = h.hex() if h.hex().startswith("0x") else "0x" + h.hex()
    if rc.status != 1:
        return 400, {"detail": f"transfer reverted {hx}"}
    return 200, {"token_address": token_address, "from": acct.address, "to": to, "amount": str(amount), "tx_hash": hx}


