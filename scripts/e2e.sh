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
# Playwright 1.57 has no build for Ubuntu 26.04 (WSL Resolute); fall back to the 24.04 binary.
if [[ -z "${PLAYWRIGHT_HOST_PLATFORM_OVERRIDE:-}" ]] && grep -q 'VERSION_ID="26.04"' /etc/os-release 2>/dev/null; then
  export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64
fi

if [[ "${E2E_SKIP_UP:-0}" != 1 ]]; then
  # The suite relies on LAB_SHOW_OTP (OTP shown in the modal) and lab accounts; never custodial.
  LAB_MODE="${LAB_MODE:-true}" LAB_SHOW_OTP="${LAB_SHOW_OTP:-true}" LAB_CUSTODIAL_SIGNING=false make demo-up
fi
for _ in $(seq 1 60); do
  curl -fsS "$E2E_API_URL/health" >/dev/null 2>&1 && curl -fsS -o /dev/null "$E2E_WEB_URL/login" && break
  sleep 2
done
cd frontend
[[ -d node_modules/@playwright/test ]] || npm install
# Playwright's post-download unzip can hang forever on some WSL hosts after "100%",
# and `playwright install` may delete a working chromium-1200 ("Removing unused browser")
# before hanging. Only install when forced or when the binary is missing.
PW_CACHE="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
CHROME_BIN="$PW_CACHE/chromium-1200/chrome-linux64/chrome"
SHELL_BIN="$PW_CACHE/chromium_headless_shell-1200/chrome-headless-shell-linux64/chrome-headless-shell"
if [[ "${E2E_FORCE_BROWSER_INSTALL:-0}" == 1 ]]; then
  echo "==> E2E_FORCE_BROWSER_INSTALL=1 → npx playwright install chromium"
  npx playwright install chromium
elif [[ -x "$CHROME_BIN" && -x "$SHELL_BIN" ]]; then
  echo "==> Playwright Chromium already present (skip install)"
  echo "    $CHROME_BIN"
elif [[ -x "$CHROME_BIN" ]]; then
  echo "==> Chromium present but headless-shell missing; skip full install to avoid hang."
  echo "    If tests fail to launch, extract chromium_headless_shell-1200 manually."
else
  echo "ERROR: Playwright Chromium missing at $CHROME_BIN" >&2
  echo "On Ubuntu 26.04 / WSL, do NOT run bare 'npx playwright install' (unzip hangs)." >&2
  echo "Extract chromium-linux.zip into \$HOME/.cache/ms-playwright/chromium-1200 then retry." >&2
  echo "Or set E2E_FORCE_BROWSER_INSTALL=1 if install works on this host." >&2
  exit 1
fi
npx playwright test "$@"
