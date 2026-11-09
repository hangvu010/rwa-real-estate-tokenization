#!/usr/bin/env bash
# Kiểm tra tối thiểu tuần 1 (không phải smoke phức tạp): health + createAsset.
set -euo pipefail
API="${API_URL:-http://127.0.0.1:8000}"

echo "==> health"
curl -sf "$API/health"
echo

echo "==> login issuer + createAsset"
ISS_JSON=$(curl -sf -X POST "$API/auth/login" \
  -H 'content-type: application/json' \
  -d '{"username":"issuer","password":"lab"}')
ISS_TOKEN=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])' <<<"$ISS_JSON")

ASSET_JSON=$(curl -sf -X POST "$API/assets" \
  -H "authorization: Bearer $ISS_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"title":"Tuan1 Can Ho","subtype":"apartment","location":"Q1","description":"w1","symbol":"W1A"}')
echo "$ASSET_JSON"
TOKEN=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["token_address"])' <<<"$ASSET_JSON")
test "${#TOKEN}" -eq 42
echo "OK week1 minimal: AssetToken $TOKEN"
