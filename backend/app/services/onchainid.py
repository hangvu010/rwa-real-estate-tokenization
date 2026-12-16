"""ONCHAINID claims for investors (ERC-734/735 next to the legacy whitelist).

On KYC approval compliance gives the wallet an Identity (IdentityFactory: wallet = management key,
compliance wallet = claim agent) and adds three claims signed by the platform ClaimIssuer:
KYC = 1, TIER (1 phổ thông / 2 chuyên nghiệp), RESIDENCY (ISO 3166 numeric, 704 = Việt Nam,
0 = foreign, country not recorded). The wallet is then registered in ClaimIdentityRegistry, which
offering assets and OfferingEscrow read. Revocation revokes the claim signatures at the issuer,
so every token that trusts that issuer stops accepting the wallet at once.

A lab deployed before ONCHAINID has no ClaimIdentityRegistry: every function is then a no-op.
"""

from __future__ import annotations

import time

from eth_abi import encode
from eth_account import Account
from eth_account.messages import encode_defunct
from web3 import Web3

from app.core.i18n import tr
from app.services.chain import ChainError, contract, get_web3, load_deployments, private_key_for_role, send_role_tx

__all__ = ["ChainError", "KYC", "TIER", "RESIDENCY", "VIETNAM", "sign_claim", "issue_claims", "revoke_claims",
           "update_residency", "identity_of", "register_linked_wallet", "unlink_wallet", "status", "available"]

KYC, TIER, RESIDENCY = 1, 2, 3
VIETNAM = 704
CLAIM_VALID_DAYS = 365
ZERO = "0x" + "00" * 20


def available() -> bool:
    deps = load_deployments()
    return bool(deps.get("ClaimIdentityRegistry") and deps.get("IdentityFactory") and deps.get("ClaimIssuer"))


def sign_claim(private_key: str, identity: str, topic: int, value: int, valid_until: int) -> tuple[bytes, bytes]:
    """(signature, data) for ClaimIssuer.isClaimValid: personal_sign(keccak(abi.encode(identity, topic, data)))
    with data = abi.encode(uint256 value, uint256 validUntil)."""
    data = encode(["uint256", "uint256"], [int(value), int(valid_until)])
    inner = Web3.keccak(encode(["address", "uint256", "bytes"], [Web3.to_checksum_address(identity), int(topic), data]))
    signed = Account.sign_message(encode_defunct(primitive=inner), private_key=private_key)
    return bytes(signed.signature), data


def _claim_id(issuer: str, topic: int) -> bytes:
    return Web3.keccak(encode(["address", "uint256"], [Web3.to_checksum_address(issuer), int(topic)]))


def _identity_of(wallet: str) -> str | None:
    addr = contract("ClaimIdentityRegistry").functions.identity(Web3.to_checksum_address(wallet)).call()
    return None if int(addr, 16) == 0 else Web3.to_checksum_address(addr)


def identity_of(wallet: str) -> str | None:
    """Return the ONCHAINID contract registered for `wallet`, or None when unregistered / unavailable."""
    if not available():
        return None
    return _identity_of(wallet)


def register_linked_wallet(db, *, wallet: str, identity: str, country: int, actor_id: int | None) -> str:
    """Bind a secondary wallet to an existing ONCHAINID on ClaimIdentityRegistry (compliance key)."""
    if not available():
        raise ChainError(
            tr(
                "Hệ thống hồ sơ định danh số hiện chưa sẵn sàng.",
                "The Digital Identity service is not available right now.",
            )
        )
    wallet_cs = Web3.to_checksum_address(wallet)
    identity_cs = Web3.to_checksum_address(identity)
    if int(wallet_cs, 16) == 0 or int(identity_cs, 16) == 0:
        raise ChainError(
            tr(
                "Địa chỉ ví hoặc hồ sơ định danh số không hợp lệ.",
                "Invalid wallet address or Digital Identity address.",
            )
        )
    existing = _identity_of(wallet_cs)
    if existing and existing.lower() != identity_cs.lower():
        raise ChainError(
            tr(
                f"Ví {wallet_cs} đã được liên kết với một hồ sơ định danh số khác.",
                f"Wallet {wallet_cs} is already linked to another Digital Identity.",
            )
        )
    reg = contract("ClaimIdentityRegistry")
    if existing and existing.lower() == identity_cs.lower():
        if int(reg.functions.investorCountry(wallet_cs).call()) != int(country):
            return send_role_tx(
                "compliance", actor_id, "updateCountry", "ClaimIdentityRegistry",
                reg.functions.updateCountry(wallet_cs, int(country)), db,
            )
        return ""
    return send_role_tx(
        "compliance", actor_id, "registerLinkedWallet", "ClaimIdentityRegistry",
        reg.functions.registerIdentity(wallet_cs, identity_cs, int(country)), db,
    )


def unlink_wallet(db, *, wallet: str, actor_id: int | None) -> str | None:
    """Remove a linked wallet from ClaimIdentityRegistry (compliance key)."""
    if not available():
        raise ChainError(
            tr(
                "Hệ thống hồ sơ định danh số hiện chưa sẵn sàng.",
                "The Digital Identity service is not available right now.",
            )
        )
    wallet_cs = Web3.to_checksum_address(wallet)
    reg = contract("ClaimIdentityRegistry")
    if not reg.functions.contains(wallet_cs).call():
        return None
    return send_role_tx(
        "compliance", actor_id, "deleteIdentity", "ClaimIdentityRegistry",
        reg.functions.deleteIdentity(wallet_cs), db,
    )


