#!/usr/bin/env python3
"""Week-2 lab walkthrough against a running demo-up (Anvil or Besu + Kubo + API).

issuer creates a property and uploads a document -> mint -> primary sale to
investor A -> investor A lists on the marketplace -> investor B buys part,
then the rest -> balances and the on-chain sha256 check.

Then the on-chain compliance rules: investor B is a foreign investor, so the
foreign-ownership cap blocks a buy that would go over it; a lock-up blocks
investor A from moving tokens just bought in the primary sale until it is over.
On Anvil the clock is moved forward (evm_increaseTime). Besu has no cheat RPCs,
so there the lock-up is short (20 s) and the script waits for real blocks.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab_mint  # noqa: E402
import lab_wallet  # noqa: E402

API = os.environ.get("API_URL", "http://127.0.0.1:8000")
RPC = os.environ.get("RPC_URL", "")  # default: the RPC the API reports in /health
TOKEN = 10**18
USDC = 10**6
CHAIN = "anvil"
LOCKUP = 120


def call(method: str, path: str, token: str | None = None, body=None, raw: bytes | None = None,
         content_type: str | None = None, _extra: dict | None = None, _hashes: tuple = ()):
    """API call. Investor signing goes through scripts/lab_wallet.py, like MetaMask in the UI:
    a 409 wallet_action_required is signed client-side and retried / confirmed."""
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    headers = dict(_extra or {})
    if body is not None:
        headers["content-type"] = "application/json"
    if content_type:
        headers["content-type"] = content_type
    if token:
        headers["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{API}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as response:
            payload = response.read()
            if "application/json" in response.headers.get("content-type", ""):
                return json.loads(payload)
            return payload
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
        extra = {k: v for k, v in (_extra or {}).items()}
        if action["kind"] == "typed_data":
            extra["X-Wallet-Signature"] = lab_wallet.sign_typed(action["signer"], action["typed_data"])
            extra["X-Wallet-Deadline"] = str(action["deadline"])
            return call(method, path, token, body, raw, content_type, extra, _hashes)
        tx_hash = lab_wallet.send_tx(RPC or lab_chain()[1], action["tx"])
        print(f"   wallet {action['tx']['from'][:10]}… signed {action['action']} {tx_hash[:12]}…")
        if action.get("action_id"):
            return call("POST", f"/wallet/actions/{action['action_id']}/confirm", token, {"tx_hash": tx_hash})
        extra["X-Wallet-Tx"] = ",".join((*_hashes, tx_hash))
        return call(method, path, token, body, raw, content_type, extra, (*_hashes, tx_hash))


def expect_error(selector: str, method: str, path: str, token: str, body=None) -> str:
    """Call that must fail with HTTP 400 carrying the contract error `selector`."""
    try:
        call(method, path, token, body)
    except SystemExit as exc:
        text = str(exc)
        if " 400 " not in text or selector not in text:
            raise SystemExit(f"expected 400 with {selector}, got: {text}") from exc
        return json.loads(text.split(" 400 ", 1)[1])["detail"]
    raise SystemExit(f"{method} {path} should have been refused ({selector})")


def anvil_advance(seconds: int) -> None:
    """Move Anvil's clock forward and mine a block (lab only)."""
    for method, params in (("evm_increaseTime", [seconds]), ("evm_mine", [])):
        req = urllib.request.Request(
            RPC,
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
            headers={"content-type": "application/json"},
        )
        with urllib.request.urlopen(req) as response:
            json.loads(response.read())


def lab_chain() -> tuple[str, str]:
    """(chain name, rpc) of the running lab, from the API."""
    health = call("GET", "/health")
    return os.environ.get("CHAIN") or health.get("chain") or "anvil", RPC or health.get("rpc") or "http://127.0.0.1:8545"


