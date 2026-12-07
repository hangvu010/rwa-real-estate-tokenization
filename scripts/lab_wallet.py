"""A scripted stand-in for the investor's browser wallet (lab scripts and tests only).

The API answers HTTP 409 `wallet_action_required` when an investor must sign: an unsigned
transaction (`kind: tx`) or EIP-712 typed data (`kind: typed_data`). The web UI hands that to
MetaMask; scripts hand it to this module, which signs on the client side with the public lab key of
that address (Anvil mnemonic accounts #3..#9) and continues exactly like the frontend
(frontend/src/lib/api.ts): retry with X-Wallet-Tx / X-Wallet-Signature, or confirm at
/wallet/actions/{id}/confirm. The backend never sees these keys.
"""

from __future__ import annotations

import json
import time
import urllib.request

from eth_account import Account

# Public Foundry/Anvil test keys of the investor wallets (same as .env.example / besu/genesis.json).
LAB_INVESTOR_KEYS = [
    "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6",  # #3 investorA
    "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a",  # #4 investorB
    "0x8b3a350cf5c34c9194ca85829a2df0ec3153be0318b5e2d3348e872092edffba",  # #5..#9 self-registered
    "0x92db14e403b83dfe3df233f83dfa3a0d7096f21ca9b0d6d6b8d88b2b4ec1564e",
    "0x4bbbf85ce3377467afe5d46f804f221813b2bb87f24d81f60f1fcdbf7cbf4356",
    "0xdbda1821b80551c9d65939329250298aa3472ba22feea921c0cf5d620ea67b97",
    "0x2a871d0798f97d79848a013d4936a73bf4cc922c825d33c1cf7073dff6d409c6",
]
KEYS = {Account.from_key(k).address.lower(): k for k in LAB_INVESTOR_KEYS}


def wallet_action(detail) -> dict | None:
    return detail if isinstance(detail, dict) and detail.get("code") == "wallet_action_required" else None


def _rpc(rpc: str, method: str, params: list):
    req = urllib.request.Request(
        rpc, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"content-type": "application/json"},
    )
    with urllib.request.urlopen(req) as res:
        out = json.loads(res.read())
    if "error" in out:
        raise SystemExit(f"{method}: {out['error']}")
    return out["result"]


def send_tx(rpc: str, tx: dict) -> str:
    key = KEYS.get(tx["from"].lower())
    if not key:
        raise SystemExit(f"no lab wallet key for {tx['from']}")
    body = {
        "to": tx["to"],
        "data": tx["data"],
        "value": int(tx.get("value", "0x0"), 16),
        "gas": int(tx["gas"], 16),
        "chainId": int(tx["chainId"], 16),
        "nonce": int(_rpc(rpc, "eth_getTransactionCount", [tx["from"], "pending"]), 16),
    }
    if "gasPrice" in tx:
        body["gasPrice"] = int(tx["gasPrice"], 16)
    else:
        body["maxFeePerGas"] = int(tx.get("maxFeePerGas", "0x0"), 16)
        body["maxPriorityFeePerGas"] = int(tx.get("maxPriorityFeePerGas", "0x0"), 16)
    signed = Account.sign_transaction(body, key)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    h = _rpc(rpc, "eth_sendRawTransaction", ["0x" + bytes(raw).hex()])
    for _ in range(400):
        receipt = _rpc(rpc, "eth_getTransactionReceipt", [h])
        if receipt:
            if receipt["status"] != "0x1":
                raise SystemExit(f"wallet tx {h} reverted")
            return h
        time.sleep(0.3)
    raise SystemExit(f"wallet tx {h} not mined")


def sign_typed(signer: str, typed: dict) -> str:
    key = KEYS.get(signer.lower())
    if not key:
        raise SystemExit(f"no lab wallet key for {signer}")
    # The API sends uint values as decimal strings (JSON-safe for browser wallets); sign the numbers.
    fields = {f["name"]: f["type"] for f in typed["types"][typed["primaryType"]]}
    message = {
        k: int(v) if isinstance(v, str) and fields.get(k, "").startswith(("uint", "int")) else v
        for k, v in typed["message"].items()
    }
    typed = {**typed, "message": message}
    return "0x" + bytes(Account.sign_typed_data(key, full_message=typed).signature).hex()
