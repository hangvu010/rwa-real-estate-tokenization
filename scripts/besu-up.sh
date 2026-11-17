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
    BIN="${BESU_BIN:-$(command -v besu)}"
    echo "==> Besu QBFT (native, $BIN)"
    if [[ -n "$(native_pids)" ]]; then
      echo "Besu nodes already running"
    else
      enode1="enode://$(cut -c3- "$BESU_DIR/nodes/validator1/key.pub")@127.0.0.1:30303"
      for i in 1 2 3 4; do
        mkdir -p "$NATIVE_DATA/validator$i"
        args=(
          --genesis-file="$BESU_DIR/genesis.json"
          --data-path="$NATIVE_DATA/validator$i"
          --node-private-key-file="$BESU_DIR/nodes/validator$i/key"
          --min-gas-price=0
          --revert-reason-enabled=true
          --p2p-host=127.0.0.1
          --p2p-port=$((30302 + i))
          --metrics-enabled=false
        )
        if [[ "$i" == 1 ]]; then
          args+=(--rpc-http-enabled --rpc-http-host=127.0.0.1 --rpc-http-port="$BESU_RPC_PORT"
            --rpc-http-api=ETH,NET,WEB3,QBFT,TXPOOL --rpc-http-cors-origins='*' --rpc-http-max-active-connections=500 --host-allowlist='*')
        else
          args+=(--bootnodes="$enode1" --rpc-http-enabled=false)
        fi
        BESU_OPTS="${BESU_OPTS:--Xmx384m}" nohup "$BIN" "${args[@]}" >"$NATIVE_DATA/validator$i.log" 2>&1 &
        echo $! >"$NATIVE_DATA/validator$i.pid"
      done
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
