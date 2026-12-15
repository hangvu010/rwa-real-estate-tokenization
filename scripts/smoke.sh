#!/usr/bin/env bash
# Kiểm tra tối thiểu: health + lab whitelist + phát hành qua đợt chào bán (P0) + transfer.
set -euo pipefail
API="${API_URL:-http://127.0.0.1:8000}"
HERE="$(cd "$(dirname "$0")" && pwd)"
# lab_offering / lab_wallet need eth_account: prefer the project venv.
PY="${PYTHON:-python3}"
[[ -x "$HERE/../.venv/bin/python" ]] && PY="$HERE/../.venv/bin/python"

"$PY" - <<PY
import json, sys, urllib.request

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
accounts = {u["username"]: u for u in call("GET", "/auth/accounts")}
addr_issuer = accounts["issuer"]["address"]
addr_a = accounts["investorA"]["address"]
addr_b = accounts["investorB"]["address"]
issuer_id = accounts["issuer"]["id"]

print("==> lab-wallets (issuer must appear without KYC submit)")
wallets = call("GET", "/kyc/lab-wallets", comp)
by_user = {w["username"]: w for w in wallets}
assert "issuer" in by_user, wallets
assert by_user["issuer"]["role_label"] == "issuer"
print("issuer row", by_user["issuer"])

print("==> whitelist issuer (direct, no submit)")
wl = call("POST", f"/kyc/whitelist/{issuer_id}", comp)
print(wl)
assert wl["verified"] is True
wallets2 = call("GET", "/kyc/lab-wallets", comp)
assert next(w for w in wallets2 if w["username"] == "issuer")["verified"] is True

print("==> KYC submit + approve investors A and B")
# Re-runnable: a wallet that is already verified (or has a pending file) cannot submit again.
for tok, name, idn in ((inv_a, "Smoke A", "S1"), (inv_b, "Smoke B", "S2")):
    if call("GET", "/kyc/status", tok)["verified"]:
        print(name, "already verified")
        continue
    pending = [k for k in call("GET", "/kyc/mine", tok) if k["status"] == "pending"]
    kid = pending[0]["id"] if pending else call(
        "POST", "/kyc/submit", tok, {"full_name": name, "id_number": idn, "note": "smoke"}
    )["id"]
    call("POST", f"/kyc/{kid}/approve?foreign=false", comp)

print("==> P0 issuance: dossier -> approved -> tokenize -> offering (investorA 10) -> settle, issuer keeps 990")
sys.path.insert(0, "${HERE}")
import lab_offering

api = lab_offering.Api(API)
seeded = lab_offering.issue(api, holders={"investorA": 10}, retained=990, title="Tuan1 Can Ho", symbol="W1" + __import__("secrets").token_hex(1).upper())
print(seeded)
aid = seeded["asset_id"]
token = seeded["token_address"]
assert len(token) == 42, token
bal_iss = call("GET", f"/assets/{aid}/balance/{addr_issuer}")
bal_a = call("GET", f"/assets/{aid}/balance/{addr_a}")
assert bal_iss["balance"] == str(990 * 10**18), bal_iss
assert bal_a["balance"] == str(10 * 10**18), bal_a
print("issuer balance", bal_iss, "investorA", bal_a)

print("==> transfer 10 issuer -> investorA")
raw_10 = str(10 * 10**18)
xfer = call("POST", f"/assets/{aid}/transfer", iss_token, {"to": addr_a, "amount": raw_10})
print(xfer)
bal_iss2 = call("GET", f"/assets/{aid}/balance/{addr_issuer}")
bal_a = call("GET", f"/assets/{aid}/balance/{addr_a}")
assert bal_iss2["balance"] == str(980 * 10**18), bal_iss2
assert bal_a["balance"] == str(20 * 10**18), bal_a

print("==> transfer 5 A -> B (investor wallet signs client-side via lab_wallet)")
raw_5 = str(5 * 10**18)
api.as_("investorA", "POST", f"/assets/{aid}/transfer", {"to": addr_b, "amount": raw_5})
bal_b = call("GET", f"/assets/{aid}/balance/{addr_b}")
assert bal_b["balance"] == raw_5, bal_b

print(f"OK smoke: whitelist + P0 offering issuance + transfer · AssetToken {token}")
PY
