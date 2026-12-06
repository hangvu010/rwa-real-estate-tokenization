#!/usr/bin/env bash
# Demo khả năng chịu lỗi của mạng Besu QBFT 4 validator (chainId 2026).
#   1. 4/4 node chạy: khối ra đều (blockperiod 2 s).
#   2. Tắt validator4 (còn 3/4 >= quorum 3): khối vẫn ra; một giao dịch dự án (chuyển AssetToken
#      giữa hai nhà đầu tư đã KYC, qua kiểm tra ERC-3643) vẫn được ghi vào khối.
#   3. Tắt thêm validator3 (còn 2/4 < quorum 3): mạng dừng ra khối; giao dịch gửi lúc này nằm chờ.
#   4. Bật lại validator3 rồi validator4: mạng chạy lại, giao dịch chờ được ghi, node4 bắt kịp.
# validator1 không bao giờ bị tắt vì backend/cast nói chuyện với nó (RPC 8546).
# Chạy: make besu-fault-demo  (Docker hoặc BESU_MODE=native BESU_BIN=... ), mạng phải đang chạy.
# Biến tùy chọn: OBSERVE_SECS (12), HALT_SECS (14), RECOVER_SECS (90), TOKEN (địa chỉ AssetToken).
set -euo pipefail
# shellcheck source=besu-net-common.sh
source "$(dirname "$0")/besu-net-common.sh"

OBSERVE_SECS="${OBSERVE_SECS:-12}"
HALT_SECS="${HALT_SECS:-14}"
RECOVER_SECS="${RECOVER_SECS:-90}"
# Khóa Anvil công khai #3, #4 (investorA, investorB), đã nạp sẵn trong besu/genesis.json. Chỉ dùng cho lab.
KEY_A="${INVESTOR_A_PRIVATE_KEY:-0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6}"
KEY_B="${INVESTOR_B_PRIVATE_KEY:-0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a}"
ADDR_A="$(cast wallet address "$KEY_A")"
ADDR_B="$(cast wallet address "$KEY_B")"
ONE=1000000000000000000   # 1 token (18 số lẻ)

STOPPED=()
restore_nodes() {
  local i
  for i in "${STOPPED[@]}"; do say "Dọn dẹp: bật lại validator$i"; node_start "$i" || true; done
}
trap restore_nodes EXIT

# observe SECS -> in độ cao mỗi 2 s và tổng kết số khối / khoảng cách trung bình
observe() {
  local secs="$1" start end t0 dt
  start="$(besu_block)"; t0="$(now)"
  local stop=$(( $(date +%s) + secs ))
  while (( $(date +%s) < stop )); do
    sleep 2
    say "khối mới nhất #$(besu_block)   ($(nodes_line 4))"
  done
  end="$(besu_block)"; dt="$(elapsed "$t0")"
  if (( end > start )); then
    say "→ $((end - start)) khối mới trong ${dt}s (#$start → #$end), trung bình $(python3 -c "print(f'{$dt/($end-$start):.1f}')")s/khối"
  else
    say "→ KHÔNG có khối mới trong ${dt}s (đứng ở #$end)"
  fi
  LAST_PRODUCED=$((end - start))
}

bal() { cast call "$TOKEN" 'balanceOf(address)(uint256)' "$1" --rpc-url "$BESU_RPC_URL" | awk '{print $1}'; }
whole() { python3 -c "print(int('$1')//10**18)"; }

pick_token() {
  if [[ -n "${TOKEN:-}" ]]; then echo "$TOKEN"; return; fi
  local f n i t b
  f="$(deploy_addr AssetFactory)"
  n="$(cast call "$f" 'assetCount()(uint256)' --rpc-url "$BESU_RPC_URL" | awk '{print $1}')"
  for ((i = 0; i < n; i++)); do
    t="$(cast call "$f" 'allAssets(uint256)(address)' "$i" --rpc-url "$BESU_RPC_URL")"
    b="$(cast call "$t" 'balanceOf(address)(uint256)' "$ADDR_A" --rpc-url "$BESU_RPC_URL" | awk '{print $1}')"
    if python3 -c "import sys; sys.exit(0 if int('$b') >= 2*$ONE else 1)"; then echo "$t"; return; fi
  done
  return 1
}

