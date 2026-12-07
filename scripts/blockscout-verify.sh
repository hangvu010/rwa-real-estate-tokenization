#!/usr/bin/env bash
# Xác minh mã nguồn các hợp đồng của lab trên Blockscout (besu/blockscout/), để trình duyệt khối
# hiện source Solidity, ABI và giải mã được tên hàm/sự kiện trong từng giao dịch.
#   make blockscout-verify                    → gửi lên Blockscout http://localhost:4000 (forge verify-contract)
#   JSON_ONLY=1 bash scripts/blockscout-verify.sh → chỉ xuất standard-json-input vào deployments/verify/
#     (dùng khi muốn dán tay ở Blockscout: Contract → Verify & publish → "Solidity (Standard JSON input)").
# Đọc địa chỉ từ deployments/besu.json; AssetToken do AssetFactory tạo được lấy từ allAssets().
set -euo pipefail
# shellcheck source=besu-net-common.sh
source "$(dirname "$0")/besu-net-common.sh"

BLOCKSCOUT_URL="${BLOCKSCOUT_URL:-http://localhost:${BLOCKSCOUT_PORT:-4000}}"
OUT="$ROOT/deployments/verify"
OZ=lib/openzeppelin-contracts/contracts

# key trong deployments/besu.json → đường dẫn:tên hợp đồng (tính từ contracts/)
TARGETS=(
  "IdentityRegistry=src/IdentityRegistry.sol:IdentityRegistry"
  "AssetFactory=src/AssetFactory.sol:AssetFactory"
  "MockUSDC=src/MockUSDC.sol:MockUSDC"
  "Marketplace=src/Marketplace.sol:Marketplace"
  "PrimarySale=src/PrimarySale.sol:PrimarySale"
  "DocumentRegistry=src/DocumentRegistry.sol:DocumentRegistry"
  "RiskAnchor=src/RiskAnchor.sol:RiskAnchor"
  "DividendDistributor=src/DividendDistributor.sol:DividendDistributor"
  "AdminMultisig=src/AdminMultisig.sol:AdminMultisig"
  "AdminTimelock=$OZ/governance/TimelockController.sol:TimelockController"
  "AssetGovernanceFactory=src/AssetGovernanceFactory.sol:AssetGovernanceFactory"
  "GovernorDeployer=src/GovernanceDeployers.sol:GovernorDeployer"
  "TimelockDeployer=src/GovernanceDeployers.sol:TimelockDeployer"
  "ValuationOracle=src/ValuationOracle.sol:ValuationOracle"
)

[[ -f "$DEPLOY_JSON" ]] || die "Không có $DEPLOY_JSON. Chạy make demo-up CHAIN=besu trước."
besu_chain_ok || die "Không thấy Besu chainId $BESU_CHAIN_ID ở $BESU_RPC_URL."

if [[ "${JSON_ONLY:-0}" != 1 ]]; then
  curl -sf -m 5 "$BLOCKSCOUT_URL/api/v2/stats" >/dev/null \
    || die "Blockscout chưa chạy ở $BLOCKSCOUT_URL (make blockscout-up, chờ backend index xong vài phút)."
fi
mkdir -p "$OUT"

list=()
for t in "${TARGETS[@]}"; do
  key="${t%%=*}"; id="${t#*=}"
  addr="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))' "$DEPLOY_JSON" "$key")"
  [[ -n "$addr" ]] && list+=("$key|$addr|$id")
done
F="$(deploy_addr AssetFactory)"
n="$(cast call "$F" 'assetCount()(uint256)' --rpc-url "$BESU_RPC_URL" | awk '{print $1}')"
for ((i = 0; i < n; i++)); do
  a="$(cast call "$F" 'allAssets(uint256)(address)' "$i" --rpc-url "$BESU_RPC_URL")"
  list+=("AssetToken#$i|$a|src/AssetToken.sol:AssetToken")
done

# Wait until Blockscout has indexed `addr` as a contract (is_contract / is_verified).
# The 9.x ContractCode fetcher can lag or fail on Besu; 8.1.2 is better, but we still wait.
wait_indexed() {
  local addr="$1" deadline=$(( SECONDS + ${INDEX_WAIT_SECS:-180} ))
  local body
  while (( SECONDS < deadline )); do
    body="$(curl -sf -m 5 "$BLOCKSCOUT_URL/api/v2/addresses/$addr" 2>/dev/null || true)"
    if python3 -c 'import json,sys
try:
    d=json.loads(sys.argv[1] or "{}")
except Exception:
    sys.exit(1)
sys.exit(0 if d.get("is_contract") or d.get("is_verified") else 1)' "$body"; then
      return 0
    fi
    sleep 5
  done
  return 1
}

already_verified() {
  local addr="$1" body
  body="$(curl -sf -m 5 "$BLOCKSCOUT_URL/api/v2/addresses/$addr" 2>/dev/null || true)"
  python3 -c 'import json,sys
try:
    d=json.loads(sys.argv[1] or "{}")
except Exception:
    sys.exit(1)
sys.exit(0 if d.get("is_verified") else 1)' "$body"
}

