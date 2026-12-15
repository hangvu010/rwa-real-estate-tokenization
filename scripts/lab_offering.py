#!/usr/bin/env python3
"""Lab helper (scripts / e2e seeding): put tokens in wallets the P0 way, through an offering.

issuer dossier -> compliance legal review -> admin approves listing -> tokenize (fixed max supply)
-> offering scheduled on OfferingEscrow -> each holder subscribes -> hard cap reached -> finalize
-> settle (tokens minted to subscribers, retained tranche to the issuer, proceeds to the SPV).

Library:  issue(api, holders={"investorA": 600, "investorB": 300}, retained=100, title=..., symbol=...)
CLI:      API_URL=http://127.0.0.1:8000 python scripts/lab_offering.py --holder investorA=600 --retained 100
Prints / returns {"asset_id", "token_address", "dossier_id", "offering_id"}. Investor wallets sign
client-side through scripts/lab_wallet.py (no investor key reaches the backend)."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab_wallet  # noqa: E402

# Same keys as backend/app/services/workflow.py LEGAL_CHECKLIST.
LEGAL_CHECKLIST = ("original_certificate", "owner_matches", "land_use_plan", "no_dispute", "no_mortgage",
                   "tax_obligations")


class Api:
    def __init__(self, base: str, rpc: str | None = None, password: str = "lab"):
        self.base = base.rstrip("/")
        self.password = password
        self._tokens: dict[str, str] = {}
        self.rpc = rpc or os.environ.get("RPC_URL") or self.call("GET", "/health").get("rpc", "")

    def chain_time(self) -> datetime:
        """max(latest block time, wall clock): an Anvil clock moved forward by tests runs ahead."""
        req = urllib.request.Request(self.rpc, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getBlockByNumber",
                                                                "params": ["latest", False]}).encode(),
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            ts = int(json.load(r)["result"]["timestamp"], 16)
        return datetime.fromtimestamp(max(ts, int(time.time())), timezone.utc)

    def token(self, who: str) -> str:
        if who not in self._tokens:
            self._tokens[who] = self.call("POST", "/auth/login", None, {"username": who, "password": self.password})[
                "access_token"]
        return self._tokens[who]

    def as_(self, who: str, method: str, path: str, body=None):
        return self.call(method, path, self.token(who), body)

    def call(self, method, path, token=None, body=None, _extra=None, _hashes=()):
        headers = dict(_extra or {})
        data = None if body is None else json.dumps(body).encode()
        if body is not None:
            headers["content-type"] = "application/json"
        if token:
            headers["authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode()
            action = None
            if exc.code == 409:
                try:
                    action = lab_wallet.wallet_action(json.loads(detail).get("detail"))
                except ValueError:
                    action = None
            if action is None:
                raise SystemExit(f"{method} {path} -> {exc.code} {detail}") from exc
            extra = dict(_extra or {})
            if action["kind"] == "typed_data":
                extra["X-Wallet-Signature"] = lab_wallet.sign_typed(action["signer"], action["typed_data"])
                extra["X-Wallet-Deadline"] = str(action["deadline"])
                return self.call(method, path, token, body, extra, _hashes)
            tx_hash = lab_wallet.send_tx(self.rpc, action["tx"])
            if action.get("action_id"):
                return self.call("POST", f"/wallet/actions/{action['action_id']}/confirm", token, {"tx_hash": tx_hash})
            extra["X-Wallet-Tx"] = ",".join((*_hashes, tx_hash))
            return self.call(method, path, token, body, extra, (*_hashes, tx_hash))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(tzinfo=None).isoformat()


def approved_dossier(api: Api, *, title: str, max_supply: int, address: str = "12 Lam Sơn, Q.1, TP.HCM",
                     subtype: str = "apartment", area_m2: float = 84, valuation_raw: int | None = None,
                     description: str = "Tài sản tạo bởi lab_offering.py") -> dict:
    accounts = {a["username"]: a for a in api.call("GET", "/auth/accounts")}
    issuer = accounts["issuer"]
    d = api.as_("issuer", "POST", "/workflow/dossiers", {
        "title": title, "subtype": subtype, "address": address, "area_m2": area_m2,
        "description": description, "certificate_no": "CS " + secrets.token_hex(3).upper(),
        "certificate_sha256": secrets.token_hex(32), "max_supply_tokens": max_supply})
    api.as_("issuer", "PUT", f"/workflow/dossiers/{d['id']}/spv", {
        "name": f"SPV {title}"[:120], "enterprise_code": "03" + secrets.token_hex(4), "wallet_address": issuer["address"]})
    api.as_("issuer", "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": "submitted"})
    api.as_("compliance", "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": "legal_review"})
    api.as_("compliance", "PUT", f"/workflow/dossiers/{d['id']}/legal-review", {
        "legal_checklist": {k: {"passed": True} for k in LEGAL_CHECKLIST},
        "valuation_raw": str(valuation_raw or max_supply * 50 * 10**6),
        "valuation_valid_until": _iso(datetime.now(timezone.utc) + timedelta(days=90)), "spv_status": "registered"})
    api.as_("compliance", "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": "listing_review"})
    return api.as_("admin", "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": "approved"})


def issue(api: Api | str, *, holders: dict[str, int], retained: int = 0, title: str | None = None,
          symbol: str | None = None, price_raw: int = 50 * 10**6, extra_supply: int = 0, settle: bool = True,
          **dossier_fields) -> dict:
    """Run a whole offering that sells exactly sum(holders) tokens. `holders` are investor usernames."""
    api = Api(api) if isinstance(api, str) else api
    if not holders:
        raise ValueError("an offering needs at least one subscriber")
    symbol = symbol or "L" + secrets.token_hex(2).upper()
    title = title or f"Căn hộ lab {symbol}"
    sold = sum(holders.values())
    accounts = {a["username"]: a for a in api.call("GET", "/auth/accounts")}
    for name in ("issuer", *holders):
        api.as_("compliance", "POST", f"/kyc/whitelist/{accounts[name]['id']}?foreign=false&tier=2")
    d = approved_dossier(api, title=title, max_supply=sold + retained + extra_supply, **dossier_fields)
    t = api.as_("issuer", "POST", f"/workflow/dossiers/{d['id']}/tokenize", {"symbol": symbol})
    now = api.chain_time()
    o = api.as_("issuer", "POST", f"/workflow/dossiers/{d['id']}/offerings", {
        "price_raw": str(price_raw), "soft_cap_tokens": sold, "hard_cap_tokens": sold, "min_purchase_tokens": 1,
        "tier1_max_tokens": sold, "tier2_max_tokens": sold, "opens_at": _iso(now + timedelta(seconds=3)),
        "closes_at": _iso(now + timedelta(days=7)), "fee_bps": 0, "retained_tokens": retained,
        "retained_lockup_days": 0})
    api.as_("issuer", "POST", f"/workflow/offerings/{o['id']}/transitions", {"to": "scheduled"})
    for name, amount in holders.items():  # also mines blocks, so the chain clock passes opensAt
        api.as_(name, "POST", "/usdc/faucet", {"amount": str(min(amount * price_raw, 1_000_000 * 10**6))})
    for _ in range(60):
        if api.as_("issuer", "GET", f"/offerings/{o['id']}")["state"] == "open":
            break
        time.sleep(1)
    for name, amount in holders.items():
        api.as_(name, "POST", f"/offerings/{o['id']}/subscribe", {"amount": str(amount)})
    api.as_("issuer", "POST", f"/offerings/{o['id']}/finalize")
    if settle:
        for _ in range(20):
            if api.as_("issuer", "POST", f"/offerings/{o['id']}/settle", {"max_count": 200})["offering"]["settled"]:
                break
    return {"asset_id": t["real_estate_id"], "token_address": t["token_address"], "dossier_id": d["id"],
            "offering_id": o["id"], "symbol": symbol}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--api", default=os.environ.get("API_URL", "http://127.0.0.1:8000"))
    ap.add_argument("--holder", action="append", default=[], help="investor=tokens (repeatable)")
    ap.add_argument("--retained", type=int, default=0)
    ap.add_argument("--title")
    ap.add_argument("--symbol")
    a = ap.parse_args()
    holders = {k: int(v) for k, v in (h.split("=", 1) for h in a.holder)} or {"investorA": 10}
    print(json.dumps(issue(a.api, holders=holders, retained=a.retained, title=a.title, symbol=a.symbol)))


if __name__ == "__main__":
    main()
