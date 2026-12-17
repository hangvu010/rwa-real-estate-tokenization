"""EIP-712 typed data for legal documents: build, sign with a lab key, recover, verify.

The same structs as contracts/src/DocumentRegistry.sol. Pure functions take the domain
explicitly (unit tests, scripts/eip712_demo.py); `domain()` reads it from the running chain.

digest = keccak256(0x19 ‖ 0x01 ‖ domainSeparator ‖ hashStruct(message))
"""

from __future__ import annotations

import time

from eth_account import Account
from eth_account.messages import encode_typed_data
from web3 import Web3

from app.core.i18n import tr

DOMAIN_NAME = "TTCS-RWA-DocumentRegistry"
DOMAIN_VERSION = "1"

# secp256k1 group order; a signature with s > n/2 is the "malleable twin" of a valid one.
SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141

PURPOSE_ISSUER = "issuer_attest"
PURPOSE_COMPLIANCE = "compliance_review"
PURPOSE_ACK = "purchase_ack"
# API purpose -> bytes32 tag in the struct (keccak256 of the upper-case name, as in Solidity).
PURPOSE_TAGS = {
    PURPOSE_ISSUER: "ISSUER_ATTEST",
    PURPOSE_COMPLIANCE: "COMPLIANCE_REVIEW",
}
DOC_TYPE_TAGS = {
    "legal_deed": "LEGAL_DEED",
    "supporting": "SUPPORTING",
    "period_report": "PERIOD_REPORT",  # P2-06 period P&L report (DocumentRegistry attest)
    # P3-03 disclosures: purpose stays ISSUER_ATTEST; classify via docType (no contract change).
    "disclosure_periodic": "DISCLOSURE_PERIODIC",
    "disclosure_extraordinary": "DISCLOSURE_EXTRAORDINARY",
}

DEFAULT_TTL_SECONDS = 15 * 60

EIP712_DOMAIN_TYPE = [
    {"name": "name", "type": "string"},
    {"name": "version", "type": "string"},
    {"name": "chainId", "type": "uint256"},
    {"name": "verifyingContract", "type": "address"},
]
DOCUMENT_ATTESTATION_TYPE = [
    {"name": "assetToken", "type": "address"},
    {"name": "documentHash", "type": "bytes32"},
    {"name": "cid", "type": "string"},
    {"name": "docType", "type": "bytes32"},
    {"name": "purpose", "type": "bytes32"},
    {"name": "nonce", "type": "uint256"},
    {"name": "deadline", "type": "uint256"},
]

# Off-chain attestation of confirmed OCR / KYC fields. Same EIP-712 domain as
# DocumentRegistry, but a *new* struct — DocumentAttestation is unchanged so
# existing DOC_SIGNING_GATE tests and on-chain attest() keep working.
KYC_FIELDS_TAG = "KYC_FIELDS"
KYC_FIELDS_ATTESTATION_TYPE = [
    {"name": "account", "type": "address"},
    {"name": "fieldsHash", "type": "bytes32"},
    {"name": "purpose", "type": "bytes32"},
    {"name": "nonce", "type": "uint256"},
    {"name": "deadline", "type": "uint256"},
]


PURCHASE_ACK_TYPE = [
    {"name": "assetToken", "type": "address"},
    {"name": "documentHash", "type": "bytes32"},
    {"name": "cid", "type": "string"},
    {"name": "amount", "type": "uint256"},
    {"name": "pricePerToken", "type": "uint256"},
    {"name": "nonce", "type": "uint256"},
    {"name": "deadline", "type": "uint256"},
]

ORDER_DOMAIN_NAME = "TTCS-RWA-OrderSettlement"
ORDER_DOMAIN_VERSION = "1"
ORDER_TYPE = [
    {"name": "maker", "type": "address"},
    {"name": "assetToken", "type": "address"},
    {"name": "side", "type": "uint8"},
    {"name": "amount", "type": "uint256"},
    {"name": "pricePerToken", "type": "uint256"},
    {"name": "expiry", "type": "uint64"},
    {"name": "nonce", "type": "uint256"},
    {"name": "salt", "type": "uint256"},
]
CANCEL_ORDER_TYPE = [
    {"name": "orderHash", "type": "bytes32"},
]


class SignatureError(ValueError):
    """Signature that does not verify (wrong signer, tampered message, malleable s...)."""


def tag(text: str) -> str:
    """bytes32 tag = keccak256(text), hex. Same as `keccak256("ISSUER_ATTEST")` in Solidity."""
    return "0x" + Web3.keccak(text=text).hex().removeprefix("0x")


