#!/usr/bin/env bash
# Start the private 4-validator Besu QBFT network (chainId 2026, RPC localhost:8546)
# and wait until it produces blocks. Docker Compose by default; BESU_MODE=native
# runs four local besu processes instead (same genesis and dev keys).
set -euo pipefail
# shellcheck source=besu-lib.sh
source "$(dirname "$0")/besu-lib.sh"
mkdir -p "$RUN"
MODE="$(besu_mode)"

case "$MODE" in
  docker)
    echo "==> Besu QBFT (Docker, image hyperledger/besu:${BESU_VERSION:-26.11.0})"
    BESU_RPC_PORT="$BESU_RPC_PORT" compose up -d
    ;;
  native)
    echo "==> Besu QBFT (native, $(native_bin))"
    if [[ -n "$(native_pids)" ]]; then
      echo "Besu nodes already running"
    else
      # Each node gets its own RPC (validator1 on $BESU_RPC_PORT, validatorN on 8545+N) so the
      # network demos can ask every node for its view. validator5 is only started by
      # scripts/besu-validator-vote.sh.
      for i in 1 2 3 4; do native_start_node "$i"; done
    fi
    ;;
  *)
    echo "error: Docker is not available and no besu binary was found." >&2
    echo "Install Docker (Docker Desktop with WSL integration, or docker-ce in WSL), then: make besu-up" >&2
    echo "Or run natively: BESU_MODE=native BESU_BIN=/path/to/besu make besu-up (Java 25+)." >&2
    exit 1
    ;;
esac

echo "==> waiting for RPC $BESU_RPC_URL and new blocks"
first=""
for _ in $(seq 1 90); do
  if besu_chain_ok && b="$(besu_block)"; then
    if [[ -z "$first" ]]; then
      first="$b"
    elif (( b > first )); then
      echo "Besu QBFT is up: chainId $BESU_CHAIN_ID, block $b, RPC $BESU_RPC_URL"
      exit 0
    fi
  fi
  sleep 2
done
echo "error: Besu did not start producing blocks within 3 minutes." >&2
if [[ "$MODE" == docker ]]; then compose ps >&2 || true; compose logs --tail 30 >&2 || true
else tail -n 30 "$NATIVE_DATA"/validator1.log >&2 || true; fi
exit 1
