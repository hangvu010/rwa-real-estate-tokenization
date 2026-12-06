# shellcheck shell=bash
# Shared helpers for besu-up/down/reset. Sourced, not executed.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BESU_DIR="$ROOT/besu"
RUN="$ROOT/scripts/.run"
BESU_RPC_PORT="${BESU_RPC_PORT:-8546}"
BESU_RPC_URL="${BESU_RPC_URL:-http://127.0.0.1:$BESU_RPC_PORT}"
BESU_CHAIN_ID=2026
COMPOSE_FILE="$BESU_DIR/docker-compose.yml"
NATIVE_DATA="$RUN/besu"

# BESU_MODE=docker (default when Docker is usable) | native (a local besu binary,
# e.g. on a machine without Docker; set BESU_BIN or put besu on PATH).
besu_mode() {
  if [[ -n "${BESU_MODE:-}" ]]; then
    echo "$BESU_MODE"
  elif command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    echo docker
  elif [[ -n "${BESU_BIN:-}" ]] || command -v besu >/dev/null 2>&1; then
    echo native
  else
    echo none
  fi
}

compose() {
  if docker compose version >/dev/null 2>&1; then
    docker compose -f "$COMPOSE_FILE" "$@"
  else
    docker-compose -f "$COMPOSE_FILE" "$@"
  fi
}

besu_rpc() {
  curl -sf -m 3 -X POST -H 'content-type: application/json' \
    --data "{\"jsonrpc\":\"2.0\",\"method\":\"$1\",\"params\":${2:-[]},\"id\":1}" "$BESU_RPC_URL"
}

besu_block() {
  local out
  out="$(besu_rpc eth_blockNumber 2>/dev/null)" || return 1
  python3 -c 'import json,sys; print(int(json.loads(sys.argv[1])["result"], 16))' "$out"
}

besu_chain_ok() {
  local out
  out="$(besu_rpc eth_chainId 2>/dev/null)" || return 1
  [[ "$(python3 -c 'import json,sys; print(int(json.loads(sys.argv[1])["result"], 16))' "$out")" == "$BESU_CHAIN_ID" ]]
}

native_pids() {
  local cmdf cmd pid
  for cmdf in /proc/[0-9]*/cmdline; do
    [[ -r "$cmdf" ]] || continue
    cmd="$(tr '\0' ' ' < "$cmdf" 2>/dev/null || true)"
    [[ "$cmd" == *"$NATIVE_DATA/validator"* && "$cmd" == *besu* ]] || continue
    pid="${cmdf#/proc/}"; pid="${pid%/cmdline}"
    [[ "$pid" == "$$" ]] && continue
    echo "$pid"
  done
}

# ---------------------------------------------------------------------------
# Per-node helpers (network demos: scripts/besu-fault-demo.sh, besu-validator-vote.sh).
# Every node exposes its own RPC on localhost so a demo can ask each node for its view:
#   validator1 -> $BESU_RPC_PORT (8546), validatorN -> BESU_RPC_PORT_N (default 8545+N),
#   validator5 (the extra node, docker profile "validator5") -> 8550.
# Demos never stop validator1, because the lab (backend, cast) talks to it.
BESU_RPC_API="ETH,NET,WEB3,QBFT,TXPOOL,TRACE,DEBUG"

node_rpc_port() {
  local i="$1" var="BESU_RPC_PORT_$1"
  if [[ "$i" == 1 ]]; then echo "$BESU_RPC_PORT"; else echo "${!var:-$((BESU_RPC_PORT + i - 1))}"; fi
}

node_rpc_url() { echo "http://127.0.0.1:$(node_rpc_port "$1")"; }

node_address() { cat "$BESU_DIR/nodes/validator$1/address"; }

# rpc_at URL METHOD [PARAMS_JSON] -> raw JSON response (fails if the node does not answer in 3 s)
rpc_at() {
  curl -sf -m 3 -X POST -H 'content-type: application/json' \
    --data "{\"jsonrpc\":\"2.0\",\"method\":\"$2\",\"params\":${3:-[]},\"id\":1}" "$1"
}

