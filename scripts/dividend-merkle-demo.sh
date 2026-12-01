#!/usr/bin/env bash
# Live demo: Merkle (pull) dividends with curl + cast, step by step (docs/co-tuc-merkle.md, mục 6).
# Needs a running lab (make demo-up), jq and Foundry's cast. Asset ASSET_ID must have investors
# holding tokens (e.g. issuer mints, then transfers to investorA/investorB in the UI).
#
# Chain (Anvil or Besu), RPC and contract addresses come from the running API (GET /config),
# so the same command works on both chains.
#
#   bash scripts/dividend-merkle-demo.sh                 # asset 1, 1000 mUSDC
#   ASSET_ID=2 TOTAL=250 bash scripts/dividend-merkle-demo.sh
#   WARP=1 bash scripts/dividend-merkle-demo.sh          # Anvil only: jump past the deadline, reclaim
#   CLAIM_SECONDS=3600 bash scripts/dividend-merkle-demo.sh   # Besu: 1-hour window, reclaim later (step 9)
set -euo pipefail
# Foundry reads an exported CHAIN as --chain: `CHAIN=besu bash ...` must not reach cast.
unset CHAIN
export PATH="$HOME/.foundry/bin:$PATH"
API="${API:-http://127.0.0.1:8000}"
ASSET_ID="${ASSET_ID:-1}"
TOTAL_RAW="$(( ${TOTAL:-1000} * 1000000 ))"   # mUSDC has 6 decimals
# Lab-only key of investorB (Anvil account #4, public test mnemonic; funded in besu/genesis.json too).
INVESTOR_B_KEY="${INVESTOR_B_KEY:-0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a}"

if ! CFG="$(curl -sf "$API/config")"; then
  echo "error: API $API is not answering. Start the lab first: make demo-up (or CHAIN=besu make demo-up)." >&2
  exit 1
fi
LAB_CHAIN="$(echo "$CFG" | jq -r .chain)"
RPC="${RPC:-$(echo "$CFG" | jq -r .rpc_url)}"
DD="$(echo "$CFG" | jq -r .contracts.DividendDistributor)"
USDC="$(echo "$CFG" | jq -r .contracts.MockUSDC)"
if [[ -z "$DD" || "$DD" == null ]]; then
  echo "error: DividendDistributor is not deployed on this lab. Restart it so demo-up adds it:" >&2
  echo "  make demo-down && make demo-up   (CHAIN=besu for Besu)" >&2
  exit 1
fi
echo "Chain $LAB_CHAIN (chainId $(cast chain-id --rpc-url "$RPC")), RPC $RPC, DividendDistributor $DD"
step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
login() { curl -sf -X POST "$API/auth/login" -H 'content-type: application/json' \
  -d "{\"username\":\"$1\",\"password\":\"lab\"}" | jq -r .access_token; }
ISS="$(login issuer)"
INV_B="$(login investorB)"
auth() { echo "authorization: Bearer $1"; }

step "1. Xem trước: snapshot số dư + chia tỉ lệ + Merkle root (chưa gửi giao dịch)"
curl -sf "$API/dividends/merkle/preview?asset_id=$ASSET_ID&total_amount=$TOTAL_RAW" -H "$(auth "$ISS")" \
  | jq '{snapshot_block, snapshot_check, merkle_root, dust, excluded: [.excluded[] | {address, reason}],
         payouts: [.payouts[] | {display_name, balance, amount, proof}]}'

step "2. Tạo đợt chia: approve (lần đầu) + createDistribution (nạp mUSDC, đăng root)"
DIST="$(curl -sf -X POST "$API/dividends/merkle" -H "$(auth "$ISS")" -H 'content-type: application/json' \
  -d "{\"asset_id\":$ASSET_ID,\"total_amount\":\"$TOTAL_RAW\",\"period_label\":\"Demo Merkle\",\"claim_days\":30${CLAIM_SECONDS:+,\"claim_seconds\":$CLAIM_SECONDS}}")"
echo "$DIST" | jq '{id, onchain_id, merkle_root, snapshot_block, deadline, create_tx, recipients_count}'
DB_ID="$(echo "$DIST" | jq -r .id)"
ONCHAIN_ID="$(echo "$DIST" | jq -r .onchain_id)"
CREATE_TX="$(echo "$DIST" | jq -r .create_tx)"
echo "gasUsed createDistribution: $(cast receipt "$CREATE_TX" gasUsed --rpc-url "$RPC")"

