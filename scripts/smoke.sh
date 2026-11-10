#!/usr/bin/env bash
# Kiểm tra tối thiểu tuần 1: health + KYC + createAsset + mint + balance + transfer.
set -euo pipefail
API="${API_URL:-http://127.0.0.1:8000}"

python3 - <<PY
import json, urllib.request, sys

API = "${API}"

def call(method, path, token=None, body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"content-type": "application/json"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{API}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req) as r:
        return json.load(r)

def login(username: str) -> str:
    return call("POST", "/auth/login", body={"username": username, "password": "lab"})["access_token"]

print("==> health")
print(call("GET", "/health"))

inv_a = login("investorA")
inv_b = login("investorB")
comp = login("compliance")
iss_token = login("issuer")
accounts = {u["username"]: u["address"] for u in call("GET", "/auth/accounts")}
addr_a = accounts["investorA"]
addr_b = accounts["investorB"]

print("==> KYC submit + approve (A and B)")
ka = call("POST", "/kyc/submit", inv_a, {"full_name": "Smoke A", "id_number": "S1", "note": "smoke"})
kb = call("POST", "/kyc/submit", inv_b, {"full_name": "Smoke B", "id_number": "S2", "note": "smoke"})
call("POST", f"/kyc/{ka['id']}/approve", comp)
call("POST", f"/kyc/{kb['id']}/approve", comp)

print("==> createAsset")
asset = call(
    "POST",
    "/assets",
    iss_token,
    {
        "title": "Tuan1 Can Ho",
        "subtype": "apartment",
        "location": "Q1",
        "description": "w1",
        "symbol": "W1A",
    },
)
print(asset)
aid = asset["id"]
token = asset["token_address"]
assert len(token) == 42, token

print("==> mint 1000 to investorA")
raw_1000 = str(1000 * 10**18)
mint = call("POST", f"/assets/{aid}/mint", iss_token, {"to": addr_a, "amount": raw_1000})
print(mint)

print("==> balance")
bal_a = call("GET", f"/assets/{aid}/balance/{addr_a}")
assert bal_a["balance"] == raw_1000, bal_a
print(bal_a)

print("==> transfer 10 A -> B")
raw_10 = str(10 * 10**18)
xfer = call("POST", f"/assets/{aid}/transfer", inv_a, {"to": addr_b, "amount": raw_10})
print(xfer)
bal_a2 = call("GET", f"/assets/{aid}/balance/{addr_a}")
bal_b = call("GET", f"/assets/{aid}/balance/{addr_b}")
assert bal_a2["balance"] == str(990 * 10**18), bal_a2
assert bal_b["balance"] == raw_10, bal_b
print("balances", bal_a2["balance"], bal_b["balance"])
print(f"OK week1: AssetToken {token} mint+balance+transfer")
PY