def hex32(value: str | bytes) -> str:
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    else:
        text = str(value).lower().removeprefix("0x")
        raw = bytes.fromhex(text)
    if len(raw) != 32:
        raise ValueError("bytes32 cần đúng 32 byte")
    return "0x" + raw.hex()


def type_string(primary: str, fields: list[dict]) -> str:
    return f"{primary}(" + ",".join(f"{f['type']} {f['name']}" for f in fields) + ")"


def type_hash(primary: str, fields: list[dict]) -> str:
    return "0x" + Web3.keccak(text=type_string(primary, fields)).hex().removeprefix("0x")


def make_domain(chain_id: int, verifying_contract: str) -> dict:
    return {
        "name": DOMAIN_NAME,
        "version": DOMAIN_VERSION,
        "chainId": int(chain_id),
        "verifyingContract": Web3.to_checksum_address(verifying_contract),
    }


def attestation_typed_data(
    domain: dict,
    *,
    asset_token: str,
    document_hash: str,
    cid: str,
    doc_type: str,
    purpose: str,
    nonce: int,
    deadline: int,
) -> dict:
    if purpose not in PURPOSE_TAGS:
        raise ValueError(f"purpose không hợp lệ: {purpose}")
    return {
        "types": {"EIP712Domain": EIP712_DOMAIN_TYPE, "DocumentAttestation": DOCUMENT_ATTESTATION_TYPE},
        "primaryType": "DocumentAttestation",
        "domain": domain,
        "message": {
            "assetToken": Web3.to_checksum_address(asset_token),
            "documentHash": hex32(document_hash),
            "cid": cid,
            "docType": tag(DOC_TYPE_TAGS.get(doc_type, "SUPPORTING")),
            "purpose": tag(PURPOSE_TAGS[purpose]),
            "nonce": int(nonce),
            "deadline": int(deadline),
        },
    }


def ack_typed_data(
    domain: dict,
    *,
    asset_token: str,
    document_hash: str,
    cid: str,
    amount: int,
    price_per_token: int,
    nonce: int,
    deadline: int,
) -> dict:
    return {
        "types": {"EIP712Domain": EIP712_DOMAIN_TYPE, "PurchaseAck": PURCHASE_ACK_TYPE},
        "primaryType": "PurchaseAck",
        "domain": domain,
        "message": {
            "assetToken": Web3.to_checksum_address(asset_token),
            "documentHash": hex32(document_hash),
            "cid": cid,
            "amount": int(amount),
            "pricePerToken": int(price_per_token),
            "nonce": int(nonce),
            "deadline": int(deadline),
        },
    }


def parts(typed: dict) -> dict:
    """domainSeparator, hashStruct and the final digest, as hex (for the UI, docs and demo)."""
    signable = encode_typed_data(full_message=typed)
    domain_separator = bytes(signable.header)
    struct_hash = bytes(signable.body)
    digest = Web3.keccak(b"\x19\x01" + domain_separator + struct_hash)
    return {
        "type_string": type_string(typed["primaryType"], typed["types"][typed["primaryType"]]),
        "type_hash": type_hash(typed["primaryType"], typed["types"][typed["primaryType"]]),
        "domain_separator": "0x" + domain_separator.hex(),
        "struct_hash": "0x" + struct_hash.hex(),
        "digest": "0x" + bytes(digest).hex(),
    }


def digest_of(typed: dict) -> str:
    return parts(typed)["digest"]


def sign(typed: dict, private_key: str) -> str:
    signed = Account.sign_typed_data(private_key, full_message=typed)
    return "0x" + bytes(signed.signature).hex()


def split_signature(signature: str) -> tuple[int, int, int]:
    raw = bytes.fromhex(signature.lower().removeprefix("0x"))
    if len(raw) != 65:
        raise SignatureError(
            tr("Chữ ký xác nhận số không đúng định dạng.", "The digital signature format is invalid.")
        )
    r = int.from_bytes(raw[:32], "big")
    s = int.from_bytes(raw[32:64], "big")
    v = raw[64]
    return r, s, v


def recover(typed: dict, signature: str) -> str:
    """Signer address, with the same rules as OpenZeppelin ECDSA (low s, v ∈ {27, 28})."""
    _r, s, v = split_signature(signature)
    if s > SECP256K1_N // 2:
        raise SignatureError(
            tr("Chữ ký xác nhận số không hợp lệ. Vui lòng ký lại.", "The digital signature is invalid. Please sign again.")
        )
    if v not in (27, 28):
        raise SignatureError(
            tr("Chữ ký xác nhận số không hợp lệ. Vui lòng ký lại.", "The digital signature is invalid. Please sign again.")
        )
    return Account.recover_message(encode_typed_data(full_message=typed), signature=signature)


