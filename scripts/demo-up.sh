#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.foundry/bin:$HOME/.local/bin:$PATH"

mkdir -p "$ROOT/backend/data" "$ROOT/scripts/.run" "$ROOT/deployments"

if [[ ! -f "$ROOT/.env" ]]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  echo "Created .env from .env.example"
fi
set -a
# shellcheck disable=SC1091
source "$ROOT/.env"
set +a

# Load keys into process env names pydantic expects (uppercase)
export DATABASE_URL="${DATABASE_URL:-sqlite:///$ROOT/backend/data/lab.db}"
export ANVIL_RPC_URL="${ANVIL_RPC_URL:-http://127.0.0.1:8545}"

echo "==> Starting Anvil on 127.0.0.1:8545"
if curl -s -X POST -H 'content-type: application/json' \
  --data '{"jsonrpc":"2.0","method":"eth_chainId","params":[],"id":1}' \
  http://127.0.0.1:8545 >/dev/null 2>&1; then
  echo "Anvil already running"
else
  anvil --host 127.0.0.1 --port 8545 --chain-id 31337 \
    --mnemonic "test test test test test test test test test test test junk" \
    >"$ROOT/scripts/.run/anvil.log" 2>&1 &
  echo $! >"$ROOT/scripts/.run/anvil.pid"
  sleep 1
fi

echo "==> forge build + deploy"
cd "$ROOT/contracts"
forge build
forge script script/Deploy.s.sol:Deploy --rpc-url http://127.0.0.1:8545 --broadcast -vv
cd "$ROOT"

echo "==> alembic + seed"
cd "$ROOT/backend"
mkdir -p data
export PYTHONPATH="$ROOT/backend"
alembic upgrade head
python3 seed.py
cd "$ROOT"

echo "==> uvicorn"
if [[ -f "$ROOT/scripts/.run/api.pid" ]] && kill -0 "$(cat "$ROOT/scripts/.run/api.pid")" 2>/dev/null; then
  echo "API already running"
else
  (
    cd "$ROOT/backend"
    export PYTHONPATH="$ROOT/backend"
    uvicorn app.main:app --host 127.0.0.1 --port 8000
  ) >"$ROOT/scripts/.run/api.log" 2>&1 &
  echo $! >"$ROOT/scripts/.run/api.pid"
fi

echo "==> next.js"
if [[ -f "$ROOT/scripts/.run/web.pid" ]] && kill -0 "$(cat "$ROOT/scripts/.run/web.pid")" 2>/dev/null; then
  echo "Frontend already running"
else
  (
    cd "$ROOT/frontend"
    export NEXT_PUBLIC_API_URL="${NEXT_PUBLIC_API_URL:-http://127.0.0.1:8000}"
    export NEXT_PUBLIC_ANVIL_RPC="${NEXT_PUBLIC_ANVIL_RPC:-http://127.0.0.1:8545}"
    npm run dev -- --hostname 127.0.0.1 --port 3000
  ) >"$ROOT/scripts/.run/web.log" 2>&1 &
  echo $! >"$ROOT/scripts/.run/web.pid"
fi

echo
echo "Lab is up:"
echo "  Anvil  http://127.0.0.1:8545"
echo "  API    http://127.0.0.1:8000/health"
echo "  Web    http://127.0.0.1:3000/login"
echo "  Smoke  make smoke"
echo "  Stop   make demo-down"
