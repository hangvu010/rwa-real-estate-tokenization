"""EIP-712 document signatures, unit part (no chain): hashing matches the spec written out by
hand, sign/recover, tamper and malleability checks, and the role gates of the new endpoints."""

from __future__ import annotations

import hashlib
import os
import tempfile
import time
import unittest

from eth_abi import encode as abi_encode
from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.main import app
from app.models.db import Base, PropertyDocument, RealEstate, User, get_db
from app.services import eip712
from app.services.auth import get_current_user
from app.services.docx_service import docx_bytes_to_html, generate_legal_deed_docx

ISSUER_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
ISSUER = Account.from_key(ISSUER_KEY).address
OTHER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
REGISTRY = "0xD5ac451B0c50B9476107823Af206eD814a2e2580"
TOKEN_ADDR = "0x" + "ab" * 20
FILE = "Hồ sơ pháp lý căn hộ".encode()


def k(data: bytes) -> bytes:
    return bytes(Web3.keccak(data))


def _typed(**over):
    args = dict(
        asset_token=TOKEN_ADDR,
        document_hash=hashlib.sha256(FILE).hexdigest(),
        cid="bafkreitest",
        doc_type="legal_deed",
        purpose=eip712.PURPOSE_ISSUER,
        nonce=0,
        deadline=int(time.time()) + 600,
    )
    args.update(over)
    return eip712.attestation_typed_data(eip712.make_domain(31337, REGISTRY), **args)


class Hashing(unittest.TestCase):
    def test_parts_match_handwritten_spec(self):
        typed = _typed()
        m = typed["message"]
        domain_type = b"EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
        domain_sep = k(
            abi_encode(
                ["bytes32", "bytes32", "bytes32", "uint256", "address"],
                [k(domain_type), k(b"TTCS-RWA-DocumentRegistry"), k(b"1"), 31337, REGISTRY],
            )
        )
        type_hash = k(
            b"DocumentAttestation(address assetToken,bytes32 documentHash,string cid,bytes32 docType,"
            b"bytes32 purpose,uint256 nonce,uint256 deadline)"
        )
        struct_hash = k(
            abi_encode(
                ["bytes32", "address", "bytes32", "bytes32", "bytes32", "bytes32", "uint256", "uint256"],
                [
                    type_hash,
                    m["assetToken"],
                    hashlib.sha256(FILE).digest(),
                    k(b"bafkreitest"),  # dynamic string -> keccak256 of its bytes
                    k(b"LEGAL_DEED"),
                    k(b"ISSUER_ATTEST"),
                    0,
                    m["deadline"],
                ],
            )
        )
        digest = k(b"\x19\x01" + domain_sep + struct_hash)
        parts = eip712.parts(typed)
        self.assertEqual(parts["type_hash"], "0x" + type_hash.hex())
        self.assertEqual(parts["domain_separator"], "0x" + domain_sep.hex())
        self.assertEqual(parts["struct_hash"], "0x" + struct_hash.hex())
        self.assertEqual(parts["digest"], "0x" + digest.hex())

    def test_domain_binds_chain_and_contract(self):
        a = eip712.digest_of(_typed())
        other_chain = eip712.attestation_typed_data(
            eip712.make_domain(2026, REGISTRY), **{**_kw(_typed())}
        )
        self.assertNotEqual(a, eip712.digest_of(other_chain))


def _kw(typed):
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