def _ensure_identity(db, wallet: str, actor_id: int | None, hashes: list[str]) -> str:
    existing = _identity_of(wallet)
    if existing:
        return existing
    factory = contract("IdentityFactory")
    agent = Account.from_key(private_key_for_role("compliance")).address
    tx = send_role_tx("compliance", actor_id, "createIdentity", "IdentityFactory",
                      factory.functions.createIdentity(Web3.to_checksum_address(wallet), agent), db)
    hashes.append(tx)
    receipt = get_web3().eth.get_transaction_receipt(tx)
    events = factory.events.IdentityCreated().process_receipt(receipt)
    if not events:
        raise ChainError(
            tr(
                "Không thể tạo hồ sơ định danh số cho ví này. Vui lòng thử lại.",
                "Could not create a Digital Identity for this wallet. Please try again.",
            )
        )
    return Web3.to_checksum_address(events[0]["args"]["identity"])


def _add_claim(db, identity: str, topic: int, value: int, until: int, actor_id: int | None) -> str:
    issuer = load_deployments()["ClaimIssuer"]
    sig, data = sign_claim(private_key_for_role("compliance"), identity, topic, value, until)
    idc = contract("Identity", identity)
    return send_role_tx("compliance", actor_id, f"addClaim:{topic}", "Identity",
                        idc.functions.addClaim(topic, 1, Web3.to_checksum_address(issuer), sig, data, ""), db)


def issue_claims(db, *, wallet: str, tier: int, country: int, actor_id: int | None,
                 valid_days: int = CLAIM_VALID_DAYS) -> dict:
    """Identity + KYC/TIER/RESIDENCY claims + registry entry. Safe to call again (claims are replaced)."""
    if not available():
        return {"identity": None, "tx_hashes": []}
    if tier not in (1, 2):
        raise ValueError("tier must be 1 or 2")
    wallet = Web3.to_checksum_address(wallet)
    hashes: list[str] = []
    identity = _ensure_identity(db, wallet, actor_id, hashes)
    until = int(time.time()) + valid_days * 86400
    for topic, value in ((KYC, 1), (TIER, tier), (RESIDENCY, country)):
        hashes.append(_add_claim(db, identity, topic, value, until, actor_id))
    reg = contract("ClaimIdentityRegistry")
    if not reg.functions.contains(wallet).call():
        hashes.append(send_role_tx("compliance", actor_id, "registerIdentity", "ClaimIdentityRegistry",
                                   reg.functions.registerIdentity(wallet, identity, int(country)), db))
    elif int(reg.functions.investorCountry(wallet).call()) != int(country):
        hashes.append(send_role_tx("compliance", actor_id, "updateCountry", "ClaimIdentityRegistry",
                                   reg.functions.updateCountry(wallet, int(country)), db))
    return {"identity": identity, "tx_hashes": hashes}


def revoke_claims(db, *, wallet: str, actor_id: int | None) -> list[str]:
    """Revoke every platform claim signature on the wallet's identity (it stays registered, unverified)."""
    if not available():
        return []
    identity = _identity_of(wallet)
    if not identity:
        return []
    issuer_addr = load_deployments()["ClaimIssuer"]
    issuer = contract("ClaimIssuer")
    idc = contract("Identity", identity)
    hashes = []
    for topic in (KYC, TIER, RESIDENCY):
        try:
            sig = idc.functions.getClaim(_claim_id(issuer_addr, topic)).call()[3]
        except Exception:  # noqa: BLE001 - ClaimNotFound
            continue
        if sig and not issuer.functions.isClaimRevoked(sig).call():
            hashes.append(send_role_tx("compliance", actor_id, f"revokeClaim:{topic}", "ClaimIssuer",
                                       issuer.functions.revokeClaimBySignature(sig), db))
    return hashes


def update_residency(db, *, wallet: str, country: int, actor_id: int | None,
                     valid_days: int = CLAIM_VALID_DAYS) -> list[str]:
    """New RESIDENCY claim (replaces the old one) and the registry country."""
    if not available():
        return []
    wallet = Web3.to_checksum_address(wallet)
    identity = _identity_of(wallet)
    if not identity:
        return []
    until = int(time.time()) + valid_days * 86400
    hashes = [_add_claim(db, identity, RESIDENCY, country, until, actor_id)]
    reg = contract("ClaimIdentityRegistry")
    if int(reg.functions.investorCountry(wallet).call()) != int(country):
        hashes.append(send_role_tx("compliance", actor_id, "updateCountry", "ClaimIdentityRegistry",
                                   reg.functions.updateCountry(wallet, int(country)), db))
    return hashes


def status(wallet: str) -> dict:
    """What OfferingEscrow will see for this wallet (best effort: never raises)."""
    out = {"identity": None, "verified": False, "tier": 0, "foreign": None, "country": None}
    if not available():
        return out
    try:
        reg = contract("ClaimIdentityRegistry")
        w = Web3.to_checksum_address(wallet)
        out["identity"] = _identity_of(w)
        out["verified"] = bool(reg.functions.isVerified(w).call())
        out["tier"] = int(reg.functions.investorTier(w).call())
        has, country = reg.functions.residency(w).call()
        out["country"] = int(country) if has else None
        out["foreign"] = bool(reg.functions.isForeign(w).call())
    except Exception:  # noqa: BLE001
        pass
    return out
