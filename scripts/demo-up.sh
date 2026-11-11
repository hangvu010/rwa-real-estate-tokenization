#!/usr/bin/env bash
# Start Anvil (persistent state), deploy only if needed, migrate, seed, API, web.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.foundry/bin:$HOME/.local/bin:$PATH"

RUN="$ROOT/scripts/.run"
ANVIL_STATE="$RUN/anvil-state.json"
DEPLOY_JSON="$ROOT/deployments/local.json"
ANVIL_RPC="${ANVIL_RPC_URL:-http://127.0.0.1:8545}"

# Fail before starting the chain if Python tooling is missing.
if [[ -d "$ROOT/.venv" ]]; then
  PY="$ROOT/.venv/bin/python"
  ALEMBIC="$ROOT/.venv/bin/alembic"
  UVICORN="$ROOT/.venv/bin/uvicorn"
  if [[ ! -x "$PY" || ! -x "$ALEMBIC" || ! -x "$UVICORN" ]]; then
    echo "error: .venv exists but python, alembic, or uvicorn is missing." >&2
    echo "Hint: source .venv/bin/activate && pip install -r backend/requirements.txt" >&2
    exit 1
  fi
  echo "Using virtualenv $ROOT/.venv"
else
  PY="$(command -v python3 || true)"
  ALEMBIC="$(command -v alembic || true)"
  UVICORN="$(command -v uvicorn || true)"
  if [[ -z "$ALEMBIC" || ! -x "$ALEMBIC" ]]; then
    echo "error: alembic was not found." >&2
    echo "Hint: source .venv/bin/activate" >&2
    echo "  python3 -m venv .venv && source .venv/bin/activate && pip install -r backend/requirements.txt" >&2
    exit 1
  fi
  if [[ -z "$PY" || ! -x "$PY" || -z "$UVICORN" || ! -x "$UVICORN" ]]; then
    echo "error: python3 or uvicorn was not found." >&2
    echo "Hint: source .venv/bin/activate && pip install -r backend/requirements.txt" >&2
    exit 1
  fi
fi

mkdir -p "$ROOT/backend/data" "$RUN" "$ROOT/deployments"

if [[ ! -f "$ROOT/.env" ]]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  echo "Created .env from .env.example"
fi
set -a
# shellcheck disable=SC1091
source "$ROOT/.env"
set +a

export DATABASE_URL="${DATABASE_URL:-sqlite:///$ROOT/backend/data/lab.db}"
export ANVIL_RPC_URL="${ANVIL_RPC_URL:-http://127.0.0.1:8545}"
ANVIL_RPC="$ANVIL_RPC_URL"

rpc_up() {
  curl -sf -m 2 -X POST -H 'content-type: application/json' \
    --data '{"jsonrpc":"2.0","method":"eth_chainId","params":[],"id":1}' \
    "$ANVIL_RPC" >/dev/null 2>&1
}

# PIDs of Anvil processes started with our state file (cmdline, not pgrep -f,
# so this script does not match itself).
anvil_state_pids() {
  local cmdf cmd pid
  for cmdf in /proc/[0-9]*/cmdline; do
    [[ -r "$cmdf" ]] || continue
    cmd="$(tr '\0' ' ' < "$cmdf" 2>/dev/null || true)"
    [[ "$cmd" == *anvil* && "$cmd" == *"$ANVIL_STATE"* ]] || continue
    pid="${cmdf#/proc/}"
    pid="${pid%/cmdline}"
    [[ "$pid" == "$$" ]] && continue
    echo "$pid"
  done
}

