"""Merkle tree for dividend claims, byte-compatible with OpenZeppelin.

- Leaf = keccak256(bytes.concat(keccak256(abi.encode(address account, uint256 amount)))), exactly
  what contracts/src/DividendDistributor.sol rebuilds in claim(). Hashing twice means a leaf
  (hash of a 32-byte value) can never be confused with an internal node (hash of 64 bytes).
- Internal node = keccak256(sorted(a, b)) (commutative), which is what MerkleProof.verify expects,
  so a proof is just the list of siblings with no left/right flags.
- Layout = @openzeppelin/merkle-tree StandardMerkleTree (standard-v1, sortLeaves=true): leaves
  sorted by hash, stored at the end of a flat array, node i has children 2i+1 and 2i+2. The same
  (account, amount) list therefore gives the same root in Python, in the JS library and in Solidity.
"""

from __future__ import annotations

from dataclasses import dataclass

from eth_abi import encode
from web3 import Web3


def keccak(data: bytes) -> bytes:
    return bytes(Web3.keccak(data))


def leaf_hash(account: str, amount: int) -> bytes:
    inner = keccak(encode(["address", "uint256"], [Web3.to_checksum_address(account), int(amount)]))
    return keccak(inner)


def hash_pair(a: bytes, b: bytes) -> bytes:
    return keccak(a + b) if a <= b else keccak(b + a)


def _hex(b: bytes) -> str:
    return "0x" + b.hex()


@dataclass
class MerkleTree:
    tree: list[bytes]  # flat array, root at 0
    leaves: list[tuple[str, int]]  # (checksum account, amount) in input order
    index_of: dict[str, int]  # checksum account -> position of its leaf in `tree`

    @property
    def root(self) -> str:
        return _hex(self.tree[0])

    def proof(self, account: str) -> list[str]:
        i = self.index_of[Web3.to_checksum_address(account)]
        out: list[str] = []
        while i > 0:
            sibling = i + 1 if i % 2 == 1 else i - 1
            out.append(_hex(self.tree[sibling]))
            i = (i - 1) // 2
        return out

    def dump(self) -> dict:
        """JSON-friendly copy of the whole tree, published so anyone can recheck the root."""
        return {
            "format": "standard-v1",
            "leafEncoding": ["address", "uint256"],
            "root": self.root,
            "tree": [_hex(n) for n in self.tree],
            "values": [
                {"value": [a, str(v)], "treeIndex": self.index_of[a]} for a, v in self.leaves
            ],
        }


def build_tree(allocations: dict[str, int] | list[tuple[str, int]]) -> MerkleTree:
    items = list(allocations.items()) if isinstance(allocations, dict) else list(allocations)
    if not items:
        raise ValueError("Merkle tree needs at least one leaf")
    leaves = [(Web3.to_checksum_address(a), int(v)) for a, v in items]
    if len({a for a, _ in leaves}) != len(leaves):
        raise ValueError("duplicate account in allocations")
    hashed = sorted(((leaf_hash(a, v), a) for a, v in leaves), key=lambda x: x[0])
    n = len(hashed)
    tree: list[bytes] = [b""] * (2 * n - 1)
    index_of: dict[str, int] = {}
    for i, (h, a) in enumerate(hashed):
        pos = len(tree) - 1 - i
        tree[pos] = h
        index_of[a] = pos
    for i in range(len(tree) - 1 - n, -1, -1):
        tree[i] = hash_pair(tree[2 * i + 1], tree[2 * i + 2])
    return MerkleTree(tree=tree, leaves=leaves, index_of=index_of)


def verify(proof: list[str], root: str, account: str, amount: int) -> bool:
    """Python copy of MerkleProof.processProof (for tests and API pre-checks)."""
    node = leaf_hash(account, amount)
    for p in proof:
        node = hash_pair(node, bytes.fromhex(p.removeprefix("0x")))
    return _hex(node) == root.lower()


def allocate(total: int, balances: dict[str, int]) -> dict[str, int]:
    """Split `total` pro rata to `balances` so the amounts add up to exactly `total`.

    Largest remainder (Hamilton) method: everyone first gets floor(total * b / supply); the few
    raw units left over (at most n-1) go one each to the largest fractional remainders, ties
    broken by address so the result is deterministic. No dust is left in the contract, which is
    why DividendDistributor can fund exactly `total` and still pay every leaf.
    """
    supply = sum(balances.values())
    if total < 0:
        raise ValueError("total < 0")
    if supply <= 0:
        return {a: 0 for a in balances}
    base: dict[str, int] = {}
    rema: list[tuple[int, str]] = []
    for a, b in balances.items():
        q, r = divmod(total * b, supply)
        base[a] = q
        rema.append((r, a))
    left = total - sum(base.values())
    rema.sort(key=lambda x: (-x[0], x[1].lower()))
    for _, a in rema[:left]:
        base[a] += 1
    return base
