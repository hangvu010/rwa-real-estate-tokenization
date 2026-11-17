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