# ---------------------------------------------------------------------------
section "0. Kiểm tra mạng (chế độ $(besu_mode), RPC $BESU_RPC_URL)"
besu_chain_ok || die "Không thấy Besu chainId $BESU_CHAIN_ID ở $BESU_RPC_URL. Chạy: make besu-up (hoặc make demo-up CHAIN=besu)."
for i in 2 3 4; do
  if ! node_block "$i" >/dev/null 2>&1; then say "validator$i đang tắt, bật lại trước khi demo"; node_start "$i"; fi
done
wait_until 90 bash -c "source '$ROOT/scripts/besu-lib.sh'; for i in 2 3 4; do node_block \$i >/dev/null || exit 1; done" \
  || die "validator2..4 chưa trả lời RPC (cổng $(node_rpc_port 2)-$(node_rpc_port 4))."
print_validators latest
TOKEN="$(pick_token)" || die "Không tìm thấy AssetToken mà investorA giữ >= 2 token. Chạy make demo-up CHAIN=besu và mua token trước, hoặc đặt TOKEN=0x..."
say "Giao dịch dự án dùng để thử: chuyển 1 token $(cast call "$TOKEN" 'symbol()(string)' --rpc-url "$BESU_RPC_URL") ($TOKEN)"
say "  từ investorA $ADDR_A sang investorB $ADDR_B (cả hai đã KYC; AssetToken kiểm tra ERC-3643 trong _update)"

# ---------------------------------------------------------------------------
section "1. Đủ 4/4 validator: quan sát ${OBSERVE_SECS}s"
observe "$OBSERVE_SECS"

# ---------------------------------------------------------------------------
section "2. Tắt validator4 (còn 3/4, quorum = 3 → vẫn đủ)"
H="$(besu_block)"; node_stop 4; STOPPED+=(4)
say "Đã tắt validator4 ở khối #$H. Peer của validator1: $(node_peers 1)"
observe "$OBSERVE_SECS"
(( LAST_PRODUCED > 0 )) || die "Mạng phải tiếp tục ra khối khi chỉ 1 node lỗi."
say "Lưu ý: mỗi lần tới lượt validator4 làm proposer, các node còn lại chờ hết round (requesttimeoutseconds = 4 s) rồi đổi round, nên khối chậm hơn một chút."

say "Gửi giao dịch dự án khi validator4 đang tắt…"
B_BEFORE="$(bal "$ADDR_B")"; T0="$(now)"
RCPT="$(cast send "$TOKEN" 'transfer(address,uint256)' "$ADDR_B" "$ONE" --private-key "$KEY_A" --rpc-url "$BESU_RPC_URL" --json)"
read -r ST BN GAS TX < <(python3 -c 'import json,sys; d=json.loads(sys.argv[1]); print(int(d["status"],16), int(d["blockNumber"],16), int(d["gasUsed"],16), d["transactionHash"])' "$RCPT")
B_AFTER="$(bal "$ADDR_B")"
[[ "$ST" == 1 ]] || die "Giao dịch thất bại (status $ST)"
say "✓ Thành công sau $(elapsed "$T0")s: tx $TX ở khối #$BN, gas $GAS"
say "  số dư investorB: $(whole "$B_BEFORE") → $(whole "$B_AFTER") token"

