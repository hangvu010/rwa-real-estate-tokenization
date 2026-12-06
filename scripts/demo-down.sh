#!/usr/bin/env bash
# Stop the lab. Anvil must get SIGTERM or SIGINT (never SIGKILL) so --state is flushed.
# If the lab runs on Besu (CHAIN=besu, or scripts/.run/chain says so) the Besu nodes are
# stopped too; their chain data is kept.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$ROOT/scripts/.run"
ANVIL_STATE="$RUN/anvil-state.json"
mkdir -p "$RUN"

pid_cmdline() {
  tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null || true
}

# Append a live PID to the named array if its command line contains needle.
add_matching() {
  local -n dest="$1"
  local pid="$2" needle="$3" cmd x
  [[ "$pid" =~ ^[0-9]+$ ]] || return 0
  [[ "$pid" == "$$" ]] && return 0
  kill -0 "$pid" 2>/dev/null || return 0
  cmd="$(pid_cmdline "$pid")"
  [[ "$cmd" == *"$needle"* ]] || return 0
  if [[ ${#dest[@]} -gt 0 ]]; then
    for x in "${dest[@]}"; do
      [[ "$x" == "$pid" ]] && return 0
    done
  fi
  dest+=("$pid")
}

# Only processes started from this checkout (cwd inside $ROOT): another worktree's lab on the
# same machine (other ports) must survive our demo-down.
scan_matching() {
  local arr_name="$1" needle="$2" cmdf pid cwd
  for cmdf in /proc/[0-9]*/cmdline; do
    [[ -r "$cmdf" ]] || continue
    pid="${cmdf#/proc/}"
    pid="${pid%/cmdline}"
    cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
    [[ "$cwd" == "$ROOT" || "$cwd" == "$ROOT/"* ]] || continue
    add_matching "$arr_name" "$pid" "$needle"
  done
}

# Signal every PID, then wait up to ~15s. Returns 0 when all are gone.
signal_and_wait() {
  local sig="$1"
  shift
  local pid i alive
  [[ $# -gt 0 ]] || return 0
  for pid in "$@"; do
    if kill -0 "$pid" 2>/dev/null; then
      echo "Sending SIG$sig to $pid"
      kill "-$sig" "$pid" 2>/dev/null || true
    fi
  done
  for i in $(seq 1 75); do
    alive=0
    for pid in "$@"; do
      if kill -0 "$pid" 2>/dev/null; then
        alive=1
        break
      fi
    done
    if [[ "$alive" == 0 ]]; then
      return 0
    fi
    sleep 0.2
  done
  return 1
}

stop_group() {
  local label="$1"
  shift
  local pid
  [[ $# -gt 0 ]] || return 0
  echo "Stopping $label ($*) with SIGTERM"
  if signal_and_wait TERM "$@"; then
    echo "Stopped $label"
    return 0
  fi
  local survivors=()
  for pid in "$@"; do
    if kill -0 "$pid" 2>/dev/null; then
      survivors+=("$pid")
    fi
  done
  echo "Stopping $label (${survivors[*]}) with SIGINT"
  if signal_and_wait INT "${survivors[@]}"; then
    echo "Stopped $label"
    return 0
  fi
  echo "warning: $label still running after SIGTERM/SIGINT (not sending SIGKILL)" >&2
  return 1
}

anvil_pids=()
api_pids=()
web_pids=()
ipfs_pids=()

if [[ -f "$RUN/anvil.pid" ]]; then
  add_matching anvil_pids "$(cat "$RUN/anvil.pid")" "anvil"
fi
scan_matching anvil_pids "$ANVIL_STATE"
scan_matching anvil_pids "anvil --host 127.0.0.1 --port"

if [[ -f "$RUN/api.pid" ]]; then
  add_matching api_pids "$(cat "$RUN/api.pid")" "uvicorn"
fi
scan_matching api_pids "uvicorn app.main:app"

if [[ -f "$RUN/ipfs.pid" ]]; then
  add_matching ipfs_pids "$(cat "$RUN/ipfs.pid")" "ipfs"
fi
scan_matching ipfs_pids "ipfs daemon"

if [[ -f "$RUN/web.pid" ]]; then
  web_pid="$(cat "$RUN/web.pid")"
  add_matching web_pids "$web_pid" "npm"
  add_matching web_pids "$web_pid" "next"
fi
scan_matching web_pids "next dev"
scan_matching web_pids "next-server"

if [[ ${#web_pids[@]} -gt 0 ]]; then
  stop_group "frontend" "${web_pids[@]}" || true
fi
if [[ ${#ipfs_pids[@]} -gt 0 ]]; then
  stop_group "ipfs" "${ipfs_pids[@]}" || true
fi
if [[ ${#api_pids[@]} -gt 0 ]]; then
  stop_group "api" "${api_pids[@]}" || true
fi

anvil_expects_state=0
if [[ ${#anvil_pids[@]} -gt 0 ]]; then
  for pid in "${anvil_pids[@]}"; do
    if [[ "$(pid_cmdline "$pid")" == *"--state"* ]]; then
      anvil_expects_state=1
    fi
  done
fi

if [[ ${#anvil_pids[@]} -gt 0 ]]; then
  echo "Stopping Anvil with SIGTERM so chain state is written (not SIGKILL)"
  if ! stop_group "anvil" "${anvil_pids[@]}"; then
    echo "error: Anvil did not exit. Refusing SIGKILL so the state file is not skipped." >&2
    exit 1
  fi
  if [[ "$anvil_expects_state" == 1 && ! -s "$ANVIL_STATE" ]]; then
    echo "error: Anvil exited but $ANVIL_STATE is missing or empty." >&2
    exit 1
  fi
fi

rm -f "$RUN/web.pid" "$RUN/api.pid" "$RUN/anvil.pid" "$RUN/ipfs.pid"

CHAIN="${CHAIN:-$(cat "$RUN/chain" 2>/dev/null || echo anvil)}"
if [[ "$CHAIN" == besu ]]; then
  bash "$ROOT/scripts/besu-down.sh"
fi
rm -f "$RUN/chain"

if [[ -s "$ANVIL_STATE" ]]; then
  bytes="$(wc -c < "$ANVIL_STATE" | tr -d ' ')"
  echo "Anvil state saved: $ANVIL_STATE ($bytes bytes)"
fi

echo "demo-down complete"
