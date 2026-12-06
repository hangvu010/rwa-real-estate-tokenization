#!/usr/bin/env bash
# Stop the Besu network. Chain data is kept (Docker volumes / scripts/.run/besu).
set -euo pipefail
# shellcheck source=besu-lib.sh
source "$(dirname "$0")/besu-lib.sh"
MODE="$(besu_mode)"
if [[ "$MODE" == docker ]]; then
  # validator5 lives in an optional profile; name it so `down` removes it as well.
  COMPOSE_PROFILES=validator5 compose down
fi
mapfile -t pids < <(native_pids)
if [[ ${#pids[@]} -gt 0 ]]; then
  echo "Stopping native Besu nodes: ${pids[*]}"
  kill -TERM "${pids[@]}" 2>/dev/null || true
  for _ in $(seq 1 60); do
    alive=0
    for p in "${pids[@]}"; do kill -0 "$p" 2>/dev/null && alive=1; done
    [[ "$alive" == 0 ]] && break
    sleep 0.5
  done
fi
echo "Besu stopped (data kept)"