class SignRecover(unittest.TestCase):
    def test_roundtrip(self):
        typed = _typed()
        sig = eip712.sign(typed, ISSUER_KEY)
        self.assertEqual(len(bytes.fromhex(sig[2:])), 65)
        self.assertEqual(eip712.verify(typed, sig, ISSUER), ISSUER)

    def test_tampered_file_recovers_another_address(self):
        typed = _typed()
        sig = eip712.sign(typed, ISSUER_KEY)
        forged = _typed(document_hash=hashlib.sha256(FILE + b" (sua 1 byte)").hexdigest())
        self.assertNotEqual(eip712.recover(forged, sig), ISSUER)
        with self.assertRaises(eip712.SignatureError):
            eip712.verify(forged, sig, ISSUER)

    def test_wrong_signer_rejected(self):
        typed = _typed()
        with self.assertRaises(eip712.SignatureError):
            eip712.verify(typed, eip712.sign(typed, OTHER_KEY), ISSUER)

    def test_malleable_twin_rejected(self):
        typed = _typed()
        r, s, v = eip712.split_signature(eip712.sign(typed, ISSUER_KEY))
        twin = r.to_bytes(32, "big") + (eip712.SECP256K1_N - s).to_bytes(32, "big") + bytes([55 - v])
        with self.assertRaises(eip712.SignatureError):
            eip712.recover(typed, "0x" + twin.hex())

    def test_bad_length_and_v(self):
        typed = _typed()
        sig = eip712.sign(typed, ISSUER_KEY)
        with self.assertRaises(eip712.SignatureError):
            eip712.recover(typed, sig[:-2])
        with self.assertRaises(eip712.SignatureError):
            eip712.recover(typed, sig[:-2] + "05")

    def test_expired(self):
        typed = _typed(deadline=int(time.time()) - 1)
        with self.assertRaises(eip712.SignatureError):
            eip712.verify(typed, eip712.sign(typed, ISSUER_KEY), ISSUER)

    def test_unknown_purpose(self):
        with self.assertRaises(ValueError):
            _typed(purpose="whatever")

    def test_ack_typed_data(self):
        typed = eip712.ack_typed_data(
            eip712.make_domain(31337, REGISTRY),
            asset_token=TOKEN_ADDR,
            document_hash=hashlib.sha256(FILE).hexdigest(),
            cid="bafkreitest",
            amount=5 * 10**18,
            price_per_token=10**6,
            nonce=3,
            deadline=int(time.time()) + 60,
        )
        self.assertEqual(typed["primaryType"], "PurchaseAck")
        sig = eip712.sign(typed, ISSUER_KEY)
        self.assertEqual(eip712.verify(typed, sig, ISSUER), ISSUER)
        self.assertEqual(eip712.tx_args_ack(typed)[3], 5 * 10**18)


class DeedWording(unittest.TestCase):
    def test_deed_says_sha256_and_eip712(self):
        html = docx_bytes_to_html(generate_legal_deed_docx({"name": "X", "symbol": "XX"}))["plain_text"]
        self.assertNotIn("Keccak", html)
        self.assertIn("SHA-256", html)
        self.assertIn("EIP-712", html)


class RoleGates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        db = self.Session()
        self.users = {}
        for i, (name, role) in enumerate(
            [("issuer", "issuer"), ("issuer2", "issuer"), ("compliance", "compliance"), ("investorA", "investor")]
        ):
            u = User(username=name, display_name=name, role_label=role, address="0x" + f"{i + 1:040x}", password="lab")
            db.add(u)
            db.commit()
            self.users[name] = u.id
        asset = RealEstate(title="A", subtype="apartment", location="Q1", symbol="AA",
                           issuer_id=self.users["issuer"], token_address=Web3.to_checksum_address(TOKEN_ADDR))
        db.add(asset)
        db.commit()
        db.add(PropertyDocument(real_estate_id=asset.id, filename="d.docx", cid="bafy", sha256="00" * 32,
                                size_bytes=1, doc_type="legal_deed"))
        db.commit()
        self.asset_id = asset.id
        db.close()

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def as_user(self, name):
        uid = self.users[name]

        def _me():
            s = self.Session()
            try:
                return s.get(User, uid)
            finally:
                s.close()

        app.dependency_overrides[get_current_user] = _me

    def _sign(self, purpose):
        return self.client.post(f"/assets/{self.asset_id}/documents/bafy/sign", json={"purpose": purpose})

    def test_gates(self):
        self.as_user("investorA")
        self.assertEqual(self._sign("issuer_attest").status_code, 403)
        self.assertEqual(self._sign("compliance_review").status_code, 403)
        self.assertEqual(self._sign("anything").status_code, 400)
        self.as_user("issuer2")  # issuer of another asset
        self.assertEqual(self._sign("issuer_attest").status_code, 403)
        self.as_user("issuer")
        self.assertEqual(self._sign("compliance_review").status_code, 403)
        self.as_user("compliance")
        self.assertEqual(self._sign("issuer_attest").status_code, 403)
        res = self.client.post(f"/sales/{self.asset_id}/ack", json={"amount": "1"})
        self.assertEqual(res.status_code, 403)

    def test_requires_login(self):
        app.dependency_overrides.pop(get_current_user, None)
        self.assertEqual(self._sign("issuer_attest").status_code, 401)
        self.assertEqual(self.client.get(f"/sales/{self.asset_id}/ack-typed-data?amount=1").status_code, 401)


if __name__ == "__main__":
    unittest.main()
