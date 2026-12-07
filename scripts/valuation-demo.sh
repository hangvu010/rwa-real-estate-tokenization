#!/usr/bin/env bash
# Live demo: AI valuation + appraiser EIP-712 oracle with curl + cast (docs/dinh-gia-ai-oracle.md, mục 8).
# Needs a running lab (bash scripts/demo-up.sh, or CHAIN=besu), jq and Foundry's cast.
# Creates its own asset (issuer mints 1000, investorA gets 600) so it runs on any lab.
#
#   bash scripts/valuation-demo.sh                  # Anvil: time travel for voting, timelock and expiry
#   CHAIN=besu bash scripts/valuation-demo.sh       # Besu QBFT: real waiting (~3 minutes); expiry step skipped
#   GAS_OUT=gas.tsv bash scripts/valuation-demo.sh  # keep the gas table
set -euo pipefail
unset CHAIN  # Foundry would read an exported CHAIN as --chain
export PATH="$HOME/.foundry/bin:$PATH"
API="${API:-http://127.0.0.1:8000}"
# Lab-only keys from the public Anvil test mnemonic (also funded in besu/genesis.json).
MNEMONIC="test test test test test test test test test test test junk"
INVESTOR_B_KEY="${INVESTOR_B_KEY:-0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a}"
GAS_OUT="${GAS_OUT:-$(mktemp)}"
: >"$GAS_OUT"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if ! CFG="$(curl -sf "$API/config")"; then
  echo "error: API $API is not answering. Start the lab first: bash scripts/demo-up.sh" >&2
  exit 1
fi
LAB_CHAIN="$(echo "$CFG" | jq -r .chain)"
RPC="${RPC:-$(echo "$CFG" | jq -r .rpc_url)}"
ORACLE="$(echo "$CFG" | jq -r .contracts.ValuationOracle)"
if [[ -z "$ORACLE" || "$ORACLE" == null ]]; then
  echo "error: ValuationOracle is not deployed. Restart the lab so demo-up adds it:" >&2
  echo "  bash scripts/demo-down.sh && bash scripts/demo-up.sh   (CHAIN=besu for Besu)" >&2
  exit 1
fi
echo "Chain $LAB_CHAIN (chainId $(cast chain-id --rpc-url "$RPC")), RPC $RPC"
echo "ValuationOracle $ORACLE"
step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
login() { curl -sf -X POST "$API/auth/login" -H 'content-type: application/json' \
  -d "{\"username\":\"$1\",\"password\":\"lab\"}" | jq -r .access_token; }