# node_block N -> block height seen by node N, or empty if the node is down
node_block() {
  local out
  out="$(rpc_at "$(node_rpc_url "$1")" eth_blockNumber 2>/dev/null)" || return 1
  python3 -c 'import json,sys; print(int(json.loads(sys.argv[1])["result"], 16))' "$out"
}

node_peers() {
  local out
  out="$(rpc_at "$(node_rpc_url "$1")" net_peerCount 2>/dev/null)" || return 1
  python3 -c 'import json,sys; print(int(json.loads(sys.argv[1])["result"], 16))' "$out"
}

native_bin() { echo "${BESU_BIN:-$(command -v besu)}"; }

native_node_pid() {
  local i="$1" cmdf cmd pid
  for cmdf in /proc/[0-9]*/cmdline; do
    [[ -r "$cmdf" ]] || continue
    cmd="$(tr '\0' ' ' < "$cmdf" 2>/dev/null || true)"
    [[ "$cmd" == *"--data-path=$NATIVE_DATA/validator$i "* && "$cmd" == *besu* ]] || continue
    pid="${cmdf#/proc/}"; pid="${pid%/cmdline}"
    [[ "$pid" == "$$" ]] && continue
    echo "$pid"; return 0
  done
  return 1
}

# Start native node i (1..5) with the same genesis and dev key as the Docker service.
native_start_node() {
  local i="$1" bin enode1
  bin="$(native_bin)"
  [[ -x "$bin" ]] || { echo "error: besu binary not found (set BESU_BIN)" >&2; return 1; }
  native_node_pid "$i" >/dev/null && return 0
  enode1="enode://$(cut -c3- "$BESU_DIR/nodes/validator1/key.pub")@127.0.0.1:30303"
  mkdir -p "$NATIVE_DATA/validator$i"
  local args=(
    --genesis-file="$BESU_DIR/genesis.json"
    --data-path="$NATIVE_DATA/validator$i"
    --node-private-key-file="$BESU_DIR/nodes/validator$i/key"
    --min-gas-price=0
    --revert-reason-enabled=true
    --p2p-host=127.0.0.1
    --p2p-port=$((30302 + i))
    --metrics-enabled=false
    --rpc-http-enabled --rpc-http-host=127.0.0.1 --rpc-http-port="$(node_rpc_port "$i")"
    --rpc-http-api="$BESU_RPC_API" --rpc-http-cors-origins='*' --rpc-http-max-active-connections=500
    --host-allowlist='*'
  )
  [[ "$i" != 1 ]] && args+=(--bootnodes="$enode1")
  BESU_OPTS="${BESU_OPTS:--Xmx384m}" nohup "$bin" "${args[@]}" >>"$NATIVE_DATA/validator$i.log" 2>&1 &
  echo $! >"$NATIVE_DATA/validator$i.pid"
}

native_stop_node() {
  local pid
  pid="$(native_node_pid "$1")" || return 0
  kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 60); do kill -0 "$pid" 2>/dev/null || return 0; sleep 0.5; done
  kill -KILL "$pid" 2>/dev/null || true
}

# node_stop / node_start N: stop or (re)start one node, keeping its chain data.
node_stop() {
  if [[ "$(besu_mode)" == docker ]]; then
    COMPOSE_PROFILES=validator5 compose stop "validator$1" >/dev/null 2>&1
  else
    native_stop_node "$1"
  fi
}

node_start() {
  if [[ "$(besu_mode)" == docker ]]; then
    if [[ "$1" == 5 ]]; then
      BESU_RPC_PORT="$BESU_RPC_PORT" compose --profile validator5 up -d validator5 >/dev/null 2>&1
    else
      COMPOSE_PROFILES=validator5 compose start "validator$1" >/dev/null 2>&1
    fi
  else
    native_start_node "$1"
  fi
}