# AssetToken is created by AssetFactory (internal CREATE). Blockscout's
# getcontractcreation often returns result=[] with status=1, message=OK, which
# makes `forge --guess-constructor-args` fail. Encode the constructor from the
# token's public fields and its first RoleGranted events instead.
asset_token_constructor_args() {
  local addr="$1"
  python3 - "$addr" "$BESU_RPC_URL" <<'PY'
import json, subprocess, sys
addr, rpc = sys.argv[1], sys.argv[2]

def call(sig):
    return subprocess.check_output(
        ["cast", "call", addr, sig, "--rpc-url", rpc], text=True
    ).strip().strip('"')

name = call("name()(string)")
symbol = call("symbol()(string)")
registry = call("identityRegistry()(address)")
uri = call("metadataURI()(string)")
meta = call("metadataHash()(bytes32)")
logs = subprocess.check_output([
    "cast", "logs", "--from-block", "0", "--to-block", "latest",
    "--address", addr, "RoleGranted(bytes32,address,address)",
    "--rpc-url", rpc, "--json",
], text=True)
entries = json.loads(logs or "[]")
ADMIN = "0x" + "00" * 32
ISSUER = subprocess.check_output(["cast", "keccak", "ISSUER_ROLE"], text=True).strip()
PAUSER = subprocess.check_output(["cast", "keccak", "PAUSER_ROLE"], text=True).strip()
first = {}
for ev in entries:
    topics = ev.get("topics") or []
    if len(topics) < 3:
        continue
    role, account = topics[1].lower(), "0x" + topics[2][-40:]
    first.setdefault(role, account)
admin = first.get(ADMIN.lower())
issuer = first.get(ISSUER.lower())
pauser = first.get(PAUSER.lower(), "0x" + "0" * 40)
if not admin or not issuer:
    sys.exit("could not read AssetToken admin/issuer from RoleGranted")
print(subprocess.check_output([
    "cast", "abi-encode",
    "constructor(string,string,address,address,address,string,bytes32,address)",
    name, symbol, admin, issuer, registry, uri, meta, pauser,
], text=True).strip())
PY
}

# One forge verify attempt; treat "already verified" as success. Retries the empty-result
# flake (`status=1, message=OK` with no result) a few times.
# AssetToken: pass --constructor-args (see asset_token_constructor_args). Others: --guess.
verify_one() {
  local key="$1" addr="$2" id="$3" log="$4" attempt
  local -a ctor=(--guess-constructor-args)
  if [[ "$key" == AssetToken* ]]; then
    local encoded
    if ! encoded="$(asset_token_constructor_args "$addr")"; then
      say "  không mã hóa được constructor của $key"
      return 1
    fi
    ctor=(--constructor-args "$encoded")
  fi
  for attempt in 1 2 3 4 5; do
    if forge verify-contract "$addr" "$id" \
        --verifier blockscout --verifier-url "$BLOCKSCOUT_URL/api/" \
        --chain-id "$BESU_CHAIN_ID" --rpc-url "$BESU_RPC_URL" \
        "${ctor[@]}" --watch >"$log" 2>&1; then
      return 0
    fi
    if grep -Eqi 'already verified|already marked as verified|Pass - Verified' "$log"; then
      return 0
    fi
    already_verified "$addr" && return 0
    say "  lần $attempt chưa xong ($(tail -n 1 "$log" | tr -d '\r')), chờ rồi thử lại…"
    sleep $(( 4 * attempt ))
  done
  return 1
}

ok=0; fail=0
cd "$ROOT/contracts"
for row in "${list[@]}"; do
  IFS='|' read -r key addr id <<<"$row"
  if [[ "$(cast code "$addr" --rpc-url "$BESU_RPC_URL")" == 0x ]]; then
    say "BỎ QUA $key: $addr không có code trên chain"; continue
  fi
  if [[ "${JSON_ONLY:-0}" == 1 ]]; then
    if forge verify-contract "$addr" "$id" --show-standard-json-input >"$OUT/${key//#/-}.json" 2>/dev/null; then
      say "JSON  $key $addr → deployments/verify/${key//#/-}.json"; ok=$((ok + 1))
    else
      say "LỖI   $key: không sinh được standard-json-input"; fail=$((fail + 1))
    fi
    continue
  fi
  if already_verified "$addr"; then
    say "  ✓ $key đã xác minh sẵn: $BLOCKSCOUT_URL/address/$addr?tab=contract"; ok=$((ok + 1))
    continue
  fi
  if ! wait_indexed "$addr"; then
    say "  ✗ $key: Blockscout chưa index $addr như hợp đồng sau ${INDEX_WAIT_SECS:-180}s (xem $BLOCKSCOUT_URL/address/$addr)"
    fail=$((fail + 1))
    continue
  fi
  say "Gửi   $key $addr ($id)"
  if verify_one "$key" "$addr" "$id" "$OUT/${key//#/-}.log"; then
    say "  ✓ đã xác minh: $BLOCKSCOUT_URL/address/$addr?tab=contract"; ok=$((ok + 1))
  else
    say "  ✗ chưa xác minh được, xem deployments/verify/${key//#/-}.log"; fail=$((fail + 1))
  fi
done
say "Xong: $ok thành công, $fail lỗi."
(( fail == 0 ))
