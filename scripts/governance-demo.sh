#!/usr/bin/env bash
# Live demo: holder voting + timelock + admin multisig with curl + cast (docs/quan-tri-timelock-multisig.md, mục 7).
# Needs a running lab (bash scripts/demo-up.sh, or CHAIN=besu), jq and Foundry's cast.
# Creates its own asset, so it runs on a fresh lab: issuer keeps 100 unsold, investorA 600, investorB 300.
#
#   bash scripts/governance-demo.sh                 # Anvil: time travel through voting period and timelock
#   CHAIN=besu bash scripts/governance-demo.sh      # Besu QBFT: real waiting (2 s blocks, ~3 minutes)
#   HANDOVER=1 bash scripts/governance-demo.sh      # also hand admin rights to multisig+timelock (irreversible for the lab)
#   GAS_OUT=gas.tsv bash scripts/governance-demo.sh # keep the gas table
set -euo pipefail
unset CHAIN  # Foundry would read an exported CHAIN as --chain
export PATH="$HOME/.foundry/bin:$PATH"
API="${API:-http://127.0.0.1:8000}"
# Lab-only key of investorB (Anvil account #4, public test mnemonic; funded in besu/genesis.json too).
INVESTOR_B_KEY="${INVESTOR_B_KEY:-0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a}"
GAS_OUT="${GAS_OUT:-$(mktemp)}"
: >"$GAS_OUT"

if ! CFG="$(curl -sf "$API/config")"; then
  echo "error: API $API is not answering. Start the lab first: bash scripts/demo-up.sh" >&2
  exit 1
fi
LAB_CHAIN="$(echo "$CFG" | jq -r .chain)"
RPC="${RPC:-$(echo "$CFG" | jq -r .rpc_url)}"
USDC="$(echo "$CFG" | jq -r .contracts.MockUSDC)"
GOVF="$(echo "$CFG" | jq -r .contracts.AssetGovernanceFactory)"
MS="$(echo "$CFG" | jq -r .contracts.AdminMultisig)"
if [[ -z "$GOVF" || "$GOVF" == null ]]; then
  echo "error: governance contracts are not deployed. Restart the lab so demo-up adds them:" >&2
  echo "  bash scripts/demo-down.sh && bash scripts/demo-up.sh   (CHAIN=besu for Besu)" >&2
  exit 1
fi
echo "Chain $LAB_CHAIN (chainId $(cast chain-id --rpc-url "$RPC")), RPC $RPC"
echo "AssetGovernanceFactory $GOVF · AdminMultisig $MS"
step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
login() { curl -sf -X POST "$API/auth/login" -H 'content-type: application/json' \
  -d "{\"username\":\"$1\",\"password\":\"lab\"}" | jq -r .access_token; }
auth() { echo "authorization: Bearer $1"; }
# call METHOD PATH TOKEN [JSON] -> body on stdout; HTTP errors print the detail and return 1
call() {
  local out code
  out="$(curl -s -w '\n%{http_code}' -X "$1" "$API$2" -H "$(auth "$3")" -H 'content-type: application/json' ${4:+-d "$4"})"
  code="${out##*$'\n'}"
  out="${out%$'\n'*}"
  if [[ "$code" != 2* ]]; then
    echo "HTTP $code: $(echo "$out" | jq -r '.detail // .' 2>/dev/null || echo "$out")" >&2
    return 1
  fi
  echo "$out"
}
gas() { echo -e "$1\t$2" >>"$GAS_OUT"; echo "gasUsed $1: $2"; }
gas_tx() { gas "$1" "$(cast receipt "$2" gasUsed --rpc-url "$RPC")"; }
head_block() { cast block-number --rpc-url "$RPC"; }
mine_blocks() {  # wait until N more blocks exist
  local target=$(( $(head_block) + $1 ))
  if [[ "$LAB_CHAIN" == anvil ]]; then
    call POST /governance/lab/advance "$ADM" "{\"blocks\":$1}" >/dev/null
  else
    echo "   Besu: chờ tới khối #$target (~$(( $1 * 2 )) giây)…"
    while (( $(head_block) < target )); do sleep 2; done
  fi
}
wait_seconds() {
  if [[ "$LAB_CHAIN" == anvil ]]; then
    call POST /governance/lab/advance "$ADM" "{\"seconds\":$1}" >/dev/null
  else
    echo "   Besu: chờ $1 giây theo giờ thật…"
    sleep "$1"
    mine_blocks 1
  fi
}

