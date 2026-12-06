#!/usr/bin/env bash
# Demo quản trị validator bằng bỏ phiếu QBFT (block-header voting):
#   1. Bật node thứ 5 (validator5) như một full node thường, chờ nó đồng bộ.
#   2. Đa số validator (> 50%) gọi qbft_proposeValidatorVote(addr5, true) → validator5 được thêm.
#      So sánh qbft_getValidatorsByBlockNumber trước/sau, xem validator5 đề xuất khối (qbft_getSignerMetrics).
#   3. Đa số validator mới bỏ phiếu loại validator5 (false) → về lại 4 validator, tắt node5.
# Chạy: make besu-validator-vote (mạng 4 validator phải đang chạy). KEEP_NODE5=1 để giữ node5 chạy sau demo.
set -euo pipefail
# shellcheck source=besu-net-common.sh
source "$(dirname "$0")/besu-net-common.sh"

ADDR5="$(node_address 5)"
METRIC_SECS="${METRIC_SECS:-16}"

has_validator() { validators_at latest | grep -qx "${ADDR5,,}"; }
count_validators() { validators_at latest | wc -l | tr -d ' '; }

# first_block_where WANT(true|false) FROM -> first block >= FROM whose validator set (in) contains ADDR5 == WANT
first_block_where() {
  local want="$1" b="$2" top got
  top="$(besu_block)"
  for ((; b <= top; b++)); do
    if validators_at "$b" | grep -qx "${ADDR5,,}"; then got=true; else got=false; fi
    [[ "$got" == "$want" ]] && { echo "$b"; return 0; }
  done
  return 1
}

vote() {  # vote NODE true|false
  local out
  out="$(rpc_at "$(node_rpc_url "$1")" qbft_proposeValidatorVote "[\"$ADDR5\", $2]")" || die "validator$1 không nhận phiếu (RPC $(node_rpc_url "$1"))"
  say "  validator$1 ($(node_address "$1")) bỏ phiếu $( [[ $2 == true ]] && echo THÊM || echo LOẠI ) validator5 → $(python3 -c 'import json,sys; print(json.loads(sys.argv[1]).get("result"))' "$out")"
}

discard() {  # discard NODE: xóa phiếu đang treo để node không tiếp tục bỏ phiếu ở các khối sau
  rpc_at "$(node_rpc_url "$1")" qbft_discardValidatorVote "[\"$ADDR5\"]" >/dev/null 2>&1 || true
}

signer_metrics() {
  local from="$1" out
  out="$(rpc_at "$BESU_RPC_URL" qbft_getSignerMetrics "[\"0x$(printf %x "$from")\", \"latest\"]")" || return 0
  python3 - "$out" "$ROOT/besu/nodes" <<'PY'
import json, sys, pathlib
names = {}
for d in pathlib.Path(sys.argv[2]).glob("validator*/address"):
    names[d.read_text().strip().lower()] = d.parent.name
for m in json.loads(sys.argv[1])["result"]:
    a = m["address"].lower()
    print(f"           - {names.get(a, a):11s} đề xuất {int(m['proposedBlockCount'], 16):3d} khối, khối gần nhất #{int(m['lastProposedBlockNumber'], 16)}")
PY
}

# ---------------------------------------------------------------------------
section "0. Kiểm tra mạng (chế độ $(besu_mode), RPC $BESU_RPC_URL)"
besu_chain_ok || die "Không thấy Besu chainId $BESU_CHAIN_ID ở $BESU_RPC_URL. Chạy: make besu-up."
if has_validator; then
  say "validator5 đang là validator từ lần chạy trước — bỏ phiếu loại trước khi demo."
fi
print_validators latest

# ---------------------------------------------------------------------------
section "1. Bật node thứ 5 ($ADDR5) như full node thường"
node_start 5
wait_until 120 node_block 5 >/dev/null 2>&1 || die "node5 chưa trả lời RPC $(node_rpc_url 5)"
T0="$(now)"
wait_until 180 bash -c "source '$ROOT/scripts/besu-lib.sh'; h=\$(node_block 5) || exit 1; (( h + 1 >= \$(besu_block) ))" \
  || die "node5 chưa đồng bộ kịp sau 180 s"