# ---------------------------------------------------------------------------
section "3. Tắt thêm validator3 (còn 2/4 < quorum 3 → không đủ chữ ký)"
H="$(besu_block)"; node_stop 3; STOPPED+=(3)
say "Đã tắt validator3 ở khối #$H."
PENDING_TX="$(cast send "$TOKEN" 'transfer(address,uint256)' "$ADDR_B" "$ONE" --private-key "$KEY_A" --rpc-url "$BESU_RPC_URL" --async)"
say "Gửi thêm 1 giao dịch chuyển token: $PENDING_TX (vào txpool của validator1)"
observe "$HALT_SECS"
(( LAST_PRODUCED == 0 )) || say "CẢNH BÁO: vẫn có khối mới — kiểm tra lại số node đang chạy."
# eth_getTransactionReceipt trả null khi giao dịch chưa vào khối (cast receipt thì sẽ đứng chờ).
if [[ "$(rpc_at "$BESU_RPC_URL" eth_getTransactionReceipt "[\"$PENDING_TX\"]" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"] is not None)')" == True ]]; then
  say "Giao dịch đã có receipt (bất thường)"
else
  say "Giao dịch $PENDING_TX: CHƯA được ghi (đang chờ trong txpool, không mất)"
  say "  txpool của validator1: $(rpc_at "$BESU_RPC_URL" txpool_besuStatistics | python3 -c 'import json,sys; r=json.load(sys.stdin)["result"]; print(r["localCount"], "giao dịch local,", r["remoteCount"], "remote")')"
fi

# ---------------------------------------------------------------------------
section "4. Bật lại validator3 (3/4 → đủ quorum)"
HALT_AT="$(besu_block)"; T0="$(now)"; node_start 3
say "QBFT nhân đôi thời gian chờ mỗi round (4 s, 8 s, 16 s, …). Mạng dừng càng lâu thì các node còn sống"
say "đang ở round càng cao, node vừa bật phải chờ tới cùng round nên phục hồi càng chậm."
if ! wait_until "$RECOVER_SECS" bash -c "(( \$(source '$ROOT/scripts/besu-lib.sh'; besu_block) > $HALT_AT ))"; then
  # Besu không nhảy round theo f+1 tin nhắn; sau khi dừng lâu, khởi động lại cả các validator còn sống
  # để mọi node về round 0 cùng lúc (txpool chỉ nằm trong RAM nên giao dịch chờ sẽ mất, phải gửi lại).
  say "Sau ${RECOVER_SECS}s chưa có khối: khởi động lại validator1 và validator2 để mọi node về round 0."
  for i in 1 2; do node_stop "$i"; done
  for i in 1 2; do node_start "$i"; done
  RESTARTED_ALL=1
  wait_until 180 bash -c "(( \$(source '$ROOT/scripts/besu-lib.sh'; besu_block 2>/dev/null || echo 0) > $HALT_AT ))" \
    || die "Mạng chưa chạy lại sau khi khởi động lại các validator."
fi
say "✓ Mạng ra khối lại sau $(elapsed "$T0")s kể từ lúc bật validator3: #$HALT_AT → #$(besu_block)"
if [[ "${RESTARTED_ALL:-0}" == 1 ]]; then
  say "Giao dịch chờ $PENDING_TX nằm trong txpool (RAM) của validator1 nên đã mất khi khởi động lại; ví gửi lại là xong."
else
  RCPT="$(cast receipt "$PENDING_TX" --rpc-url "$BESU_RPC_URL" --json)"
  read -r ST BN < <(python3 -c 'import json,sys; d=json.loads(sys.argv[1]); print(int(d["status"],16), int(d["blockNumber"],16))' "$RCPT")
  say "✓ Giao dịch chờ $PENDING_TX đã vào khối #$BN (status $ST)"
fi

section "5. Bật lại validator4 và chờ nó bắt kịp"
T0="$(now)"; node_start 4
say "validator4 vừa khởi động lại, độ cao của nó: $(node_block 4 2>/dev/null || echo 'chưa trả lời')"
wait_until 180 bash -c "source '$ROOT/scripts/besu-lib.sh'; h4=\$(node_block 4) || exit 1; (( h4 + 1 >= \$(besu_block) ))" \
  || die "validator4 chưa bắt kịp sau 180 s."
say "✓ validator4 bắt kịp sau $(elapsed "$T0")s: $(nodes_line 4)"
STOPPED=()
observe "$OBSERVE_SECS"

section "Tóm tắt"
cat <<TXT
  n = 4 validator, f = floor((n-1)/3) = 1, quorum = ceil(2n/3) = 3.
  - Tắt 1 node: còn 3 = quorum → mạng vẫn ra khối, giao dịch dự án vẫn được xác nhận.
  - Tắt 2 node: còn 2 < 3 → mạng DỪNG (an toàn hơn là chia nhánh: QBFT ưu tiên tính nhất quán).
    Giao dịch gửi lúc đó không mất, chỉ chờ trong txpool.
  - Bật lại: đủ quorum là chạy tiếp, node bị tắt tự đồng bộ các khối còn thiếu.
TXT
