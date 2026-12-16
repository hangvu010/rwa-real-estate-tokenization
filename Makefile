.PHONY: e2e check check-contracts check-backend check-frontend slither demo-up demo-down demo-reset smoke test-contracts migrate seed besu-up besu-down besu-reset besu-logs \
	besu-status besu-fault-demo besu-validator-vote blockscout-up blockscout-down blockscout-verify

# CHAIN=anvil (default) | besu, e.g. make demo-up CHAIN=besu. Command-line variables
# reach the scripts' environment; demo-down detects the running chain by itself.

export PATH := $(HOME)/.foundry/bin:$(HOME)/.local/bin:$(PATH)

# Everything CI runs (.github/workflows/check.yml): contracts, backend unit tests (live tests are
# skipped by pointing LAB_API_URL at a closed port), frontend type check and lint. No chain needed.
PYTHON ?= $(shell [ -x .venv/bin/python ] && echo $(CURDIR)/.venv/bin/python || echo python3)

check: check-contracts check-backend check-frontend

check-contracts:
	cd contracts && forge test

check-backend:
	cd backend && LAB_MODE=true LAB_API_URL=http://127.0.0.1:1 $(PYTHON) -m pytest -q -k "not Live and not live"

# Playwright UI tests (login+KYC, primary buy, secondary trade, dividend claim) on the local lab.
# Starts the lab if needed; E2E_SKIP_UP=1 to reuse a running one. Args: make e2e ARGS="--headed".
e2e:
	bash scripts/e2e.sh $(ARGS)

check-frontend:
	cd frontend && npx tsc --noEmit && npx eslint . && npm run check:i18n

# Static analysis (pip install slither-analyzer). Triaged findings: docs/slither.md.
slither:
	cd contracts && slither . --config-file slither.config.json

demo-up:
	bash scripts/demo-up.sh

demo-down:
	bash scripts/demo-down.sh

demo-reset:
	bash scripts/demo-reset.sh

smoke:
	bash scripts/smoke.sh

test-contracts:
	cd contracts && forge test -vv

migrate:
	cd backend && LAB_MODE=$${LAB_MODE:-true} alembic upgrade head

seed:
	cd backend && LAB_MODE=$${LAB_MODE:-true} python3 seed.py

# Private Besu QBFT network (4 validators, Docker). RPC http://127.0.0.1:8546, chainId 2026.
besu-up:
	bash scripts/besu-up.sh

besu-down:
	bash scripts/besu-down.sh

besu-reset:
	bash scripts/besu-reset.sh

besu-logs:
	docker compose -f besu/docker-compose.yml logs -f --tail 50

# Network demos (docs/mang-besu-qbft-demo.md). The 4-validator network must be running.
besu-status:
	bash scripts/besu-status.sh

besu-fault-demo:
	bash scripts/besu-fault-demo.sh

besu-validator-vote:
	bash scripts/besu-validator-vote.sh

# Blockscout explorer for the Docker Besu network: http://localhost:4000
blockscout-up:
	bash scripts/blockscout.sh up

blockscout-down:
	bash scripts/blockscout.sh down

blockscout-verify:
	bash scripts/blockscout-verify.sh