ADM="$(login admin)"
COMP="$(login compliance)"
ISS="$(login issuer)"
INV_A="$(login investorA)"
INV_B="$(login investorB)"
ACC="$(curl -sf "$API/auth/accounts")"
uid() { echo "$ACC" | jq -r ".[] | select(.username==\"$1\") | .id"; }
addr() { echo "$ACC" | jq -r ".[] | select(.username==\"$1\") | .address"; }
A_ADDR="$(addr investorA)"; B_ADDR="$(addr investorB)"; ISS_ADDR="$(addr issuer)"; ADM_ADDR="$(addr admin)"

step "0. KYC: issuer, investorA, investorB vào whitelist"
for u in issuer investorA investorB; do call POST "/kyc/whitelist/$(uid $u)?foreign=false" "$COMP" >/dev/null; done
echo "ok"

step "1. Tài sản mới: issuer nhận 1000 (lab_mint, tài sản legacy), chuyển investorA 600, investorB 300 (issuer giữ 100 chưa bán)"
SYM="V$(openssl rand -hex 2 | tr a-f A-F)"
DRAFT="$(call POST /assets/drafts "$ISS" "{\"title\":\"Chung cư biểu quyết $SYM\",\"subtype\":\"apartment\",\"location\":\"Q7, TP.HCM\",\"symbol\":\"$SYM\"}")"
AID="$(echo "$DRAFT" | jq -r .id)"
TOKEN="$(call POST "/assets/$AID/tokenize" "$ISS" | jq -r .token_address)"
# Legacy asset fixture: the mint API is gone (P0 issues via OfferingEscrow), so mint on chain with the lab issuer key.
python3 "$(dirname "$0")/lab_mint.py" "$TOKEN" "$ISS_ADDR" 1000000000000000000000 --rpc "$RPC" >/dev/null
TX="$(call POST "/assets/$AID/transfer" "$ISS" "{\"to\":\"$A_ADDR\",\"amount\":\"600000000000000000000\"}" | jq -r .tx_hash)"
gas_tx "transfer (issuer -> holder, lần đầu, có checkpoint phiếu)" "$TX"
TX="$(call POST "/assets/$AID/transfer" "$ISS" "{\"to\":\"$B_ADDR\",\"amount\":\"300000000000000000000\"}" | jq -r .tx_hash)"
gas_tx "transfer (issuer -> holder 2)" "$TX"
echo "asset #$AID $SYM token $TOKEN"
echo "getVotes A/B/issuer: $(cast call "$TOKEN" "getVotes(address)(uint256)" "$A_ADDR" --rpc-url "$RPC" | awk '{print $1}') / $(cast call "$TOKEN" "getVotes(address)(uint256)" "$B_ADDR" --rpc-url "$RPC" | awk '{print $1}') / $(cast call "$TOKEN" "getVotes(address)(uint256)" "$ISS_ADDR" --rpc-url "$RPC" | awk '{print $1}')"
echo "votableSupply $(cast call "$TOKEN" "votableSupply()(uint256)" --rpc-url "$RPC") / totalSupply $(cast call "$TOKEN" "totalSupply()(uint256)" --rpc-url "$RPC")"
echo "delegate() bị chặn (tự ủy quyền cố định):"
cast call "$TOKEN" "delegate(address)" "$B_ADDR" --from "$A_ADDR" --rpc-url "$RPC" 2>&1 | grep -o 'SelfDelegationOnly\|custom error [^,]*' | head -1 || true

