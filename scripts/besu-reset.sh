#!/usr/bin/env bash
# Stop Besu and wipe its chain data plus the Besu lab DB and deployment file.
# The Anvil lab (anvil-state.json, lab.db, deployments/local.json) is not touched.
set -euo pipefail
# shellcheck source=besu-lib.sh
source "$(dirname "$0")/besu-lib.sh"
CHAIN=besu bash "$ROOT/scripts/demo-down.sh" || true
bash "$ROOT/scripts/besu-down.sh"
if [[ "$(besu_mode)" == docker ]]; then
  COMPOSE_PROFILES=validator5 compose down -v
fi
rm -rf "$NATIVE_DATA"
rm -f "$ROOT/backend/data/lab-besu.db" "$ROOT/backend/data/lab-besu.db-journal" \
  "$ROOT/backend/data/lab-besu.db-wal" "$ROOT/backend/data/lab-besu.db-shm"
rm -f "$ROOT/deployments/besu.json"
echo "besu-reset complete (chain data, backend/data/lab-besu.db, deployments/besu.json removed)"
