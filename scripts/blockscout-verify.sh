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
  say "Gửi   $key $addr ($id)"
  if forge verify-contract "$addr" "$id" \
      --verifier blockscout --verifier-url "$BLOCKSCOUT_URL/api/" \
      --chain-id "$BESU_CHAIN_ID" --rpc-url "$BESU_RPC_URL" \
      --guess-constructor-args --watch >"$OUT/${key//#/-}.log" 2>&1; then
    say "  ✓ đã xác minh: $BLOCKSCOUT_URL/address/$addr?tab=contract"; ok=$((ok + 1))
  else
    say "  ✗ chưa xác minh được, xem deployments/verify/${key//#/-}.log"; fail=$((fail + 1))
  fi
done
say "Xong: $ok thành công, $fail lỗi."
(( fail == 0 ))
