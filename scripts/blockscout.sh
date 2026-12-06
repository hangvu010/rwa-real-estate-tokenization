#!/usr/bin/env bash
# Bật/tắt Blockscout cho mạng Besu chạy bằng Docker:  bash scripts/blockscout.sh up|down|logs
# up:   cần `make besu-up` (Docker) trước; mở http://localhost:${BLOCKSCOUT_PORT:-4000}
# down: giữ DB index; BLOCKSCOUT_WIPE=1 để xóa DB (Blockscout sẽ index lại từ khối 0).
set -euo pipefail
# shellcheck source=besu-lib.sh
source "$(dirname "$0")/besu-lib.sh"
BS_FILE="$BESU_DIR/blockscout/docker-compose.yml"
PORT="${BLOCKSCOUT_PORT:-4000}"
bs() {
  if docker compose version >/dev/null 2>&1; then docker compose -f "$BS_FILE" "$@"; else docker-compose -f "$BS_FILE" "$@"; fi
}
command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 \
  || { echo "error: Blockscout cần Docker (Docker Desktop + WSL integration hoặc docker-ce trong WSL)." >&2; exit 1; }

case "${1:-up}" in
  up)
    docker network inspect ttcs-besu_besu >/dev/null 2>&1 \
      || { echo "error: chưa có mạng docker ttcs-besu_besu. Chạy make besu-up (Docker) trước." >&2; exit 1; }
    besu_chain_ok || { echo "error: Besu chưa trả lời ở $BESU_RPC_URL." >&2; exit 1; }
    echo "==> Blockscout (lần đầu kéo image có thể mất vài phút)"
    bs up -d
    echo "==> chờ API http://localhost:$PORT/api/v2/stats"
    for _ in $(seq 1 120); do
      if out="$(curl -sf -m 3 "http://localhost:$PORT/api/v2/stats")"; then
        echo "Blockscout đã chạy: http://localhost:$PORT  ($(python3 -c 'import json,sys; d=json.loads(sys.argv[1]); print(d.get("total_blocks"), "khối,", d.get("total_transactions"), "giao dịch đã index")' "$out"))"
        echo "Xác minh mã nguồn hợp đồng: make blockscout-verify"
        exit 0
      fi
      sleep 5
    done
    echo "error: Blockscout chưa lên sau 10 phút. Xem: bash scripts/blockscout.sh logs" >&2
    exit 1
    ;;
  down)
    if [[ "${BLOCKSCOUT_WIPE:-0}" == 1 ]]; then bs down -v; else bs down; fi
    ;;
  logs)
    bs logs -f --tail 80 backend
    ;;
  *)
    echo "usage: $0 up|down|logs" >&2; exit 2 ;;
esac