echo "==> Starting Anvil on 127.0.0.1:8545"
echo "    state file: $ANVIL_STATE (dump on SIGTERM, interval 15s)"
if rpc_up; then
  mapfile -t existing < <(anvil_state_pids)
  if [[ ${#existing[@]} -eq 0 ]]; then
    echo "error: $ANVIL_RPC is already up, but not Anvil with --state $ANVIL_STATE." >&2
    echo "Run make demo-down, then make demo-up, so chain state is saved and reloaded." >&2
    exit 1
  fi
  echo "Anvil already running (${existing[*]})"
  printf '%s\n' "${existing[0]}" >"$RUN/anvil.pid"
else
  if [[ ! -s "$ANVIL_STATE" && -f "$ROOT/backend/data/lab.db" && -f "$DEPLOY_JSON" ]]; then
    echo "warning: lab.db and deployments/local.json exist but the Anvil state file does not." >&2
    echo "warning: contracts will be redeployed; old asset/KYC rows may 500. Use make demo-reset for a clean lab." >&2
  fi
  anvil --host 127.0.0.1 --port 8545 --chain-id 31337 \
    --mnemonic "test test test test test test test test test test test junk" \
    --state "$ANVIL_STATE" \
    --state-interval 15 \
    >"$RUN/anvil.log" 2>&1 &
  echo $! >"$RUN/anvil.pid"
  ready=0
  for _ in $(seq 1 50); do
    if rpc_up; then
      ready=1
      break
    fi
    sleep 0.2
  done
  if [[ "$ready" != 1 ]]; then
    echo "error: Anvil did not become ready. See $RUN/anvil.log" >&2
    tail -n 40 "$RUN/anvil.log" >&2 || true
    exit 1
  fi
fi

# 0 = bytecode present, 1 = empty, 2 = cast failed.
contract_has_code() {
  local addr="$1" code
  if ! code="$(cast code "$addr" --rpc-url "$ANVIL_RPC" 2>/dev/null)"; then
    echo "error: cast code failed for $addr" >&2
    return 2
  fi
  code="${code//[[:space:]]/}"
  if [[ -n "$code" && "$code" != "0x" && "$code" != "0x0" ]]; then
    return 0
  fi
  return 1
}

json_addr() {
  "$PY" -c 'import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    raise SystemExit(2)
val = data.get(sys.argv[2]) or ""
if not isinstance(val, str):
    val = ""
print(val)' "$1" "$2"
}

need_deploy=1
registry=""
factory=""
if [[ -f "$DEPLOY_JSON" ]]; then
  if registry="$(json_addr "$DEPLOY_JSON" IdentityRegistry)" \
    && factory="$(json_addr "$DEPLOY_JSON" AssetFactory)"; then
    :
  else
    echo "==> deployments/local.json is not readable; deploying fresh"
    registry=""
    factory=""
  fi
  if [[ -n "$registry" && -n "$factory" ]]; then
    reg_rc=0
    fac_rc=0
    contract_has_code "$registry" || reg_rc=$?
    contract_has_code "$factory" || fac_rc=$?
    if [[ "$reg_rc" -eq 2 || "$fac_rc" -eq 2 ]]; then
      exit 1
    fi
    if [[ "$reg_rc" -eq 0 && "$fac_rc" -eq 0 ]]; then
      need_deploy=0
      echo "==> SKIP deploy: IdentityRegistry and AssetFactory already have code"
      echo "    IdentityRegistry $registry"
      echo "    AssetFactory    $factory"
    else
      echo "==> RUN deploy: local.json addresses have no code on chain"
    fi
  elif [[ -f "$DEPLOY_JSON" && -z "$registry" ]]; then
    echo "==> RUN deploy: deployments/local.json is missing contract addresses"
  fi
else
  echo "==> RUN deploy: deployments/local.json does not exist"
fi

if [[ "$need_deploy" == 1 ]]; then
  echo "==> forge build + deploy"
  cd "$ROOT/contracts"
  forge build
  forge script script/Deploy.s.sol:Deploy \
    --rpc-url "$ANVIL_RPC" \
    --broadcast \
    --non-interactive \
    -vv
  cd "$ROOT"
fi

echo "==> alembic + seed"
cd "$ROOT/backend"
mkdir -p data
export PYTHONPATH="$ROOT/backend"
"$ALEMBIC" upgrade head
"$PY" seed.py
cd "$ROOT"

echo "==> uvicorn"
if [[ -f "$RUN/api.pid" ]] && kill -0 "$(cat "$RUN/api.pid")" 2>/dev/null; then
  echo "API already running"
else
  (
    cd "$ROOT/backend"
    export PYTHONPATH="$ROOT/backend"
    exec "$UVICORN" app.main:app --host 127.0.0.1 --port 8000
  ) >"$RUN/api.log" 2>&1 &
  echo $! >"$RUN/api.pid"
fi

echo "==> next.js"
if [[ -f "$RUN/web.pid" ]] && kill -0 "$(cat "$RUN/web.pid")" 2>/dev/null; then
  echo "Frontend already running"
else
  (
    cd "$ROOT/frontend"
    export NEXT_PUBLIC_API_URL="${NEXT_PUBLIC_API_URL:-http://127.0.0.1:8000}"
    export NEXT_PUBLIC_ANVIL_RPC="${NEXT_PUBLIC_ANVIL_RPC:-http://127.0.0.1:8545}"
    exec npm run dev -- --hostname 127.0.0.1 --port 3000
  ) >"$RUN/web.log" 2>&1 &
  echo $! >"$RUN/web.pid"
fi

echo
echo "Lab is up:"
echo "  Anvil  $ANVIL_RPC"
echo "  State  $ANVIL_STATE"
echo "  API    http://127.0.0.1:8000/health"
echo "  Web    http://127.0.0.1:3000/login"
echo "  Smoke  make smoke"
echo "  Stop   make demo-down   (SIGTERM so Anvil writes state)"
echo "  Reset  make demo-reset"
