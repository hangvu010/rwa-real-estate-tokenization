"""Write contracts/test/fixtures/dividend_merkle.json from the backend Merkle code.

The Foundry test DividendDistributor.t.sol claims with these Python-made proofs, and
backend/tests/test_dividend_merkle_unit.py rebuilds the same file, so Python and Solidity
cannot drift apart without one of the two suites failing.

Run: cd backend && ../.venv/bin/python ../scripts/gen_dividend_fixture.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from web3 import Web3  # noqa: E402

from app.services.merkle import allocate, build_tree  # noqa: E402

OUT = ROOT / "contracts" / "test" / "fixtures" / "dividend_merkle.json"

# Anvil lab wallets: investorA, investorB, extra #5, extra #6 (token balances at the snapshot).
BALANCES = {
    "0x90F79bf6EB2c4f870365E785982E1f101E93b906": 10 * 10**18,
    "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65": 10 * 10**18,
    "0x9965507D1a55bcC2695C58ba16FB37d819B0A4dc": 10 * 10**18,
    "0x976EA74026E726554dB657fA54763abd0C3a0aa9": 7 * 10**18,
}
TOTAL = 1_000_000_001  # 1000.000001 mUSDC: not divisible, exercises the remainder rule


def build() -> dict:
    amounts = allocate(TOTAL, BALANCES)
    tree = build_tree(amounts)
    accounts = list(amounts)
    return {
        "total": TOTAL,
        "root": tree.root,
        "accounts": accounts,
        "balances": [str(BALANCES[a]) for a in accounts],
        "amounts": [amounts[a] for a in accounts],
        "proofs": [tree.proof(a) for a in accounts],
        "large": build_large(),
    }


def build_large(n: int = 128) -> dict:
    """128 holders (balance i+1 tokens), to measure claim gas with a 7-level proof."""
    balances = {Web3.to_checksum_address("0x" + format(0x1000 + i, "040x")): (i + 1) * 10**18 for i in range(n)}
    amounts = allocate(TOTAL, balances)
    tree = build_tree(amounts)
    first = next(iter(tree.index_of))
    return {
        "holders": n,
        "total": TOTAL,
        "root": tree.root,
        "account": first,
        "amount": amounts[first],
        "proof": tree.proof(first),
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), indent=2) + "\n")
    print("wrote", OUT.relative_to(ROOT))