def verify(typed: dict, signature: str, expected_address: str) -> str:
    signer = recover(typed, signature)
    if Web3.to_checksum_address(signer) != Web3.to_checksum_address(expected_address):
        raise SignatureError(
            tr(
                f"Chữ ký thuộc ví {signer}, không khớp với ví {Web3.to_checksum_address(expected_address)}.",
                f"Signature belongs to wallet {signer}, expected {Web3.to_checksum_address(expected_address)}.",
            )
        )
    if int(typed["message"]["deadline"]) < int(time.time()):
        raise SignatureError(
            tr("Chữ ký xác nhận số đã hết hạn. Vui lòng ký lại.", "The digital signature has expired. Please sign again.")
        )
    return signer


def default_deadline(ttl: int = DEFAULT_TTL_SECONDS) -> int:
    """now + ttl, where now is the later of the wall clock and the latest block: the contract
    compares with block.timestamp, and a lab chain can run ahead (anvil evm_increaseTime)."""
    now = int(time.time())
    try:
        from app.services.chain import get_web3

        now = max(now, int(get_web3().eth.get_block("latest")["timestamp"]))
    except Exception:  # noqa: BLE001 — offline (unit tests, demo script)
        pass
    return now + ttl


# ------------------------------------------------------------------ chain helpers


def registry_contract():
    from app.services.chain import ChainError, contract, load_deployments

    if not load_deployments().get("DocumentRegistry"):
        raise ChainError(
            tr(
                "Chức năng ký xác nhận số hồ sơ hiện chưa sẵn sàng trên hệ thống.",
                "Document digital signing is not available on this environment yet.",
            )
        )
    return contract("DocumentRegistry")


def domain() -> dict:
    from app.services.chain import expected_chain_id, get_web3

    reg = registry_contract()
    return make_domain(expected_chain_id(get_web3()), reg.address)


def tx_args_attestation(typed: dict) -> tuple:
    m = typed["message"]
    return (
        m["assetToken"],
        bytes.fromhex(m["documentHash"][2:]),
        m["cid"],
        bytes.fromhex(m["docType"][2:]),
        bytes.fromhex(m["purpose"][2:]),
        m["nonce"],
        m["deadline"],
    )


def tx_args_ack(typed: dict) -> tuple:
    m = typed["message"]
    return (
        m["assetToken"],
        bytes.fromhex(m["documentHash"][2:]),
        m["cid"],
        m["amount"],
        m["pricePerToken"],
        m["nonce"],
        m["deadline"],
    )


def kyc_fields_typed_data(
    domain: dict,
    *,
    account: str,
    fields_hash: str,
    nonce: int,
    deadline: int,
) -> dict:
    return {
        "types": {"EIP712Domain": EIP712_DOMAIN_TYPE, "KycFieldsAttestation": KYC_FIELDS_ATTESTATION_TYPE},
        "primaryType": "KycFieldsAttestation",
        "domain": domain,
        "message": {
            "account": Web3.to_checksum_address(account),
            "fieldsHash": hex32(fields_hash),
            "purpose": tag(KYC_FIELDS_TAG),
            "nonce": int(nonce),
            "deadline": int(deadline),
        },
    }


def make_order_settlement_domain(chain_id: int, verifying_contract: str) -> dict:
    return {
        "name": ORDER_DOMAIN_NAME,
        "version": ORDER_DOMAIN_VERSION,
        "chainId": int(chain_id),
        "verifyingContract": Web3.to_checksum_address(verifying_contract),
    }


def order_typed_data(
    domain: dict,
    *,
    maker: str,
    asset_token: str,
    side: int,
    amount: int,
    price_per_token: int,
    expiry: int,
    nonce: int,
    salt: int,
) -> dict:
    return {
        "types": {"EIP712Domain": EIP712_DOMAIN_TYPE, "Order": ORDER_TYPE},
        "primaryType": "Order",
        "domain": domain,
        "message": {
            "maker": Web3.to_checksum_address(maker),
            "assetToken": Web3.to_checksum_address(asset_token),
            "side": int(side),
            "amount": int(amount),
            "pricePerToken": int(price_per_token),
            "expiry": int(expiry),
            "nonce": int(nonce),
            "salt": int(salt),
        },
    }


def cancel_order_typed_data(domain: dict, *, order_hash: str) -> dict:
    return {
        "types": {"EIP712Domain": EIP712_DOMAIN_TYPE, "CancelOrder": CANCEL_ORDER_TYPE},
        "primaryType": "CancelOrder",
        "domain": domain,
        "message": {
            "orderHash": hex32(order_hash),
        },
    }