say "node5 đã đồng bộ sau $(elapsed "$T0")s: $(nodes_line 5)"
say "node5 có $(node_peers 5) peer. Lúc này nó chỉ nhận và kiểm tra khối, KHÔNG được ký khối."

# ---------------------------------------------------------------------------
if ! has_validator; then
  N="$(count_validators)"; NEED=$(( N / 2 + 1 ))
  section "2. Bỏ phiếu THÊM validator5 (cần > 50% của $N validator = $NEED phiếu)"
  START="$(besu_block)"
  say "Trước khi bỏ phiếu (khối #$START):"
  print_validators "$START"
  for i in $(seq 1 "$NEED"); do vote "$i" true; done
  say "Phiếu được ghi vào header của khối do chính validator đó đề xuất; khi đủ đa số thì tập validator đổi."
  T0="$(now)"
  wait_until 120 has_validator || die "Chưa thấy validator5 trong tập validator sau 120 s"
  ADDED_AT="$(first_block_where true "$START")"
  for i in $(seq 1 "$NEED"); do discard "$i"; done
  say "✓ validator5 vào tập validator sau $(elapsed "$T0")s, có hiệu lực từ khối #$ADDED_AT (khối #$((ADDED_AT - 1)) vẫn là $N validator)"
  print_validators "$((ADDED_AT - 1))"
  print_validators "$ADDED_AT"
  say "Với n=5: f vẫn = 1 (cần n = 3f+1 = 7 mới chịu được 2 lỗi), nhưng quorum tăng từ 3 lên 4."
  say "→ Thêm 1 validator KHÔNG tăng khả năng chịu lỗi; 5 node vẫn chỉ chịu được 1 node hỏng."
  say "Chờ ${METRIC_SECS}s để validator5 tới lượt đề xuất khối (round-robin)…"
  sleep "$METRIC_SECS"
  say "Thống kê đề xuất khối từ #$ADDED_AT tới nay (qbft_getSignerMetrics):"
  signer_metrics "$ADDED_AT"
fi

# ---------------------------------------------------------------------------
N="$(count_validators)"; NEED=$(( N / 2 + 1 ))
section "3. Bỏ phiếu LOẠI validator5 (cần > 50% của $N validator = $NEED phiếu)"
START="$(besu_block)"
for i in $(seq 1 "$NEED"); do vote "$i" false; done
T0="$(now)"
wait_until 120 bash -c "! (source '$ROOT/scripts/besu-net-common.sh'; validators_at latest | grep -qx '${ADDR5,,}')" \
  || die "validator5 vẫn còn trong tập validator sau 120 s"
REMOVED_AT="$(first_block_where false "$START")"
for i in $(seq 1 "$NEED"); do discard "$i"; done
say "✓ validator5 bị loại sau $(elapsed "$T0")s, có hiệu lực từ khối #$REMOVED_AT"
print_validators "$REMOVED_AT"
say "Quay về n=4: f=1, quorum=3."

if [[ "${KEEP_NODE5:-0}" == 1 ]]; then
  say "KEEP_NODE5=1: node5 vẫn chạy như full node (RPC $(node_rpc_url 5))."
else
  node_stop 5
  say "Đã tắt node5 (dữ liệu giữ lại). Mạng: $(nodes_line 4)"
fi

section "Tóm tắt"
cat <<TXT
  - Validator được thêm/bớt bằng phiếu của chính các validator hiện tại (qbft_proposeValidatorVote),
    cần hơn 50% đồng ý; không ai tự ý chèn node vào được.
  - Lịch sử tập validator nằm trong header từng khối, kiểm lại được bằng qbft_getValidatorsByBlockNumber.
  - n=4 → f=1, quorum=3;  n=5 → f=1, quorum=4;  n=7 → f=2, quorum=5.
TXT
