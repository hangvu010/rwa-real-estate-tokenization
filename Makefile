.PHONY: demo-up demo-down smoke test-contracts migrate seed

export PATH := $(HOME)/.foundry/bin:$(HOME)/.local/bin:$(PATH)

demo-up:
	bash scripts/demo-up.sh

demo-down:
	bash scripts/demo-down.sh

smoke:
	bash scripts/smoke.sh

test-contracts:
	cd contracts && forge test -vv

migrate:
	cd backend && alembic upgrade head

seed:
	cd backend && python3 seed.py