step "2. Issuer bật biểu quyết: AssetGovernanceFactory.createGovernance -> Governor + Timelock (quỹ) + PropertyRecord"
GA="$(call POST "/governance/assets/$AID/enable" "$ISS")"
echo "$GA" | jq '{governor, timelock, record, timelock_delay_seconds, votable_supply, property_status}'
gas "createGovernance" "$(echo "$GA" | jq -r .gas_used)"
GOV="$(echo "$GA" | jq -r .governor)"; TL="$(echo "$GA" | jq -r .timelock)"; REC="$(echo "$GA" | jq -r .record)"
echo "Governor: votingDelay $(cast call "$GOV" "votingDelay()(uint256)" --rpc-url "$RPC") khối, votingPeriod $(cast call "$GOV" "votingPeriod()(uint256)" --rpc-url "$RPC") khối, quorum $(cast call "$GOV" "quorumNumerator()(uint256)" --rpc-url "$RPC")%"
echo "Timelock minDelay $(cast call "$TL" "getMinDelay()(uint256)" --rpc-url "$RPC") giây; admin của timelock đã từ bỏ: $(cast call "$TL" "hasRole(bytes32,address)(bool)" 0x0000000000000000000000000000000000000000000000000000000000000000 "$GOVF" --rpc-url "$RPC")"

step "3. Issuer nạp 2.000 mUSDC tiền thuê vào quỹ (timelock của tài sản)"
call POST /usdc/faucet "$ISS" '{"amount":"10000000000"}' >/dev/null || true
call POST "/governance/assets/$AID/treasury" "$ISS" '{"amount":"2000000000"}' | jq '{treasury_musdc, tx_hash}'

step "4. investorA đề xuất: chi 1.500 mUSDC cho nhà thầu + đổi trạng thái 'Đang sửa chữa'"
CONTRACTOR="0x$(openssl rand -hex 20)"
P="$(call POST /governance/proposals "$INV_A" "{\"asset_id\":$AID,\"title\":\"Thay thang máy block A\",\"body\":\"Báo giá 1.500 mUSDC, bảo hành 5 năm\",\"actions\":[{\"type\":\"treasury_payout\",\"recipient\":\"$CONTRACTOR\",\"amount\":\"1500000000\"},{\"type\":\"set_status\",\"status\":\"UnderRenovation\",\"note\":\"Thay thang máy\"}]}")"
echo "$P" | jq '{id, state, proposal_id, snapshot_block, deadline_block, actions: [.actions[] | {type, amount, recipient, status}]}'
gas "propose (2 lệnh)" "$(echo "$P" | jq -r .gas_used)"
PID_ROW="$(echo "$P" | jq -r .id)"; PID="$(echo "$P" | jq -r .proposal_id)"
SNAP="$(echo "$P" | jq -r .snapshot_block)"

step "5. Chờ qua khối snapshot #$SNAP, rồi các ca tấn công (eth_call, không tốn gas)"
mine_blocks 2
echo "state on-chain: $(cast call "$GOV" "state(uint256)(uint8)" "$PID" --rpc-url "$RPC") (1 = Active)"
echo "- admin chưa KYC, không giữ token, castVote ->"
cast call "$GOV" "castVote(uint256,uint8)" "$PID" 1 --from "$ADM_ADDR" --rpc-url "$RPC" 2>&1 | grep -o 'VoterNotVerified\|custom error [^,]*' | head -1 || true
echo "- A chuyển 100 token cho B sau snapshot: phiếu vẫn theo snapshot"
call POST "/assets/$AID/transfer" "$INV_A" "{\"to\":\"$B_ADDR\",\"amount\":\"100000000000000000000\"}" >/dev/null
echo "  getVotes(A) hôm nay $(cast call "$TOKEN" "getVotes(address)(uint256)" "$A_ADDR" --rpc-url "$RPC" | awk '{print $1}'), getPastVotes(A, snapshot) $(cast call "$TOKEN" "getPastVotes(address,uint256)(uint256)" "$A_ADDR" "$SNAP" --rpc-url "$RPC" | awk '{print $1}')"
echo "- compliance đóng băng B với tài sản này, B castVote ->"
call POST /kyc/freeze "$COMP" "{\"asset_id\":$AID,\"user_id\":$(uid investorB),\"frozen\":true}" >/dev/null
cast call "$GOV" "castVote(uint256,uint8)" "$PID" 0 --from "$B_ADDR" --rpc-url "$RPC" 2>&1 | grep -o 'VoterFrozen\|custom error [^,]*' | head -1 || true
call POST /kyc/freeze "$COMP" "{\"asset_id\":$AID,\"user_id\":$(uid investorB),\"frozen\":false}" >/dev/null
echo "  (đã mở băng B)"

