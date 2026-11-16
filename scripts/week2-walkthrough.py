#!/usr/bin/env python3
"""Week-2 lab walkthrough against a running demo-up (Anvil + Kubo + API).

issuer creates a property and uploads a document -> mint -> primary sale to
investor A -> investor A lists on the marketplace -> investor B buys part,
then the rest -> balances and the on-chain sha256 check.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

API = os.environ.get("API_URL", "http://127.0.0.1:8000")
TOKEN = 10**18
USDC = 10**6


def call(method: str, path: str, token: str | None = None, body=None, raw: bytes | None = None, content_type: str | None = None):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    headers = {}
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
        raise SystemExit(f"{method} {path} -> {exc.code} {detail}") from exc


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

    print("==> whitelist issuer, investorA, investorB")
    for username in ("issuer", "investorA", "investorB"):
        res = call("POST", f"/kyc/whitelist/{accounts[username]['id']}", compliance)
        print(username, res["verified"], res.get("tx_hash"))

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
    call("POST", f"/assets/{asset_id}/mint", issuer, {"to": addr_issuer, "amount": raw_1000})
    bal_issuer = call("GET", f"/assets/{asset_id}/balance/{addr_issuer}")
    assert bal_issuer["balance"] == raw_1000, bal_issuer

    print("==> issuer opens primary sale: 1000 SUN at 50 mUSDC")
    sale = call(
        "POST",
        "/sales",
        issuer,
        {"asset_id": asset_id, "amount": raw_1000, "price_per_token": str(50 * USDC)},
    )
    print("sale open", sale["open"], "inventory", sale["inventory"], "price", sale["price_per_token"])

    print("==> investor A faucet + buy 100")
    call("POST", "/usdc/faucet", investor_a, {"amount": str(20_000 * USDC)})
    bought = call("POST", f"/sales/{asset_id}/buy", investor_a, {"amount": str(100 * TOKEN)})
    print("buy cost", bought["cost"], "token_balance", bought["token_balance"])
    assert bought["cost"] == str(100 * 50 * USDC)
    assert bought["token_balance"] == str(100 * TOKEN)
    usdc_a = call("GET", "/usdc/me", investor_a)
    assert usdc_a["balance"] == str(20_000 * USDC - 100 * 50 * USDC), usdc_a
    usdc_issuer = call("GET", "/usdc/balance/" + addr_issuer, issuer)
    assert usdc_issuer["balance"] == str(100 * 50 * USDC), usdc_issuer

    print("==> investor A lists 40 SUN at 60 mUSDC")
    listing = call(
        "POST",
        "/market/listings",
        investor_a,
        {"asset_id": asset_id, "amount": str(40 * TOKEN), "price_per_token": str(60 * USDC)},
    )
    chain_id = listing["chain_id"]
    print("listing", chain_id)

    print("==> investor B buys 25 (partial), then the remaining 15")
    call("POST", "/usdc/faucet", investor_b, {"amount": str(10_000 * USDC)})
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
    assert usdc_b["balance"] == str(10_000 * USDC - 40 * 60 * USDC), usdc_b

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


if __name__ == "__main__":
    main()
