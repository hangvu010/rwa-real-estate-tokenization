#!/usr/bin/env bash
# Ảnh chụp nhanh mạng Besu: từng node (độ cao, peer), tập validator, khối mới nhất.
set -euo pipefail
# shellcheck source=besu-net-common.sh
source "$(dirname "$0")/besu-net-common.sh"
besu_chain_ok || die "Không thấy Besu chainId $BESU_CHAIN_ID ở $BESU_RPC_URL (make besu-up)."
section "Mạng Besu QBFT (chế độ $(besu_mode))"
for i in 1 2 3 4 5; do
  if h="$(node_block "$i" 2>/dev/null)"; then
    say "validator$i  RPC $(node_rpc_url "$i")  khối #$h  peer $(node_peers "$i")  $(node_address "$i")"
  elif [[ "$i" != 5 ]]; then
    say "validator$i  RPC $(node_rpc_url "$i")  TẮT"
  fi
done
print_validators latest
rpc_at "$BESU_RPC_URL" eth_getBlockByNumber '["latest", false]' | python3 -c "$(cat <<'PY'
import json, sys, datetime
b = json.load(sys.stdin)["result"]
n, t, k = int(b["number"], 16), int(b["timestamp"], 16), len(b["transactions"])
print(f"           khối mới nhất #{n} lúc {datetime.datetime.fromtimestamp(t):%H:%M:%S}, {k} giao dịch")
PY
)"