step "6. Bỏ phiếu: A tán thành qua API, B phản đối thẳng trên contract bằng cast"
V="$(call POST "/governance/proposals/$PID_ROW/vote" "$INV_A" '{"support":"for","reason":"Thang máy hỏng 2 lần/tháng"}')"
gas "castVoteWithReason (API)" "$(echo "$V" | jq -r .gas_used)"
TX="$(cast send "$GOV" "castVote(uint256,uint8)" "$PID" 0 --private-key "$INVESTOR_B_KEY" --rpc-url "$RPC" --json | jq -r .transactionHash)"
gas_tx "castVote (cast, trực tiếp)" "$TX"
echo "- B bỏ phiếu lần 2 ->"
cast call "$GOV" "castVote(uint256,uint8)" "$PID" 1 --from "$B_ADDR" --rpc-url "$RPC" 2>&1 | grep -o 'GovernorAlreadyCastVote\|custom error [^,]*' | head -1 || true
echo "proposalVotes (against, for, abstain): $(cast call "$GOV" "proposalVotes(uint256)(uint256,uint256,uint256)" "$PID" --rpc-url "$RPC" | awk '{print $1}' | paste -sd' ')"
echo "quorum(snapshot) $(cast call "$GOV" "quorum(uint256)(uint256)" "$SNAP" --rpc-url "$RPC")"

step "7. Hết kỳ bỏ phiếu -> Succeeded -> queue vào timelock"
DEADLINE="$(cast call "$GOV" "proposalDeadline(uint256)(uint256)" "$PID" --rpc-url "$RPC")"
mine_blocks $(( DEADLINE - $(head_block) + 1 ))
echo "state: $(cast call "$GOV" "state(uint256)(uint8)" "$PID" --rpc-url "$RPC") (4 = Succeeded)"
Q="$(call POST "/governance/proposals/$PID_ROW/queue" "$INV_B")"
gas "queue" "$(echo "$Q" | jq -r .gas_used)"
echo "eta $(echo "$Q" | jq -r .eta)"
echo "- thực thi ngay khi chưa hết thời gian khóa ->"
call POST "/governance/proposals/$PID_ROW/execute" "$INV_A" >/dev/null || true

step "8. Hết thời gian khóa -> execute: quỹ trả nhà thầu, PropertyRecord đổi trạng thái"
wait_seconds "$(( $(echo "$GA" | jq -r .timelock_delay_seconds) + 2 ))"
E="$(call POST "/governance/proposals/$PID_ROW/execute" "$INV_A")"
gas "execute (2 lệnh)" "$(echo "$E" | jq -r .gas_used)"
echo "state $(echo "$E" | jq -r .state); nhà thầu nhận $(cast call "$USDC" "balanceOf(address)(uint256)" "$CONTRACTOR" --rpc-url "$RPC" | awk '{print $1}') raw mUSDC; quỹ còn $(cast call "$USDC" "balanceOf(address)(uint256)" "$TL" --rpc-url "$RPC" | awk '{print $1}')"
echo "PropertyRecord.status $(cast call "$REC" "status()(uint8)" --rpc-url "$RPC") (2 = UnderRenovation)"
echo "- thực thi lại (replay) ->"
call POST "/governance/proposals/$PID_ROW/execute" "$INV_A" >/dev/null || true

