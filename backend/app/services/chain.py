import json
from functools import lru_cache
from pathlib import Path

from eth_account import Account
from web3 import Web3

from app.core.config import get_settings

MAX_UINT256 = 2**256 - 1


class ChainError(Exception):
    """A call would revert or reverted. The API maps this to HTTP 400."""


def _revert_text(exc: Exception) -> str:
    message = getattr(exc, "message", None) or str(exc)
    text = str(message).replace("\n", " ").strip()
    data = getattr(exc, "data", None)
    if data is not None and str(data) not in text:
        extra = str(data)
        if len(extra) > 180:
            extra = extra[:180] + "…"
        text = f"{text} ({extra})" if text else extra
    if len(text) > 700:
        text = text[:700] + "…"
    return text or "transaction reverted"


def load_deployments() -> dict:
    path = Path(get_settings().deployments_path)
    if not path.exists():
        return {}
    return json.loads(path.read_text())


@lru_cache
def load_abi(name: str) -> list:
    path = Path(get_settings().abi_dir) / f"{name}.json"
    return json.loads(path.read_text())


def rpc_url() -> str:
    s = get_settings()
    return s.chain_rpc_url or s.anvil_rpc_url


def get_web3() -> Web3:
    url = rpc_url()
    w3 = Web3(Web3.HTTPProvider(url))
    if not w3.is_connected():
        raise RuntimeError(f"Cannot connect to chain RPC at {url}")
    return w3


def private_key_for_role(role: str) -> str:
    s = get_settings()
    mapping = {
        "admin": s.admin_private_key,
        "issuer": s.issuer_private_key,
        "compliance": s.compliance_private_key,
        "investor": s.investor_a_private_key,  # default; prefer per-user address match
    }
    if role not in mapping:
        raise ValueError(f"No signing key for role={role}")
    return mapping[role]


def key_for_address(address: str) -> str | None:
    s = get_settings()
    pairs = [
        s.admin_private_key,
        s.issuer_private_key,
        s.compliance_private_key,
        s.investor_a_private_key,
        s.investor_b_private_key,
    ]
    target = Web3.to_checksum_address(address)
    for pk in pairs:
        if Account.from_key(pk).address == target:
            return pk
    return None


def contract(name: str, address: str | None = None):
    w3 = get_web3()
    deps = load_deployments()
    addr = address or deps.get(name)
    if not addr:
        raise RuntimeError(f"Missing deployment address for {name}")
    return w3.eth.contract(address=Web3.to_checksum_address(addr), abi=load_abi(name))


def asset_token(address: str):
    w3 = get_web3()
    return w3.eth.contract(address=Web3.to_checksum_address(address), abi=load_abi("AssetToken"))


def send_signed_tx(
    *,
    private_key: str,
    role_label: str,
    user_id: int | None,
    action: str,
    contract_name: str,
    fn,
    db,
) -> str:
    """Sign & send a contract function call; append audit_signs row."""
    from app.models.db import AuditSign

    w3 = get_web3()
    acct = Account.from_key(private_key)
    base = {
        "from": acct.address,
        "nonce": w3.eth.get_transaction_count(acct.address),
        "chainId": w3.eth.chain_id,
        "maxFeePerGas": w3.to_wei(2, "gwei"),
        "maxPriorityFeePerGas": w3.to_wei(1, "gwei"),
    }
    try:
        estimated = fn.estimate_gas(base)
    except Exception as exc:
        raise ChainError(f"Transaction would revert: {_revert_text(exc)}") from exc
    gas = max(int(estimated * 1.3) + 50_000, 1_500_000)
    tx = fn.build_transaction({**base, "gas": gas})

    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    tx_hash = w3.eth.send_raw_transaction(raw)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    if receipt.status != 1:
        raise ChainError(f"Transaction reverted: {tx_hash.hex()}")

    hex_hash = tx_hash.hex() if hasattr(tx_hash, "hex") else w3.to_hex(tx_hash)
    if not hex_hash.startswith("0x"):
        hex_hash = f"0x{hex_hash}"
    db.add(
        AuditSign(
            user_id=user_id,
            role_label=role_label,
            action=action,
            contract=contract_name,
            tx_hash=hex_hash,
            payload=str(getattr(fn, "args", "")),
        )
    )
    db.commit()
    return hex_hash


def send_role_tx(role: str, user_id: int | None, action: str, contract_name: str, fn, db) -> str:
    return send_signed_tx(
        private_key=private_key_for_role(role),
        role_label=role,
        user_id=user_id,
        action=action,
        contract_name=contract_name,
        fn=fn,
        db=db,
    )


def ensure_allowance(
    *,
    token,
    owner: str,
    spender: str,
    amount: int,
    role_label: str,
    user_id: int | None,
    action: str,
    contract_name: str,
    db,
) -> str | None:
    """Approve MAX if `owner` has not already allowed `spender` to pull `amount`."""
    owner_cs = Web3.to_checksum_address(owner)
    spender_cs = Web3.to_checksum_address(spender)
    current = token.functions.allowance(owner_cs, spender_cs).call()
    if current >= amount:
        return None
    return send_address_tx(
        address=owner_cs,
        role_label=role_label,
        user_id=user_id,
        action=action,
        contract_name=contract_name,
        fn=token.functions.approve(spender_cs, MAX_UINT256),
        db=db,
    )


def send_address_tx(address: str, role_label: str, user_id: int | None, action: str, contract_name: str, fn, db) -> str:
    pk = key_for_address(address)
    if not pk:
        raise RuntimeError(f"No lab private key for {address}")
    return send_signed_tx(
        private_key=pk,
        role_label=role_label,
        user_id=user_id,
        action=action,
        contract_name=contract_name,
        fn=fn,
        db=db,
    )
