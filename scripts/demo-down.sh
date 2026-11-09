#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$ROOT/scripts/.run"

stop_pid() {
  local name="$1"
  local file="$RUN/$name.pid"
  if [[ -f "$file" ]]; then
    local pid
    pid="$(cat "$file")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
      echo "Stopped $name ($pid)"
    fi
    rm -f "$file"
  fi
}

stop_pid web
stop_pid api
stop_pid anvil

# Also kill stray listeners if pid files missing
pkill -f "uvicorn app.main:app" 2>/dev/null || true
pkill -f "next dev" 2>/dev/null || true
# only kill anvil we started on 8545 if still up from this lab
if [[ -f "$RUN/anvil.log" ]]; then
  pkill -f "anvil --host 127.0.0.1 --port 8545" 2>/dev/null || true
fi

echo "demo-down complete"