step "9. Multisig 2-of-3: tạm dừng khẩn cấp token (đường nhanh, không timelock)"
T="$(call POST /governance/multisig/transactions "$ADM" "{\"action\":\"pause\",\"asset_id\":$AID,\"note\":\"demo\"}")"
gas "multisig submit (+ tự xác nhận)" "$(echo "$T" | jq -r .gas_used)"
TROW="$(echo "$T" | jq -r .id)"
echo "chữ ký: $(echo "$T" | jq -r '"\(.confirmations)/\(.threshold)"')"
echo "- thực thi khi mới 1/2 ->"
call POST "/governance/multisig/transactions/$TROW/execute" "$ADM" >/dev/null || true
C="$(call POST "/governance/multisig/transactions/$TROW/confirm" "$ADM" '{"signer":"board1"}')"
gas "multisig confirmBySig (EIP-712, relay)" "$(echo "$C" | jq -r .gas_used)"
echo "board1 ký EIP-712, chữ ký $(echo "$C" | jq -r .signature | cut -c1-20)…, chữ ký: $(echo "$C" | jq -r '"\(.confirmations)/\(.threshold)"')"
X="$(call POST "/governance/multisig/transactions/$TROW/execute" "$ADM")"
gas "multisig execute (pause)" "$(echo "$X" | jq -r .gas_used)"
echo "paused: $(cast call "$TOKEN" "paused()(bool)" --rpc-url "$RPC")"

if [[ "${HANDOVER:-0}" == 1 ]]; then
  step "10. Bàn giao: DEFAULT_ADMIN_ROLE -> AdminTimelock, ví admin từ bỏ (không hoàn tác được trên lab này)"
  H="$(call POST /governance/admin/handover "$ADM")"
  echo "$H" | jq '{done: .status.done, transactions: (.transactions | length)}'
  echo "- admin gỡ tạm dừng trực tiếp như trước ->"
  call POST "/admin/assets/$AID/unpause" "$ADM" >/dev/null || true

  step "11. Gỡ tạm dừng qua multisig + AdminTimelock (đường chậm)"
  T="$(call POST /governance/multisig/transactions "$ADM" "{\"action\":\"unpause\",\"asset_id\":$AID}")"
  TROW="$(echo "$T" | jq -r .id)"
  C="$(call POST "/governance/multisig/transactions/$TROW/confirm" "$ADM" '{"signer":"board2"}')"
  X="$(call POST "/governance/multisig/transactions/$TROW/execute" "$ADM")"
  gas "multisig execute (schedule trên AdminTimelock)" "$(echo "$X" | jq -r .gas_used)"
  echo "timelock: $(echo "$X" | jq -c .timelock)"
  echo "- thực thi timelock ngay ->"
  call POST "/governance/multisig/transactions/$TROW/timelock-execute" "$ADM" >/dev/null || true
  wait_seconds "$(( $(cast call "$(echo "$CFG" | jq -r .contracts.AdminTimelock)" "getMinDelay()(uint256)" --rpc-url "$RPC") + 2 ))"
  X="$(call POST "/governance/multisig/transactions/$TROW/timelock-execute" "$ADM")"
  gas "AdminTimelock execute (unpause)" "$(echo "$X" | jq -r .gas_used)"
  echo "paused: $(cast call "$TOKEN" "paused()(bool)" --rpc-url "$RPC")"
else
  step "10. (bỏ qua bàn giao; chạy HANDOVER=1 để thử) Admin gỡ tạm dừng trực tiếp"
  call POST "/admin/assets/$AID/unpause" "$ADM" | jq -c '{tx_hash}' || true
fi

step "Bảng gas ($LAB_CHAIN)"
column -t -s $'\t' "$GAS_OUT" 2>/dev/null || cat "$GAS_OUT"