def wait_lockup_over(asset_id: int, token: str, timeout: int = 90) -> None:
    """Besu: no clock cheats, poll until block time passes the lock-up."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if call("GET", f"/assets/{asset_id}", token)["rules"]["mine"]["locked"] == "0":
            return
        time.sleep(2)
    raise SystemExit("lock-up did not end in time")


def login(username: str) -> str:
    return call("POST", "/auth/login", body={"username": username, "password": "lab"})["access_token"]


def multipart(fields: dict, files: list[tuple[str, str, bytes, str]]) -> tuple[bytes, str]:
    boundary = "----ttcsweek2boundary"
    chunks: list[bytes] = []
    for key, value in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode()
        )
    for field, filename, data, mime in files:
        chunks.append(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {mime}\r\n\r\n"
            ).encode()
            + data
            + b"\r\n"
        )
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def main() -> None:
    global CHAIN, RPC, LOCKUP
    CHAIN, RPC = lab_chain()
    LOCKUP = 120 if CHAIN == "anvil" else 20
    print(f"chain {CHAIN} rpc {RPC}")
    print("==> health")
    health = call("GET", "/health")
    print(health)
    if not health.get("ipfs"):
        raise SystemExit("IPFS daemon is not up. Run make demo-up after bash scripts/install-kubo.sh")

    investor_a = login("investorA")
    investor_b = login("investorB")
    compliance = login("compliance")
    issuer = login("issuer")
    accounts = {row["username"]: row for row in call("GET", "/auth/accounts")}
    addr_issuer = accounts["issuer"]["address"]
    addr_a = accounts["investorA"]["address"]
    addr_b = accounts["investorB"]["address"]

    print("==> whitelist issuer, investorA (Vietnamese) and investorB (foreign)")
    for username, foreign in (("issuer", "false"), ("investorA", "false"), ("investorB", "true")):
        res = call("POST", f"/kyc/whitelist/{accounts[username]['id']}?foreign={foreign}", compliance)
        print(username, res["verified"], "foreign" if res["foreign"] else "vn")
        assert res["foreign"] is (foreign == "true"), res

    print("==> issuer creates the property")
    asset = call(
        "POST",
        "/assets",
        issuer,
        {
            "title": "Can ho Sunrise Q7",
            "subtype": "apartment",
            "location": "123 Nguyen Van Linh, Quan 7, TP.HCM",
            "description": "Can ho 2 phong ngu, so hong rieng",
            "symbol": "SUN",
            "area_m2": 78.5,
            "legal_status": "So hong rieng, da cap",
        },
    )
    print(asset)
    asset_id = asset["id"]
    assert asset["metadata_uri"].startswith("ipfs://")
    assert asset["metadata_sha256"].startswith("0x") and len(asset["metadata_sha256"]) == 66

    print("==> issuer uploads a certificate scan")
    certificate = b"%PDF-1.4\n% tccs lab so hong Sunrise Q7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    body, content_type = multipart({}, [("files", "so-hong-sunrise.pdf", certificate, "application/pdf")])
    uploaded = call("POST", f"/assets/{asset_id}/documents", issuer, raw=body, content_type=content_type)
    print({k: uploaded[k] for k in ("metadata_cid", "metadata_sha256", "tx_hash")})
    doc = uploaded["documents"][-1]
    assert doc["sha256"] == hashlib.sha256(certificate).hexdigest()

    print("==> asset detail verification")
    detail = call("GET", f"/assets/{asset_id}", issuer)
    status = detail["verification"]["status"]
    print(
        "status",
        status,
        "onchain",
        detail["verification"]["onchain_sha256"],
        "computed",
        detail["verification"]["computed_sha256"],
    )
    if status != "verified":
        raise SystemExit(f"expected verified metadata, got {detail['verification']}")
    doc_status = detail["verification"]["documents"][0]["status"]
    if doc_status != "verified":
        raise SystemExit(f"expected verified document, got {doc_status}")

    print("==> download document and confirm sha256")
    downloaded = call("GET", f"/assets/{asset_id}/documents/{doc['cid']}", investor_a)
    if not isinstance(downloaded, bytes):
        raise SystemExit(f"download was not bytes: {type(downloaded)}")
    if hashlib.sha256(downloaded).hexdigest() != doc["sha256"] or downloaded != certificate:
        raise SystemExit("downloaded bytes do not match the uploaded certificate")
    tampered = bytearray(downloaded)
    tampered[0] ^= 0xFF
    if hashlib.sha256(tampered).hexdigest() == doc["sha256"]:
        raise SystemExit("tamper check failed to change the hash")
    print("download matches; a flipped byte would be mismatch")

    print("==> mint 1000 SUN to the issuer")
    raw_1000 = str(1000 * TOKEN)
    # Legacy asset fixture: no mint API any more (P0 issues via OfferingEscrow; see lab_offering.py).
    lab_mint.mint(RPC or lab_chain()[1], asset["token_address"], addr_issuer, int(raw_1000))
    bal_issuer = call("GET", f"/assets/{asset_id}/balance/{addr_issuer}")
    assert bal_issuer["balance"] == raw_1000, bal_issuer

    print("==> EIP-712: issuer generates the .docx deed, issuer attests, compliance countersigns")
    deed = call("POST", f"/assets/{asset_id}/documents/deed", issuer)["document"]
    signed = call("POST", f"/assets/{asset_id}/documents/{deed['cid']}/sign", issuer, {"purpose": "issuer_attest"})
    print("issuer digest", signed["digest"], "tx", signed["tx_hash"])
    signed = call("POST", f"/assets/{asset_id}/documents/{deed['cid']}/sign", compliance, {"purpose": "compliance_review"})
    assert signed["signatures"]["complete"], signed["signatures"]

    def ack(token, amount):
        """Investor signs PurchaseAck (read the deed, this amount, this price) before paying."""
        return call("POST", f"/sales/{asset_id}/ack", token, {"amount": str(amount)})

    print("==> issuer opens primary sale: 1000 SUN at 50 mUSDC")
    sale = call(
        "POST",
        "/sales",
        issuer,
        {"asset_id": asset_id, "amount": raw_1000, "price_per_token": str(50 * USDC)},
    )
    print("sale open", sale["open"], "inventory", sale["inventory"], "price", sale["price_per_token"])

    print("==> investor A faucet + buy 100")
    # Balances are compared as deltas so the walkthrough can run again on the same lab.
    usdc_issuer_0 = int(call("GET", "/usdc/balance/" + addr_issuer, issuer)["balance"])
    call("POST", "/usdc/faucet", investor_a, {"amount": str(20_000 * USDC)})
    usdc_a_0 = int(call("GET", "/usdc/me", investor_a)["balance"])
    ack(investor_a, 100 * TOKEN)
    bought = call("POST", f"/sales/{asset_id}/buy", investor_a, {"amount": str(100 * TOKEN)})
    print("buy cost", bought["cost"], "token_balance", bought["token_balance"])
    assert bought["cost"] == str(100 * 50 * USDC)
    assert bought["token_balance"] == str(100 * TOKEN)
    usdc_a = call("GET", "/usdc/me", investor_a)
    assert int(usdc_a["balance"]) == usdc_a_0 - 100 * 50 * USDC, usdc_a
    usdc_issuer = call("GET", "/usdc/balance/" + addr_issuer, issuer)
    assert int(usdc_issuer["balance"]) == usdc_issuer_0 + 100 * 50 * USDC, usdc_issuer

    print("==> investor A lists 40 SUN at 60 mUSDC")
    listing = call(
        "POST",
        "/market/listings",
        investor_a,
        {"asset_id": asset_id, "amount": str(40 * TOKEN), "price_per_token": str(60 * USDC)},
    )
    chain_id = listing["chain_id"]
    print("listing", chain_id, "fee_bps", listing.get("fee_bps"))
    # Escrow: the 40 listed tokens left A's wallet and sit in the Marketplace until filled or cancelled.
    assert listing["escrow"] is True, listing
    fee_bps = int(listing["fee_bps"])
    escrow_a = call("GET", f"/assets/{asset_id}/balance/{addr_a}")
    assert escrow_a["balance"] == str(60 * TOKEN), escrow_a
    usdc_a_before_fill = int(call("GET", "/usdc/me", investor_a)["balance"])

    print("==> investor B buys 25 (partial), then the remaining 15")
    call("POST", "/usdc/faucet", investor_b, {"amount": str(10_000 * USDC)})
    usdc_b_0 = int(call("GET", "/usdc/me", investor_b)["balance"])
    partial = call("POST", f"/market/listings/{chain_id}/buy", investor_b, {"amount": str(25 * TOKEN)})
    print("partial cost", partial["cost"], "remaining", partial["remaining"], "active", partial["active"])
    assert partial["cost"] == str(25 * 60 * USDC)
    assert partial["remaining"] == str(15 * TOKEN)
    assert partial["active"] is True
    rest = call("POST", f"/market/listings/{chain_id}/buy", investor_b, {"amount": str(15 * TOKEN)})
    assert rest["remaining"] == "0" and rest["active"] is False
    bal_b = call("GET", f"/assets/{asset_id}/balance/{addr_b}")
    bal_a = call("GET", f"/assets/{asset_id}/balance/{addr_a}")
    assert bal_b["balance"] == str(40 * TOKEN), bal_b
    assert bal_a["balance"] == str(60 * TOKEN), bal_a
    usdc_b = call("GET", "/usdc/me", investor_b)
    assert int(usdc_b["balance"]) == usdc_b_0 - 40 * 60 * USDC, usdc_b
    # Seller receives the price minus the Marketplace fee (fixed at listing time, rounded down per fill).
    fee = int(partial["fee"]) + int(rest["fee"])
    assert fee == (25 * 60 * USDC) * fee_bps // 10_000 + (15 * 60 * USDC) * fee_bps // 10_000, (fee, fee_bps)
    usdc_a_after_fill = int(call("GET", "/usdc/me", investor_a)["balance"])
    assert usdc_a_after_fill == usdc_a_before_fill + 40 * 60 * USDC - fee, (usdc_a_after_fill, fee)
    print("seller proceeds", usdc_a_after_fill - usdc_a_before_fill, "fee", fee)

    print("==> investor A lists 5 and cancels; investor B cannot cancel")
    second = call(
        "POST",
        "/market/listings",
        investor_a,
        {"asset_id": asset_id, "amount": str(5 * TOKEN), "price_per_token": str(60 * USDC)},
    )
    try:
        call("POST", f"/market/listings/{second['chain_id']}/cancel", investor_b)
    except SystemExit as exc:
        if "403" not in str(exc):
            raise
        print("non-owner cancel rejected")
    else:
        raise SystemExit("investor B was able to cancel investor A's listing")
    listed5 = call("GET", f"/assets/{asset_id}/balance/{addr_a}")
    assert listed5["balance"] == str(55 * TOKEN), listed5  # 5 in escrow
    cancelled = call("POST", f"/market/listings/{second['chain_id']}/cancel", investor_a)
    assert cancelled["active"] is False
    bal_a_after = call("GET", f"/assets/{asset_id}/balance/{addr_a}")
    assert bal_a_after["balance"] == str(60 * TOKEN)

    print("==> detail still verified after trades")
    again = call("GET", f"/assets/{asset_id}", investor_b)
    assert again["verification"]["status"] == "verified"
    print(
        f"OK week2: asset #{asset_id} {asset['token_address']} "
        f"A={bal_a_after['balance']} B={bal_b['balance']} metadata={again['verification']['status']}"
    )

    print("==> compliance rules: defaults")
    rules = call("GET", f"/rules/{asset_id}", investor_a)
    print({k: rules[k] for k in ("foreign_cap_bps", "max_holders", "lockup_seconds", "holder_count", "foreign_share_bps")})
    assert rules["foreign_cap_bps"] == 3000 and rules["max_holders"] == 50 and rules["lockup_seconds"] == 0
    assert rules["holder_count"] == 3, rules  # issuer, A, B
    assert rules["foreign_held"] == str(40 * TOKEN), rules  # B is foreign

    print(f"==> compliance sets cap 10%, max 50 holders, lock-up {LOCKUP} s")
    rules = call(
        "PUT",
        f"/rules/{asset_id}",
        compliance,
        {"foreign_cap_bps": 1000, "max_holders": 50, "lockup_seconds": LOCKUP},
    )
    assert rules["foreign_cap"] == str(100 * TOKEN), rules

    print("==> foreign investor B: 40 + 61 > 100 is refused, 40 + 60 fits")
    ack(investor_b, 61 * TOKEN)
    detail = expect_error("0xbe67f4f7", "POST", f"/sales/{asset_id}/buy", investor_b, {"amount": str(61 * TOKEN)})
    print("refused:", detail)
    ack(investor_b, 60 * TOKEN)
    call("POST", f"/sales/{asset_id}/buy", investor_b, {"amount": str(60 * TOKEN)})
    rules = call("GET", f"/rules/{asset_id}", compliance)
    assert rules["foreign_share_bps"] == 1000, rules

    print("==> investor A buys 10 in the primary sale: those 10 are locked")
    ack(investor_a, 10 * TOKEN)
    call("POST", f"/sales/{asset_id}/buy", investor_a, {"amount": str(10 * TOKEN)})
    mine = call("GET", f"/assets/{asset_id}", investor_a)["rules"]["mine"]
    assert mine["locked"] == str(10 * TOKEN) and mine["transferable"] == str(60 * TOKEN), mine
    detail = expect_error(
        "0xac87f20a", "POST", f"/assets/{asset_id}/transfer", investor_a, {"to": addr_issuer, "amount": str(61 * TOKEN)}
    )
    print("refused:", detail)
    expect_error(
        "0xac87f20a",
        "POST",
        "/market/listings",
        investor_a,
        {"asset_id": asset_id, "amount": str(70 * TOKEN), "price_per_token": str(60 * USDC)},
    )

    if CHAIN == "anvil":
        print(f"==> Anvil clock +{LOCKUP + 1} s: the lock-up is over")
        anvil_advance(LOCKUP + 1)
    else:
        print(f"==> {CHAIN}: waiting for real blocks past the {LOCKUP} s lock-up")
        wait_lockup_over(asset_id, investor_a)
    mine = call("GET", f"/assets/{asset_id}", investor_a)["rules"]["mine"]
    assert mine["locked"] == "0", mine
    call("POST", f"/assets/{asset_id}/transfer", investor_a, {"to": addr_issuer, "amount": str(10 * TOKEN)})

    print("==> compliance restores the default rules")
    call("PUT", f"/rules/{asset_id}", compliance, {"foreign_cap_bps": 3000, "max_holders": 50, "lockup_seconds": 0})
    print(f"OK rules: foreign cap, lock-up and nationality enforced on {asset['token_address']}")


if __name__ == "__main__":
    main()
