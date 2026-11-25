#!/usr/bin/env python3
"""Minh họa từng bước chữ ký EIP-712 trên hồ sơ pháp lý (dùng cho báo cáo / bảo vệ).

Chạy:  .venv/bin/python scripts/eip712_demo.py
- Không cần chain: tự tính mọi bước (khóa -> địa chỉ, typeHash, domainSeparator, hashStruct,
  digest 0x1901, ký r/s/v, ecrecover, tệp bị sửa, chữ ký "song sinh" malleable).
- Nếu lab đang chạy (demo-up) và đã có DocumentRegistry: so digest Python với hợp đồng.
Khóa dùng ở đây là khóa lab Anvil công khai (#1 = Issuer), không bao giờ dùng cho tiền thật.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from eth_account import Account  # noqa: E402
from eth_keys import keys  # noqa: E402
from web3 import Web3  # noqa: E402

from app.services import eip712  # noqa: E402
from app.services.docx_service import generate_legal_deed_docx  # noqa: E402

ISSUER_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"  # Anvil #1
STRANGER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"  # Anvil #3
FALLBACK_REGISTRY = "0xD5ac451B0c50B9476107823Af206eD814a2e2580"
ASSET_TOKEN = "0x7F9E9764C20Ebf3E9b6CAA53895E05cB0b74eB09"


def step(n: int, title: str) -> None:
    print(f"\n\033[1m[{n}] {title}\033[0m")


def kv(key: str, value) -> None:
    print(f"    {key:<22} {value}")


def main() -> None:
    step(1, "Khóa bí mật -> khóa công khai (secp256k1) -> địa chỉ (keccak256)")
    pk = keys.PrivateKey(bytes.fromhex(ISSUER_KEY[2:]))
    pub = pk.public_key.to_bytes()  # 64 byte X‖Y (bỏ tiền tố 0x04)
    addr = "0x" + Web3.keccak(pub)[-20:].hex()
    kv("private key (d)", ISSUER_KEY[:10] + "…" + ISSUER_KEY[-6:] + "  (256 bit)")
    kv("public key Q = d·G", "0x" + pub.hex()[:32] + "…  (64 byte)")
    kv("keccak256(Q)[12:]", Web3.to_checksum_address(addr))
    kv("eth_account", Account.from_key(ISSUER_KEY).address)

    step(2, "Tệp hồ sơ pháp lý .docx -> SHA-256 (documentHash)")
    deed = generate_legal_deed_docx({"name": "Căn hộ Sunrise Q7", "symbol": "SUN", "created_at": "2026-11-26 00:00 UTC"})
    doc_hash = hashlib.sha256(deed).hexdigest()
    kv("kích thước", f"{len(deed)} byte")
    kv("sha256", "0x" + doc_hash)

    chain_registry = None
    chain_id = 31337
    try:
        from app.services.chain import expected_chain_id, get_web3, load_deployments

        if load_deployments().get("DocumentRegistry"):
            chain_registry = eip712.registry_contract()
            chain_id = expected_chain_id(get_web3())
    except Exception as exc:  # noqa: BLE001
        print(f"    (không kết nối được lab, chạy chế độ offline: {exc})")
    registry_addr = chain_registry.address if chain_registry is not None else FALLBACK_REGISTRY

    step(3, "Typed data EIP-712 (domain + DocumentAttestation)")
    domain = eip712.make_domain(chain_id, registry_addr)
    typed = eip712.attestation_typed_data(
        domain,
        asset_token=ASSET_TOKEN,
        document_hash=doc_hash,
        cid="bafkrei-demo-cid",
        doc_type="legal_deed",
        purpose=eip712.PURPOSE_ISSUER,
        nonce=0,
        deadline=int(time.time()) + 900,
    )
    print(json.dumps({"domain": typed["domain"], "message": typed["message"]}, indent=4, ensure_ascii=False))

    step(4, "typeHash, domainSeparator, hashStruct, digest = keccak256(0x19 0x01 ‖ … ‖ …)")
    parts = eip712.parts(typed)
    kv("type string", parts["type_string"])
    kv("typeHash", parts["type_hash"])
    kv("domainSeparator", parts["domain_separator"])
    kv("hashStruct(message)", parts["struct_hash"])
    kv("digest", parts["digest"])

    step(5, "Ký ECDSA trên digest -> (r, s, v)")
    sig = eip712.sign(typed, ISSUER_KEY)
    r, s, v = eip712.split_signature(sig)
    kv("signature (65 byte)", sig[:20] + "…" + sig[-8:])
    kv("r", hex(r))
    kv("s", hex(s))
    kv("v", v)
    kv("s <= n/2 ?", s <= eip712.SECP256K1_N // 2)

    step(6, "ecrecover(digest, v, r, s) -> địa chỉ người ký")
    signer = eip712.recover(typed, sig)
    kv("recovered", signer)
    kv("khớp Issuer ?", signer == Account.from_key(ISSUER_KEY).address)

    step(7, "Tệp bị sửa 1 byte -> SHA-256 khác -> chữ ký cũ khôi phục ra ví KHÁC")
    tampered = bytearray(deed)
    tampered[len(tampered) // 2] ^= 0x01
    bad_hash = hashlib.sha256(bytes(tampered)).hexdigest()
    forged = eip712.attestation_typed_data(
        domain, **{**_kw(typed), "document_hash": bad_hash}
    )
    other = eip712.recover(forged, sig)
    kv("sha256 tệp sửa", "0x" + bad_hash)
    kv("digest mới", eip712.digest_of(forged))
    kv("recovered", other)
    try:
        eip712.verify(forged, sig, Account.from_key(ISSUER_KEY).address)
    except eip712.SignatureError as exc:
        kv("verify", f"TỪ CHỐI: {exc}")

    step(8, "Malleability: (r, n - s, v') cũng hợp lệ với ecrecover thô, nhưng bị chặn")
    twin = "0x" + (r.to_bytes(32, "big") + (eip712.SECP256K1_N - s).to_bytes(32, "big") + bytes([55 - v])).hex()
    try:
        eip712.recover(typed, twin)
    except eip712.SignatureError as exc:
        kv("verify (low-s)", f"TỪ CHỐI: {exc}")

    step(9, "Người ký sai vai trò / phát lại")
    wrong = eip712.sign(typed, STRANGER_KEY)
    kv("ví lạ ký", eip712.recover(typed, wrong) + "  -> hợp đồng revert NotIssuer")
    kv("phát lại", "nonce đã dùng -> revert InvalidAccountNonce (OZ Nonces)")
    kv("hết hạn", "block.timestamp > deadline -> revert SignatureExpired")
    other_chain = eip712.attestation_typed_data(eip712.make_domain(2026, registry_addr), **_kw(typed))
    kv("đổi chainId 31337->2026", eip712.digest_of(other_chain) + "  (digest khác => chữ ký vô dụng)")

    step(10, "Đối chiếu với hợp đồng DocumentRegistry trên lab")
    if chain_registry is None:
        print("    (bỏ qua: lab chưa chạy hoặc chưa có DocumentRegistry; chạy demo-up rồi chạy lại)")
    else:
        onchain_domain = "0x" + bytes(chain_registry.functions.domainSeparator().call()).hex()
        onchain_digest = "0x" + bytes(chain_registry.functions.hashAttestation(eip712.tx_args_attestation(typed)).call()).hex()
        kv("registry", chain_registry.address)
        kv("domainSeparator chain", onchain_domain + ("  ✓" if onchain_domain == parts["domain_separator"] else "  ✗"))
        kv("digest chain", onchain_digest + ("  ✓" if onchain_digest == parts["digest"] else "  ✗"))
        kv("nonce Issuer hiện tại", chain_registry.functions.nonces(Account.from_key(ISSUER_KEY).address).call())
    print("\nXong.")


def _kw(typed: dict) -> dict:
    m = typed["message"]
    return dict(
        asset_token=m["assetToken"],
        document_hash=m["documentHash"],
        cid=m["cid"],
        doc_type="legal_deed",
        purpose=eip712.PURPOSE_ISSUER,
        nonce=m["nonce"],
        deadline=m["deadline"],
    )


if __name__ == "__main__":
    main()