step "3. Đọc lại trên chain: struct Distribution + số mUSDC hợp đồng đang giữ"
cast call "$DD" "distributions(uint256)(address,address,bytes32,uint256,uint256,uint64,uint64,bool)" "$ONCHAIN_ID" --rpc-url "$RPC"
echo "mUSDC trong DividendDistributor: $(cast call "$USDC" "balanceOf(address)(uint256)" "$DD" --rpc-url "$RPC")"

step "4. investorB lấy proof của mình từ API"
P="$(curl -sf "$API/dividends/$DB_ID/proof" -H "$(auth "$INV_B")")"
echo "$P" | jq .
ACC="$(echo "$P" | jq -r .account)"
AMT="$(echo "$P" | jq -r .amount)"
PROOF="[$(echo "$P" | jq -r '.proof | join(",")')]"

step "5. Kiểm proof không tốn gas (eth_call verifyClaim): đúng -> true, sửa số tiền -> false"
cast call "$DD" "verifyClaim(uint256,address,uint256,bytes32[])(bool)" "$ONCHAIN_ID" "$ACC" "$AMT" "$PROOF" --rpc-url "$RPC"
cast call "$DD" "verifyClaim(uint256,address,uint256,bytes32[])(bool)" "$ONCHAIN_ID" "$ACC" "$((AMT + 1))" "$PROOF" --rpc-url "$RPC"

step "6. investorB tự claim bằng cast (không qua backend)"
BEFORE="$(cast call "$USDC" "balanceOf(address)(uint256)" "$ACC" --rpc-url "$RPC" | awk '{print $1}')"
TX="$(cast send "$DD" "claim(uint256,address,uint256,bytes32[])" "$ONCHAIN_ID" "$ACC" "$AMT" "$PROOF" \
  --private-key "$INVESTOR_B_KEY" --rpc-url "$RPC" --json | jq -r .transactionHash)"
AFTER="$(cast call "$USDC" "balanceOf(address)(uint256)" "$ACC" --rpc-url "$RPC" | awk '{print $1}')"
echo "claim tx $TX, gasUsed $(cast receipt "$TX" gasUsed --rpc-url "$RPC"), nhận $((AFTER - BEFORE)) raw mUSDC"
cast logs --address "$DD" "Claimed(uint256 indexed,address indexed,uint256)" --from-block "$(cast receipt "$TX" blockNumber --rpc-url "$RPC")" --rpc-url "$RPC" | head -n 12

step "7. Claim lần 2 phải revert AlreadyClaimed"
if cast send "$DD" "claim(uint256,address,uint256,bytes32[])" "$ONCHAIN_ID" "$ACC" "$AMT" "$PROOF" \
  --private-key "$INVESTOR_B_KEY" --rpc-url "$RPC" >"${TMPDIR:-/tmp}/claim2.log" 2>&1; then
  echo "LỖI: claim lần 2 không bị chặn"; exit 1
fi
grep -o 'AlreadyClaimed\|custom error[^,]*\|0x[0-9a-f]\{8\}' "${TMPDIR:-/tmp}/claim2.log" | head -n 2
echo "selector AlreadyClaimed = $(cast sig 'AlreadyClaimed(uint256,address)')"

step "8. Backend đánh dấu claim từ sự kiện on-chain (indexer chain_events)"
curl -sf -X POST "$API/dividends/sync" -H "$(auth "$ISS")" | jq .
curl -sf "$API/dividends/$DB_ID" -H "$(auth "$ISS")" \
  | jq '{status, claimed_amount, payouts: [.payouts[] | {display_name, amount, status, tx_hash}]}'

if [[ "${WARP:-0}" == 1 && "$LAB_CHAIN" != anvil ]]; then
  step "9. Thu hồi sau hạn"
  echo "Besu không tua được thời gian (block timestamp = giờ thật). Chạy lại với CLAIM_SECONDS=3600,"
  echo "đợi qua hạn (deadline ở trên, khoảng 65 phút) rồi gọi:"
  echo "  curl -s -X POST $API/dividends/$DB_ID/reclaim -H \"authorization: Bearer <token issuer>\" | jq ."
elif [[ "${WARP:-0}" == 1 ]]; then
  step "9. (Anvil) tua thời gian qua hạn, issuer thu hồi phần chưa nhận"
  cast rpc evm_increaseTime $(( 31 * 86400 )) --rpc-url "$RPC" >/dev/null
  cast rpc evm_mine --rpc-url "$RPC" >/dev/null
  curl -sf -X POST "$API/dividends/$DB_ID/reclaim" -H "$(auth "$ISS")" \
    | jq '{status, claimed_amount, reclaimed_amount, reclaim_tx}'
fi
