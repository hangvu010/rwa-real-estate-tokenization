"""Week-1: mock metadata URI only. Pinata/IPFS production deferred."""

import hashlib
import json


def pin_json(metadata: dict) -> str:
    digest = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()[:32]
    return f"ipfs://mock-{digest}"
