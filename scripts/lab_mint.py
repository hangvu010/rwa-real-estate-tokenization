#!/usr/bin/env python3
"""Lab-only fixture supply for LEGACY assets (created by POST /assets, before P0 sales v2).

The product no longer has a free-mint API or screen: new assets get supply only from
OfferingEscrow (scripts/lab_offering.py). Demos of legacy features (PrimarySale, governance,
valuation, AML) still mint their fixture tokens here, straight on chain, with the public Anvil
issuer key (ISSUER_ROLE on legacy AssetFactory tokens).

  python scripts/lab_mint.py <token> <to> <amount_raw> [--rpc URL]"""

from __future__ import annotations

import argparse
import json
import os
import urllib.request

from eth_account import Account

ISSUER_KEY = os.environ.get("LAB_ISSUER_KEY", "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d")
MINT_SELECTOR = "0x40c10f19"  # mint(address,uint256)


def _rpc(rpc: str, method: str, params: list):
    req = urllib.request.Request(rpc, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                                       "params": params}).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.load(r)
    if "error" in out:
        raise SystemExit(f"{method}: {out['error']}")
    return out["result"]


def mint(rpc: str, token: str, to: str, amount: int) -> str:
    acct = Account.from_key(ISSUER_KEY)
    data = MINT_SELECTOR + to.lower().removeprefix("0x").rjust(64, "0") + hex(int(amount))[2:].rjust(64, "0")
    tx = {"to": token, "data": data, "value": 0, "gas": 300_000, "gasPrice": int(_rpc(rpc, "eth_gasPrice", []), 16),
          "nonce": int(_rpc(rpc, "eth_getTransactionCount", [acct.address, "pending"]), 16),
          "chainId": int(_rpc(rpc, "eth_chainId", []), 16)}
    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    h = _rpc(rpc, "eth_sendRawTransaction", ["0x" + bytes(raw).hex().removeprefix("0x")])
    import time

    for _ in range(240):
        rc = _rpc(rpc, "eth_getTransactionReceipt", [h])
        if rc:
            if int(rc["status"], 16) != 1:
                raise SystemExit(f"mint reverted: {h}")
            return h
        time.sleep(0.5)
    raise SystemExit(f"mint not mined: {h}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("token")
    ap.add_argument("to")
    ap.add_argument("amount", type=int)
    ap.add_argument("--rpc", default=os.environ.get("RPC_URL", "http://127.0.0.1:8545"))
    a = ap.parse_args()
    print(mint(a.rpc, a.token, a.to, a.amount))
