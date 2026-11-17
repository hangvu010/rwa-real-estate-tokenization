#!/usr/bin/env bash
# Stop the lab and delete persisted chain + DB + deployment artifacts.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# CHAIN=besu wipes the Besu lab instead (chain data, lab-besu.db, deployments/besu.json).
if [[ "${CHAIN:-anvil}" == besu ]]; then
  exec bash "$ROOT/scripts/besu-reset.sh"
fi

bash "$ROOT/scripts/demo-down.sh"

rm -f "$ROOT/scripts/.run/anvil-state.json"
rm -rf "$ROOT/scripts/.run/ipfs"
rm -f "$ROOT/backend/data/lab.db" \
  "$ROOT/backend/data/lab.db-journal" \
  "$ROOT/backend/data/lab.db-wal" \
  "$ROOT/backend/data/lab.db-shm"
rm -f "$ROOT/deployments/local.json"
rm -rf "$ROOT/contracts/broadcast"

echo "demo-reset complete"
echo "  removed scripts/.run/anvil-state.json"
echo "  removed scripts/.run/ipfs (Kubo repo; the ipfs binary under scripts/.run/bin is kept)"
echo "  removed backend/data/lab.db"
echo "  removed deployments/local.json"
echo "  removed contracts/broadcast"
