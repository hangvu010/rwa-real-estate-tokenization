#!/usr/bin/env bash
# UI end-to-end tests (Playwright) against the local lab: Anvil + backend + Next dev server.
# Starts the lab with `make demo-up` if it is not running (non-custodial: investors sign with the
# injected test wallet in frontend/e2e/wallet.ts), then runs frontend/e2e/*.spec.ts.
# Ports follow .env (ANVIL_PORT, API_PORT, WEB_PORT); override with E2E_WEB_URL / E2E_API_URL / E2E_RPC_URL.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
envval() { [[ -f .env ]] && sed -n "s/^$1=//p" .env | tail -1; }
ANVIL_PORT="${ANVIL_PORT:-$(envval ANVIL_PORT)}"; ANVIL_PORT="${ANVIL_PORT:-8545}"
API_PORT="${API_PORT:-$(envval API_PORT)}"; API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-$(envval WEB_PORT)}"; WEB_PORT="${WEB_PORT:-3000}"
export E2E_WEB_URL="${E2E_WEB_URL:-http://127.0.0.1:$WEB_PORT}"
export E2E_API_URL="${E2E_API_URL:-http://127.0.0.1:$API_PORT}"
export E2E_RPC_URL="${E2E_RPC_URL:-http://127.0.0.1:$ANVIL_PORT}"
# Playwright 1.57 has no official build for Ubuntu 26.04; fall back to the 24.04 binary.
if [[ -z "${PLAYWRIGHT_HOST_PLATFORM_OVERRIDE:-}" ]] && grep -q 'VERSION_ID="26.04"' /etc/os-release 2>/dev/null; then
  export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64
fi

if [[ "${E2E_SKIP_UP:-0}" != 1 ]]; then
  # The suite relies on LAB_SHOW_OTP (OTP shown in the modal) and lab accounts; never custodial.
  LAB_MODE="${LAB_MODE:-true}" LAB_SHOW_OTP="${LAB_SHOW_OTP:-true}" LAB_CUSTODIAL_SIGNING=false DEMO_WEB_PROD="${DEMO_WEB_PROD:-1}" make demo-up
fi
for _ in $(seq 1 60); do
  curl -fsS "$E2E_API_URL/health" >/dev/null 2>&1 && curl -fsS -o /dev/null "$E2E_WEB_URL/login" && break
  sleep 2
done
cd frontend
[[ -d node_modules/@playwright/test ]] || npm install
# Default: always install (CI / macOS / clean machines). Opt out with E2E_SKIP_BROWSER_INSTALL=1
# when Chromium was prepared manually (e.g. WSL unzip hang after "100%").
if [[ "${E2E_SKIP_BROWSER_INSTALL:-0}" == 1 ]]; then
  echo "==> E2E_SKIP_BROWSER_INSTALL=1 → skip npx playwright install chromium"
else
  npx playwright install chromium
fi
npx playwright test "$@"
