"""Test setup for legacy (pre-P0) assets: the free-mint API is gone (P0 sales v2 issues tokens only
through OfferingEscrow), so live tests that exercise legacy features (PrimarySale, rules, forced
transfer, valuation) mint their fixture supply straight on chain with the public lab issuer key."""

from __future__ import annotations

from eth_account import Account
from web3 import Web3

from app.core.config import LAB_DEFAULTS, get_settings
from app.services.chain import load_abi


def mint_legacy(token_address: str, to: str, amount: int, rpc: str | None = None) -> str:
    """AssetToken.mint(to, amount) from the lab issuer (ISSUER_ROLE on legacy AssetFactory tokens)."""
    s = get_settings()
    w3 = Web3(Web3.HTTPProvider(rpc or s.chain_rpc_url or s.anvil_rpc_url))
    acct = Account.from_key(LAB_DEFAULTS["issuer_private_key"])
    token = w3.eth.contract(address=Web3.to_checksum_address(token_address), abi=load_abi("AssetToken"))
    tx = token.functions.mint(Web3.to_checksum_address(to), int(amount)).build_transaction({
        "from": acct.address, "nonce": w3.eth.get_transaction_count(acct.address, "pending"),
        "chainId": w3.eth.chain_id, "gas": 300_000, "gasPrice": w3.eth.gas_price})
    signed = acct.sign_transaction(tx)
    h = w3.eth.send_raw_transaction(getattr(signed, "raw_transaction", None) or signed.rawTransaction)
    rc = w3.eth.wait_for_transaction_receipt(h, timeout=120)
    assert rc.status == 1, f"mint reverted {h.hex()}"
    return h.hex()
