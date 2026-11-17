.PHONY: demo-up demo-down demo-reset smoke test-contracts migrate seed besu-up besu-down besu-reset besu-logs

# CHAIN=anvil (default) | besu, e.g. make demo-up CHAIN=besu. Command-line variables
# reach the scripts' environment; demo-down detects the running chain by itself.

export PATH := $(HOME)/.foundry/bin:$(HOME)/.local/bin:$(PATH)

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
	cd backend && alembic upgrade head

seed:
	cd backend && python3 seed.py

# Private Besu QBFT network (4 validators, Docker). RPC http://127.0.0.1:8546, chainId 2026.
besu-up:
	bash scripts/besu-up.sh

besu-down:
	bash scripts/besu-down.sh

besu-reset:
	bash scripts/besu-reset.sh

besu-logs:
	docker compose -f besu/docker-compose.yml logs -f --tail 50
