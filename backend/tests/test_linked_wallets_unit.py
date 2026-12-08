"""P1-06: Link multiple wallets to one ONCHAINID.

TDD suite covering:
1. EIP-191 ownership challenge & signature validation (including high-s malleability, wrong signer, zero/primary addr).
2. Conflict & identity-hijack checks (already bound to another ONCHAINID, another user's primary, or active link).
3. Compliance RBAC for listing/approving/rejecting/unlinking + KYC-approved & ONCHAINID requirements.
4. ONCHAINID service helpers (register_linked_wallet, unlink_wallet, identity_of).
5. Hash-chained audit log entries (entity_type='linked_wallet') & chain verification.
6. Per-identity tier limits across primary and linked wallets in offerings.
7. Alembic migration 0017 upgrade & downgrade on a scratch SQLite DB.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker
from web3 import Web3

from app.models.db import (
    AssetDossier,
    Base,
    InvestorProfile,
    Offering,
    StateTransition,
    User,
    get_db,
)
from app.services import eip712, onchainid, workflow as wf

ADMIN_PK = "0x" + "11" * 32
ISSUER_PK = "0x" + "22" * 32
COMPLIANCE_PK = "0x" + "33" * 32
INV1_PK = "0x" + "44" * 32
INV2_PK = "0x" + "55" * 32
WALLET2_PK = "0x" + "66" * 32
WALLET3_PK = "0x" + "77" * 32

ADMIN = SimpleNamespace(
    id=1, role_label="admin", address=Account.from_key(ADMIN_PK).address,
    username="admin", display_name="Admin", email=None,
)
ISSUER = SimpleNamespace(
    id=2, role_label="issuer", address=Account.from_key(ISSUER_PK).address,
    username="issuer", display_name="Issuer", email=None,
)
COMPLIANCE = SimpleNamespace(
    id=3, role_label="compliance", address=Account.from_key(COMPLIANCE_PK).address,
    username="compliance", display_name="Compliance", email=None,
)
INVESTOR = SimpleNamespace(
    id=4, role_label="investor", address=Account.from_key(INV1_PK).address,
    username="investorA", display_name="Investor A", email=None,
)
INVESTOR2 = SimpleNamespace(
    id=5, role_label="investor", address=Account.from_key(INV2_PK).address,
    username="investorB", display_name="Investor B", email=None,
)
WALLET2 = Account.from_key(WALLET2_PK).address
WALLET3 = Account.from_key(WALLET3_PK).address

IDENTITY_A = Web3.to_checksum_address("0x" + "1d" * 20)
IDENTITY_B = Web3.to_checksum_address("0x" + "2d" * 20)
ZERO_ADDR = "0x" + "00" * 20
E18 = 10**18


def _sign_personal(message: str, private_key: str) -> str:
    signed = Account.sign_message(encode_defunct(text=message), private_key=private_key)
    return "0x" + bytes(signed.signature).hex()


def _malleable_twin(sig_hex: str) -> str:
    """Flip s -> N - s and v -> 27/28 twin (valid secp256k1, rejected by OZ/low-s rules)."""
    raw = bytearray(bytes.fromhex(sig_hex.removeprefix("0x")))
    s = int.from_bytes(raw[32:64], "big")
    v = raw[64]
    twin_s = eip712.SECP256K1_N - s
    twin_v = 28 if v in (27, 0) else 27
    raw[32:64] = twin_s.to_bytes(32, "big")
    raw[64] = twin_v
    return "0x" + bytes(raw).hex()


class LinkedWalletsApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        db = self.Session()
        for u in (ADMIN, ISSUER, COMPLIANCE, INVESTOR, INVESTOR2):
            db.add(User(
                id=u.id,
                username=u.username,
                display_name=u.display_name,
                role_label=u.role_label,
                address=u.address,
            ))
        db.add(InvestorProfile(
            user_id=INVESTOR.id,
            kyc_status="approved",
            tier=1,
            residency_country=704,
            kyc_expires_at=datetime.utcnow() + timedelta(days=365),
            onchain_identity=IDENTITY_A,
        ))
        db.add(InvestorProfile(
            user_id=INVESTOR2.id,
            kyc_status="none",
            tier=0,
        ))
        db.commit()
        db.close()

        from app.main import app
        from app.services.auth import get_current_user

        self.app = app
        self.as_user = INVESTOR

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: self.as_user
        self.client = TestClient(app)

        self.chain_identities: dict[str, str] = {
            INVESTOR.address.lower(): IDENTITY_A,
        }
        self.register_mock = mock.Mock(return_value="0x" + "ab" * 32)
        self.unlink_mock = mock.Mock(return_value="0x" + "cd" * 32)
        patches = [
            mock.patch("app.api.kyc.onchainid.available", return_value=True),
            mock.patch(
                "app.api.kyc.onchainid.identity_of",
                side_effect=lambda w: self.chain_identities.get(Web3.to_checksum_address(w).lower()),
            ),
            mock.patch("app.api.kyc.onchainid.register_linked_wallet", self.register_mock),
            mock.patch("app.api.kyc.onchainid.unlink_wallet", self.unlink_mock),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def _challenge(self, addr: str) -> dict:
        r = self.client.get(f"/kyc/me/linked-wallets/challenge?address={addr}")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _request_link(self, addr: str = WALLET2, pk: str = WALLET2_PK, label: str = "Ledger") -> dict:
        ch = self._challenge(addr)
        sig = _sign_personal(ch["message"], pk)
        r = self.client.post("/kyc/me/linked-wallets", json={"address": addr, "signature": sig, "label": label})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_challenge_and_signature_validation(self):
        # Zero address or own primary address rejected
        self.assertEqual(self.client.get(f"/kyc/me/linked-wallets/challenge?address={ZERO_ADDR}").status_code, 400)
        self.assertEqual(self.client.get(f"/kyc/me/linked-wallets/challenge?address={INVESTOR.address}").status_code, 400)

        ch = self._challenge(WALLET2)
        self.assertIn(WALLET2, ch["message"])
        self.assertEqual(ch["identity"], IDENTITY_A)

        # Missing / malformed signature -> 400
        self.assertEqual(
            self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": "0x1234"}).status_code,
            400,
        )

        # Signature signed by wrong wallet (primary key instead of WALLET2_PK) -> 400
        wrong_sig = _sign_personal(ch["message"], INV1_PK)
        r_wrong = self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": wrong_sig})
        self.assertEqual(r_wrong.status_code, 400, r_wrong.text)

        # Malleable high-s twin signature -> 400
        good_sig = _sign_personal(ch["message"], WALLET2_PK)
        high_s_sig = _malleable_twin(good_sig)
        r_mal = self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": high_s_sig})
        self.assertEqual(r_mal.status_code, 400, r_mal.text)

        # Valid signature from new wallet -> 201 pending
        r_ok = self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": good_sig, "label": "Hardware"})
        self.assertEqual(r_ok.status_code, 201, r_ok.text)
        data = r_ok.json()
        self.assertEqual(data["status"], "pending")
        self.assertEqual(data["address"], WALLET2)
        self.assertEqual(data["label"], "Hardware")

    def test_rejects_wallet_bound_to_another_identity_or_user(self):
        # Already another user's primary address -> 409
        ch_other_user = self._challenge(INVESTOR2.address)
        sig_other = _sign_personal(ch_other_user["message"], INV2_PK)
        r_user = self.client.post("/kyc/me/linked-wallets", json={"address": INVESTOR2.address, "signature": sig_other})
        self.assertEqual(r_user.status_code, 409, r_user.text)

        # Already bound on-chain to another ONCHAINID -> 409
        self.chain_identities[WALLET2.lower()] = IDENTITY_B
        ch = self._challenge(WALLET2)
        sig = _sign_personal(ch["message"], WALLET2_PK)
        r_chain = self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": sig})
        self.assertEqual(r_chain.status_code, 409, r_chain.text)

        # Clear chain conflict, create pending link, duplicate request must be rejected -> 409
        self.chain_identities.pop(WALLET2.lower())
        self._request_link(WALLET2, WALLET2_PK)
        r_dup = self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": sig})
        self.assertEqual(r_dup.status_code, 409, r_dup.text)

        # If wallet gets bound on chain to another identity before approval, compliance approve rejects -> 409
        link_id = self.client.get("/kyc/me/linked-wallets").json()["wallets"][0]["id"]
        self.chain_identities[WALLET2.lower()] = IDENTITY_B
        self.as_user = COMPLIANCE
        r_app = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r_app.status_code, 409, r_app.text)
        self.register_mock.assert_not_called()

    def test_only_compliance_can_manage_queue_and_approve_requires_kyc(self):
        row = self._request_link(WALLET2, WALLET2_PK)
        link_id = row["id"]

        for actor in (INVESTOR, ISSUER, ADMIN):
            self.as_user = actor
            self.assertEqual(self.client.get("/kyc/linked-wallets").status_code, 403)
            self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/approve").status_code, 403)
            self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/reject").status_code, 403)
            self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/unlink").status_code, 403)

        # Unapproved investor (INVESTOR2 has kyc_status="none") cannot have linked wallet approved -> 409
        self.as_user = INVESTOR2
        row2 = self._request_link(WALLET3, WALLET3_PK, label="Unapproved")
        self.as_user = COMPLIANCE
        r_no_kyc = self.client.post(f"/kyc/linked-wallets/{row2['id']}/approve")
        self.assertEqual(r_no_kyc.status_code, 409, r_no_kyc.text)
        self.register_mock.assert_not_called()

        # Compliance approves INVESTOR's wallet -> calls register_linked_wallet with existing IDENTITY_A
        r_ok = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        body = r_ok.json()
        self.assertEqual(body["status"], "approved")
        self.assertEqual(body["identity"], IDENTITY_A)
        self.assertEqual(body["tx_hash"], "0x" + "ab" * 32)
        self.register_mock.assert_called_once()
        kw = self.register_mock.call_args.kwargs
        self.assertEqual(kw["wallet"], WALLET2)
        self.assertEqual(kw["identity"], IDENTITY_A)
        self.assertEqual(kw["country"], 704)
        self.assertEqual(kw["actor_id"], COMPLIANCE.id)

        # Cannot unlink a pending/rejected row; can unlink approved row
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{row2['id']}/unlink").status_code, 400)
        r_un = self.client.post(f"/kyc/linked-wallets/{link_id}/unlink", json={"reason": "Compromised key"})
        self.assertEqual(r_un.status_code, 200, r_un.text)
        self.assertEqual(r_un.json()["status"], "unlinked")
        self.assertEqual(r_un.json()["unlink_tx_hash"], "0x" + "cd" * 32)
        self.unlink_mock.assert_called_once()

        # Cannot unlink twice
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{link_id}/unlink").status_code, 400)

    def test_reject_allows_resubmit_and_audit_log_is_hash_chained(self):
        row = self._request_link(WALLET2, WALLET2_PK)
        link_id = row["id"]

        self.as_user = COMPLIANCE
        r_rej = self.client.post(
            f"/kyc/linked-wallets/{link_id}/reject",
            json={"reason": "Chữ ký không rõ mục đích", "reason_code": "BAD_WALLET"},
        )
        self.assertEqual(r_rej.status_code, 200, r_rej.text)
        self.assertEqual(r_rej.json()["status"], "rejected")

        # Investor can re-request the same wallet after rejection
        self.as_user = INVESTOR
        row2 = self._request_link(WALLET2, WALLET2_PK, label="Retry")
        self.as_user = COMPLIANCE
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{row2['id']}/approve").status_code, 200)
        self.assertEqual(self.client.post(f"/kyc/linked-wallets/{row2['id']}/unlink").status_code, 200)

        db = self.Session()
        try:
            ok, bad = wf.verify_chain(db)
            self.assertEqual((ok, bad), (True, None))
            rows = (
                db.query(StateTransition)
                .filter(StateTransition.entity_type == "linked_wallet")
                .order_by(StateTransition.id)
                .all()
            )
            self.assertEqual(
                [(r.from_state, r.to_state) for r in rows],
                [
                    ("none", "pending"),
                    ("pending", "rejected"),
                    ("none", "pending"),
                    ("pending", "approved"),
                    ("approved", "unlinked"),
                ],
            )
            self.assertEqual(rows[1].reason_code, "BAD_WALLET")
            self.assertEqual(rows[3].tx_hash, "0x" + "ab" * 32)
            self.assertEqual(rows[4].tx_hash, "0x" + "cd" * 32)
        finally:
            db.close()

    def test_onboarding_step5_marks_multi_wallet_ready(self):
        self.as_user = INVESTOR2
        r = self.client.get("/kyc/me/onboarding")
        self.assertEqual(r.status_code, 200, r.text)
        wallet_step = r.json()["steps"]["wallet"]
        self.assertFalse(wallet_step["multi_wallet_soon"])
        self.assertEqual(wallet_step["linked_count"], 0)


class OnchainidLinkedWalletServiceTest(unittest.TestCase):
    def test_register_and_unlink_linked_wallet(self):
        reg = mock.Mock()
        reg.functions.identity.return_value.call.return_value = ZERO_ADDR
        reg.functions.contains.return_value.call.return_value = True
        reg.functions.registerIdentity.return_value = "REG_FN"
        reg.functions.deleteIdentity.return_value = "DEL_FN"

        with (
            mock.patch.object(onchainid, "available", return_value=True),
            mock.patch.object(onchainid, "contract", return_value=reg),
            mock.patch.object(onchainid, "send_role_tx", side_effect=["0x" + "11" * 32, "0x" + "22" * 32]) as send,
        ):
            tx1 = onchainid.register_linked_wallet(None, wallet=WALLET2, identity=IDENTITY_A, country=704, actor_id=3)
            self.assertEqual(tx1, "0x" + "11" * 32)
            reg.functions.registerIdentity.assert_called_once_with(WALLET2, IDENTITY_A, 704)
            self.assertEqual(send.call_args_list[0].args[:4], ("compliance", 3, "registerLinkedWallet", "ClaimIdentityRegistry"))

            tx2 = onchainid.unlink_wallet(None, wallet=WALLET2, actor_id=3)
            self.assertEqual(tx2, "0x" + "22" * 32)
            reg.functions.deleteIdentity.assert_called_once_with(WALLET2)
            self.assertEqual(send.call_args_list[1].args[:4], ("compliance", 3, "deleteIdentity", "ClaimIdentityRegistry"))

    def test_register_linked_wallet_rejects_wallet_bound_to_other_identity(self):
        reg = mock.Mock()
        reg.functions.identity.return_value.call.return_value = IDENTITY_B

        with (
            mock.patch.object(onchainid, "available", return_value=True),
            mock.patch.object(onchainid, "contract", return_value=reg),
            mock.patch.object(onchainid, "send_role_tx") as send,
        ):
            with self.assertRaises(onchainid.ChainError):
                onchainid.register_linked_wallet(None, wallet=WALLET2, identity=IDENTITY_A, country=704, actor_id=3)
            send.assert_not_called()


class IdentityWideTierLimitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        db = self.Session()
        db.add(User(id=2, username="issuer", display_name="Issuer", role_label="issuer", address=ISSUER.address))
        db.add(User(id=3, username="compliance", display_name="Compliance", role_label="compliance", address=COMPLIANCE.address))
        db.add(User(id=4, username="investorA", display_name="Investor A", role_label="investor", address=INVESTOR.address))
        db.add(InvestorProfile(
            user_id=INVESTOR.id,
            kyc_status="approved",
            tier=1,
            residency_country=704,
            onchain_identity=IDENTITY_A,
        ))
        d = AssetDossier(id=1, issuer_id=ISSUER.id, title="Căn hộ Lam Sơn", state="offering", max_supply_tokens=1000)
        db.add(d)
        db.add(Offering(
            id=10,
            dossier_id=1,
            state="open",
            chain_offering_id=7,
            price_raw="50000000",
            soft_cap_tokens=100,
            hard_cap_tokens=1000,
            min_purchase_tokens=1,
            tier1_max_tokens=200,
            tier2_max_tokens=500,
            opens_at=datetime.utcnow() - timedelta(days=1),
            closes_at=datetime.utcnow() + timedelta(days=10),
        ))
        db.commit()
        db.close()

        from app.main import app
        from app.services.auth import get_current_user

        self.app = app
        self.as_user = INVESTOR

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: self.as_user
        self.client = TestClient(app)

        # Simulate W1 having already subscribed 150 tokens on-chain under IDENTITY_A;
        # W2 is a freshly linked wallet with 0 position of its own.
        self.identity_subscribed = 150 * E18
        self.positions: dict[str, tuple[int, int, int]] = {
            INVESTOR.address.lower(): (150 * E18, 150 * 50_000_000, 1),  # Escrowed
        }

        escrow = mock.Mock()
        escrow.address = "0x" + "ec" * 20
        escrow.functions.status.return_value.call.return_value = 1  # Active
        escrow.functions.sold.return_value.call.return_value = 150 * E18
        escrow.functions.investorCount.return_value.call.return_value = 1
        escrow.functions.isSettled.return_value.call.return_value = False
        escrow.functions.identitySubscribed.side_effect = lambda _cid, _ident: SimpleNamespace(
            call=lambda: self.identity_subscribed
        )
        escrow.functions.positionOf.side_effect = lambda _cid, w: SimpleNamespace(
            call=lambda: self.positions.get(Web3.to_checksum_address(w).lower(), (0, 0, 0))
        )
        escrow.functions.subscribe.return_value = "SUB_FN"

        usdc = mock.Mock()
        usdc.functions.balanceOf.return_value.call.return_value = 1_000_000 * 10**6

        self.send_addr_tx = mock.Mock(return_value="0x" + "99" * 32)
        patches = [
            mock.patch("app.services.offerings.available", return_value=True),
            mock.patch("app.services.offerings.escrow", return_value=escrow),
            mock.patch("app.services.offerings.sync", return_value=[]),
            mock.patch(
                "app.services.offerings.onchainid.status",
                return_value={"identity": IDENTITY_A, "verified": True, "tier": 1, "foreign": False, "country": 704},
            ),
            mock.patch("app.api.offerings.contract", return_value=usdc),
            mock.patch("app.api.offerings.ensure_allowance"),
            mock.patch("app.api.offerings.check_otp"),
            mock.patch("app.api.offerings.send_address_tx", self.send_addr_tx),
            mock.patch("app.api.kyc.onchainid.available", return_value=True),
            mock.patch("app.api.kyc.onchainid.identity_of", return_value=None),
            mock.patch("app.api.kyc.onchainid.register_linked_wallet", return_value="0x" + "ab" * 32),
            mock.patch("app.api.kyc.onchainid.unlink_wallet", return_value="0x" + "cd" * 32),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def _link_and_approve_wallet2(self) -> int:
        self.as_user = INVESTOR
        ch = self.client.get(f"/kyc/me/linked-wallets/challenge?address={WALLET2}").json()
        sig = _sign_personal(ch["message"], WALLET2_PK)
        link_id = self.client.post("/kyc/me/linked-wallets", json={"address": WALLET2, "signature": sig}).json()["id"]
        self.as_user = COMPLIANCE
        r = self.client.post(f"/kyc/linked-wallets/{link_id}/approve")
        self.assertEqual(r.status_code, 200, r.text)
        self.as_user = INVESTOR
        return link_id

    def test_tier_limit_aggregates_across_linked_wallets(self):
        link_id = self._link_and_approve_wallet2()

        # Eligibility reflects 150 already subscribed across identity (50 remaining out of 200)
        view = self.client.get("/offerings/10")
        self.assertEqual(view.status_code, 200, view.text)
        elig = view.json()["eligibility"]
        self.assertEqual(elig["identity_subscribed_tokens"], 150)
        self.assertEqual(elig["remaining_tokens"], 50)

        # Unlinked wallet W3 is rejected (403)
        r_unlinked = self.client.post("/offerings/10/subscribe", json={"amount": "10", "wallet": WALLET3})
        self.assertEqual(r_unlinked.status_code, 403, r_unlinked.text)

        # Secondary wallet W2 cannot subscribe 60 tokens (150 + 60 > 200 tier1 limit) -> 400
        r_over = self.client.post("/offerings/10/subscribe", json={"amount": "60", "wallet": WALLET2})
        self.assertEqual(r_over.status_code, 400, r_over.text)
        self.send_addr_tx.assert_not_called()

        # Secondary wallet W2 can subscribe the remaining 50 tokens -> 200, tx sent from W2
        r_ok = self.client.post("/offerings/10/subscribe", json={"amount": "50", "wallet": WALLET2})
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        self.assertEqual(self.send_addr_tx.call_args.kwargs["address"], WALLET2)

        # After W2 is unlinked, identitySubscribed (150) still caps W1 at 50 remaining tokens
        self.as_user = COMPLIANCE
        self.client.post(f"/kyc/linked-wallets/{link_id}/unlink")
        self.as_user = INVESTOR
        r_over_w1 = self.client.post("/offerings/10/subscribe", json={"amount": "60"})
        self.assertEqual(r_over_w1.status_code, 400, r_over_w1.text)


class Migration0017(unittest.TestCase):
    def test_upgrade_and_downgrade_on_a_scratch_db(self):
        import sqlalchemy as sa

        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            url = f"sqlite:///{d}/m.db"
            env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(backend)}
            run = lambda *a: subprocess.run(  # noqa: E731
                [sys.executable, "-m", "alembic", *a],
                cwd=backend, env=env, check=True, capture_output=True,
            )
            run("upgrade", "head")
            tables_up = set(sa_inspect(sa.create_engine(url)).get_table_names())
            self.assertIn("linked_wallets", tables_up)
            run("downgrade", "0016")
            tables_down = set(sa_inspect(sa.create_engine(url)).get_table_names())
            self.assertNotIn("linked_wallets", tables_down)


if __name__ == "__main__":
    unittest.main()