auth() { echo "authorization: Bearer $1"; }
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
mine_blocks() {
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
# a new appraisal must carry issuedAt > the last recorded one: let one block (and a second) pass
tick() { wait_seconds 1; }
# revert reason of an eth_call, as a custom error name when the ABI knows it
revert_of() { "$@" 2>&1 | grep -oE 'NonceAlreadyUsed|NotAppraiser|Expired|AppraisalFlagged|NoFreshAppraisal|StaleAppraisal|LicenseExpired|InvalidAppraisal|SignersNotSorted|AssetMismatch|custom error [^,]*' | head -1 || true; }

ADM="$(login admin)"; COMP="$(login compliance)"; ISS="$(login issuer)"; INV_A="$(login investorA)"; INV_B="$(login investorB)"
ACC="$(curl -sf "$API/auth/accounts")"
uid() { echo "$ACC" | jq -r ".[] | select(.username==\"$1\") | .id"; }
addr() { echo "$ACC" | jq -r ".[] | select(.username==\"$1\") | .address"; }
A_ADDR="$(addr investorA)"; B_ADDR="$(addr investorB)"; ISS_ADDR="$(addr issuer)"
KEY1="$(cast wallet private-key --mnemonic "$MNEMONIC" --mnemonic-index 12)"
KEY2="$(cast wallet private-key --mnemonic "$MNEMONIC" --mnemonic-index 13)"
KEY_ROGUE="$(cast wallet private-key --mnemonic "$MNEMONIC" --mnemonic-index 14)"
AP1="$(cast wallet address "$KEY1")"; AP2="$(cast wallet address "$KEY2")"; ROGUE="$(cast wallet address "$KEY_ROGUE")"
SUBMIT_SIG='submitAppraisals((address,uint256,uint256,uint256,uint256,bytes32,bytes32,string,uint64,uint64,uint256)[],bytes[])'
# typed-data message (decimal strings) -> the Appraisal tuple cast expects
tuple_of() { jq -r '.message | "(\(.asset),\(.valueUSDC),\(.aiEstimateUSDC),\(.aiLowUSDC),\(.aiHighUSDC),\(.modelHash),\(.reportHash),\"\(.reportCid)\",\(.issuedAt),\(.validUntil),\(.nonce))"' "$1"; }

step "0. KYC và tài sản mới: issuer nhận 1000 (lab_mint, tài sản legacy), chuyển investorA 600"
for u in issuer investorA investorB; do call POST "/kyc/whitelist/$(uid $u)?foreign=false" "$COMP" >/dev/null; done
SYM="P$(openssl rand -hex 2 | tr a-f A-F)"
DRAFT="$(call POST /assets/drafts "$ISS" "{\"title\":\"Căn hộ định giá $SYM\",\"subtype\":\"apartment\",\"location\":\"Q7, TP.HCM\",\"symbol\":\"$SYM\",\"area_m2\":75}")"
AID="$(echo "$DRAFT" | jq -r .id)"
TOKEN="$(call POST "/assets/$AID/tokenize" "$ISS" | jq -r .token_address)"
# Legacy asset fixture: the mint API is gone (P0 issues via OfferingEscrow), so mint on chain with the lab issuer key.
python3 "$(dirname "$0")/lab_mint.py" "$TOKEN" "$ISS_ADDR" 1000000000000000000000 --rpc "$RPC" >/dev/null
call POST "/assets/$AID/transfer" "$ISS" "{\"to\":\"$A_ADDR\",\"amount\":\"600000000000000000000\"}" >/dev/null
call POST "/assets/$AID/transfer" "$ISS" "{\"to\":\"$B_ADDR\",\"amount\":\"50000000000000000000\"}" >/dev/null
echo "asset #$AID $SYM token $TOKEN"

step "1. Mô hình AI (offline): thẻ mô hình và mã băm"
CARD="$(call GET /valuation/model "$ISS")"
echo "$CARD" | jq '{version, model_hash, data: {name: .data.name, license: .data.license, synthetic: .data.synthetic, kind: .data.kind}, test_mape: .metrics.test.mape, oot_mape: .metrics.out_of_time.mape, coverage_80: .metrics.test.coverage_80}'
ART="backend/app/services/valuation/model/valuation-ridge-v1.json"
if [[ -f "$ART" ]]; then echo "sha256 của file artifact: 0x$(sha256sum "$ART" | cut -d' ' -f1) (phải trùng model_hash)"; fi

step "2. AI ước tính căn hộ 75 m², 2 phòng ngủ, Quận 7, có sổ hồng"
AI="$(call POST /valuation/estimate "$ISS" "{\"asset_id\":$AID,\"inputs\":{\"property_type\":\"apartment\",\"province\":\"Hồ Chí Minh\",\"district\":\"Quận 7\",\"area_m2\":75,\"bedrooms\":2,\"legal_status\":\"so_do_hong\"}}")"
echo "$AI" | jq '{id, estimate_vnd, low_vnd, high_vnd, estimate_usdc, low_usdc, high_usdc, top_factors: [.contributions[:4][] | "\(.label) \(.percent)%"]}'
AI_ID="$(echo "$AI" | jq -r .id)"; EST="$(echo "$AI" | jq -r .estimate_usdc)"; HIGH="$(echo "$AI" | jq -r .high_usdc)"
gas "AI estimate (off-chain)" "0"

step "3. Thẩm định viên 1 ký (khóa lab, EIP-712) giá = AI × 1,05; investorB nộp (relayer bất kỳ)"
V1=$(( EST * 105 / 100 ))
S="$(call POST /valuation/appraisals/sign "$ADM" "{\"asset_id\":$AID,\"ai_valuation_id\":$AI_ID,\"appraiser_index\":0,\"value_usdc\":\"$V1\",\"valid_days\":90,\"note\":\"Khảo sát hiện trạng\"}")"
echo "$S" | jq '{appraiser: .appraisal.appraiser, value_usdc: .appraisal.value_usdc, report_cid: .appraisal.report_cid, digest}'
R="$(call POST "/valuation/assets/$AID/relay" "$INV_B" "{}")"
gas "relay submitAppraisals (1 thẩm định viên)" "$(echo "$R" | jq -r .gas_used)"
echo "$R" | jq -c '.onchain | {value_usdc, flagged, fresh, appraisers}'
echo "latestValuation on-chain: $(cast call "$ORACLE" "isFresh(address)(bool)" "$TOKEN" --rpc-url "$RPC") (isFresh)"

step "4. Thẩm định viên 2 dùng ví riêng: lấy typed data, ký bằng cast wallet sign --data, tự nộp bằng cast"
tick
P="$(call POST /valuation/appraisals/prepare "$ISS" "{\"asset_id\":$AID,\"ai_valuation_id\":$AI_ID,\"appraiser\":\"$AP2\",\"value_usdc\":\"$EST\",\"valid_days\":30}")"
echo "$P" | jq '.typed_data' >"$WORK/td.json"
echo "digest (server) $(echo "$P" | jq -r .digest)"
echo "digest (contract) $(cast call "$ORACLE" "appraisalDigest((address,uint256,uint256,uint256,uint256,bytes32,bytes32,string,uint64,uint64,uint256))(bytes32)" "$(tuple_of "$WORK/td.json")" --rpc-url "$RPC")"
SIG2="$(cast wallet sign --data --from-file "$WORK/td.json" --private-key "$KEY2")"
echo "chữ ký ${SIG2:0:20}…"
echo "- ký bằng ví KHÔNG được cấp phép rồi nộp ->"
SIG_BAD="$(cast wallet sign --data --from-file "$WORK/td.json" --private-key "$KEY_ROGUE")"
echo "  $(revert_of cast call "$ORACLE" "$SUBMIT_SIG" "[$(tuple_of "$WORK/td.json")]" "[$SIG_BAD]" --from "$B_ADDR" --rpc-url "$RPC")"
echo "- sửa giá trong dữ liệu đã ký (+1 mUSDC) ->"
jq '.message.valueUSDC = ((.message.valueUSDC | tonumber) + 1000000 | tostring)' "$WORK/td.json" >"$WORK/td-tampered.json"
echo "  $(revert_of cast call "$ORACLE" "$SUBMIT_SIG" "[$(tuple_of "$WORK/td-tampered.json")]" "[$SIG2]" --from "$B_ADDR" --rpc-url "$RPC")"
TX="$(cast send "$ORACLE" "$SUBMIT_SIG" "[$(tuple_of "$WORK/td.json")]" "[$SIG2]" --private-key "$INVESTOR_B_KEY" --rpc-url "$RPC" --json | jq -r .transactionHash)"
gas_tx "submitAppraisals bằng cast (ví ngoài, 1 thẩm định viên)" "$TX"
echo "- nộp lại đúng giao dịch đó (replay) ->"
echo "  $(revert_of cast call "$ORACLE" "$SUBMIT_SIG" "[$(tuple_of "$WORK/td.json")]" "[$SIG2]" --from "$A_ADDR" --rpc-url "$RPC")"
echo "valuationCount $(cast call "$ORACLE" "valuationCount(address)(uint256)" "$TOKEN" --rpc-url "$RPC")"

step "5. Biểu quyết rao bán: backend tự chèn requireFreshAppraisal(token) trước lệnh ForSale"
GA="$(call POST "/governance/assets/$AID/enable" "$ISS")"
GOV="$(echo "$GA" | jq -r .governor)"
PR="$(call POST /governance/proposals "$INV_A" "{\"asset_id\":$AID,\"title\":\"Rao bán căn hộ $SYM\",\"actions\":[{\"type\":\"set_status\",\"status\":\"ForSale\",\"note\":\"Theo giá thẩm định\"}]}")"
echo "$PR" | jq -c '[.actions[] | .type]'
PID_ROW="$(echo "$PR" | jq -r .id)"; PID="$(echo "$PR" | jq -r .proposal_id)"
mine_blocks 2
call POST "/governance/proposals/$PID_ROW/vote" "$INV_A" '{"support":"for"}' >/dev/null
DEADLINE="$(cast call "$GOV" "proposalDeadline(uint256)(uint256)" "$PID" --rpc-url "$RPC")"
mine_blocks $(( DEADLINE - $(head_block) + 1 ))
call POST "/governance/proposals/$PID_ROW/queue" "$INV_A" | jq -c '{state, eta}'
echo "- investorB đề xuất rao bán thẳng trên Governor bằng cast, bỏ bước kiểm tra thẩm định ->"
REC="$(echo "$GA" | jq -r .record)"
SET_CALL="$(cast calldata "setStatus(uint8,string)" 1 "Rao ban khong qua tham dinh")"
cast send "$GOV" "propose(address[],uint256[],bytes[],string)" "[$REC]" "[0]" "[$SET_CALL]" "# Rao bán (không qua backend) $SYM" \
  --private-key "$INVESTOR_B_KEY" --rpc-url "$RPC" >/dev/null
call GET "/governance/proposals?asset_id=$AID" "$INV_B" | jq -c '[.[] | {id, title, missing_valuation_guard, actions: [.actions[].type]}]'
echo "  (backend đánh dấu missing_valuation_guard; HĐQT phủ quyết bằng multisig cancel_proposal khi nó vào timelock)"
wait_seconds "$(( $(echo "$GA" | jq -r .timelock_delay_seconds) + 2 ))"

step "6. Một thẩm định viên ký giá gấp đôi mức cao của AI -> hợp đồng gắn cờ -> lệnh rao bán bị chặn"
V_HIGH=$(( HIGH * 2 ))
call POST /valuation/appraisals/sign "$ADM" "{\"asset_id\":$AID,\"ai_valuation_id\":$AI_ID,\"appraiser_index\":0,\"value_usdc\":\"$V_HIGH\",\"valid_days\":90}" >/dev/null
R="$(call POST "/valuation/assets/$AID/relay" "$ISS" "{}")"
echo "$R" | jq -c '.onchain | {value_usdc, flagged, deviation_from_ai_pct}'
echo "requireFreshAppraisal -> $(revert_of cast call "$ORACLE" "requireFreshAppraisal(address)" "$TOKEN" --rpc-url "$RPC")"
echo "execute đề xuất rao bán ->"
call POST "/governance/proposals/$PID_ROW/execute" "$INV_A" >/dev/null || true

step "7. Ý kiến thứ hai: thẩm định viên 1 và 2 cùng ký, nộp một lô 2 chữ ký -> hết gắn cờ -> rao bán thực thi"
tick
call POST /valuation/appraisals/sign "$ADM" "{\"asset_id\":$AID,\"ai_valuation_id\":$AI_ID,\"appraiser_index\":0,\"value_usdc\":\"$V_HIGH\",\"valid_days\":90}" >/dev/null
call POST /valuation/appraisals/sign "$ADM" "{\"asset_id\":$AID,\"ai_valuation_id\":$AI_ID,\"appraiser_index\":1,\"value_usdc\":\"$(( V_HIGH * 104 / 100 ))\",\"valid_days\":90}" >/dev/null
R="$(call POST "/valuation/assets/$AID/relay" "$INV_B" "{}")"
gas "relay submitAppraisals (lô 2 thẩm định viên, trung vị)" "$(echo "$R" | jq -r .gas_used)"
echo "$R" | jq -c '{appraisers, onchain: (.onchain | {value_usdc, flagged})}'
E="$(call POST "/governance/proposals/$PID_ROW/execute" "$INV_A")"
gas "governance execute (guard requireFreshAppraisal + setStatus)" "$(echo "$E" | jq -r .gas_used)"
echo "trạng thái tài sản: $(echo "$E" | jq -r '.asset.property_status // .state')"

step "8. Bán sơ cấp: giá lệch quá 20% so với giá thẩm định -> backend chặn"
PER_TOKEN=$(( $(echo "$R" | jq -r .onchain.value_usdc) / 1000 ))
call GET "/valuation/assets/$AID/price-check?price_per_token=$(( PER_TOKEN * 2 ))" "$ISS" | jq -c '{level, deviation, band}'
call POST /sales "$ISS" "{\"asset_id\":$AID,\"amount\":\"100000000000000000000\",\"price_per_token\":\"$(( PER_TOKEN * 2 ))\"}" >/dev/null || true

step "9. Multisig 2-of-3 đình chỉ thẩm định viên 2 ngay (emergencyRevoke, không timelock)"
tick
PEND="$(call POST /valuation/appraisals/sign "$ADM" "{\"asset_id\":$AID,\"ai_valuation_id\":$AI_ID,\"appraiser_index\":1,\"value_usdc\":\"$EST\",\"valid_days\":90}" | jq -r .appraisal.id)"
T="$(call POST /governance/multisig/transactions "$ADM" "{\"action\":\"suspend_appraiser\",\"appraiser\":\"$AP2\",\"note\":\"Nghi lộ khóa\"}")"
TROW="$(echo "$T" | jq -r .id)"
call POST "/governance/multisig/transactions/$TROW/confirm" "$ADM" '{"signer":"board1"}' >/dev/null
X="$(call POST "/governance/multisig/transactions/$TROW/execute" "$ADM")"
gas "multisig execute (đình chỉ thẩm định viên)" "$(echo "$X" | jq -r .gas_used)"
echo "license($AP2): $(cast call "$ORACLE" "license(address)(string,uint64,bool)" "$AP2" --rpc-url "$RPC" | paste -sd' ')"
echo "- bản đã ký trước khi bị đình chỉ, đem nộp ->"
call POST "/valuation/assets/$AID/relay" "$INV_A" "{\"appraisal_ids\":[$PEND]}" >/dev/null || true
echo "- cấp lại quyền (admin, trước khi bàn giao; sau bàn giao: multisig + AdminTimelock)"
if A2="$(call POST /valuation/appraisers "$ADM" "{\"address\":\"$AP2\",\"license_id\":\"LAB-TDV-002\"}")"; then
  gas "addAppraiser" "$(echo "$A2" | jq -r .gas_used)"
fi

if [[ "$LAB_CHAIN" == anvil ]]; then
  step "10. Hết hạn: ký hiệu lực 1 ngày, tua 2 ngày -> không nộp được (on-chain sẽ revert Expired)"
  tick
  ID="$(call POST /valuation/appraisals/sign "$ADM" "{\"asset_id\":$AID,\"ai_valuation_id\":$AI_ID,\"appraiser_index\":0,\"value_usdc\":\"$EST\",\"valid_days\":1}" | jq -r .appraisal.id)"
  wait_seconds $(( 2 * 86400 ))
  call POST "/valuation/assets/$AID/relay" "$INV_A" "{\"appraisal_ids\":[$ID]}" >/dev/null || true
  call GET "/valuation/assets/$AID" "$ISS" | jq -c ".appraisals[] | select(.id == $ID) | {id, status, error}"
else
  echo; echo "(Bước 10, hết hạn sau 1 ngày, chỉ chạy trên Anvil vì cần tua thời gian.)"
fi

step "Bảng gas ($GAS_OUT)"
python3 -c 'import sys
for l in open(sys.argv[1], encoding="utf-8"):
    k, v = l.rstrip("\n").split("\t")
    print(f"{k:<62} {v:>10}")' "$GAS_OUT"
