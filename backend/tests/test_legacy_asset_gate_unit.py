"""P1-01: outside LAB_MODE, legacy create/tokenize asset APIs are admin-only;
issuers must use the dossier workflow. In LAB_MODE the old issuer-only paths still work."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.main import app
from app.models.db import Base, RealEstate, User, get_db
from app.services.auth import get_current_user

DRAFT_BODY = {
    "title": "Căn hộ gate",
    "subtype": "apartment",
    "location": "Q1, TP.HCM",
    "symbol": "GATE",
}

ROLE_DENIED = "Tài khoản của bạn không có quyền thực hiện thao tác này."

# Strong secrets so Settings accepts LAB_MODE=false (public Anvil keys are refused).
_STRONG = {
    "JWT_SECRET": "x" * 48,
    "PII_ENC_KEY": "11" * 32,
    "ADMIN_PRIVATE_KEY": "0x" + "a1" * 32,
    "ISSUER_PRIVATE_KEY": "0x" + "a2" * 32,
    "COMPLIANCE_PRIVATE_KEY": "0x" + "a3" * 32,
}
_LAB_ONLY_KEYS = (
    "INVESTOR_A_PRIVATE_KEY",
    "INVESTOR_B_PRIVATE_KEY",
    "EXTRA_LAB_KEYS",
    "BOARD_PRIVATE_KEYS",
    "APPRAISER_PRIVATE_KEYS",
)


def _factory_stub():
    """Minimal AssetFactory stand-in: assetCount grows when send_role_tx runs."""
    state = {"count": 0, "addrs": []}

    class Fns:
        def assetCount(self):
            return SimpleNamespace(call=lambda: state["count"])

        def createAssetWithHash(self, *args, **kwargs):
            return SimpleNamespace(name="createAssetWithHash")

        def allAssets(self, index):
            return SimpleNamespace(call=lambda: state["addrs"][index])

    def bump_on_send(**kwargs):
        state["count"] += 1
        addr = "0x" + f"{state['count']:040x}"
        state["addrs"].append(addr)
        return "0x" + f"{state['count']:064x}"

    return SimpleNamespace(functions=Fns()), bump_on_send, state


class LegacyAssetGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        self.addCleanup(self.engine.dispose)
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))

        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db = self.Session()
        self.addCleanup(self.db.close)

        prev_overrides = dict(app.dependency_overrides)
        self.addCleanup(lambda: app.dependency_overrides.clear() or app.dependency_overrides.update(prev_overrides))

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)
        self.users = {}
        for i, (name, role) in enumerate(
            [("admin", "admin"), ("issuer", "issuer"), ("investor", "investor")]
        ):
            u = User(username=name, display_name=name, role_label=role, address="0x" + f"{i + 1:040x}")
            self.db.add(u)
            self.db.commit()
            self.users[name] = u.id

    def as_user(self, name: str):
        uid = self.users[name]

        def _me():
            s = self.Session()
            try:
                yield s.get(User, uid)
            finally:
                s.close()

        app.dependency_overrides[get_current_user] = _me

    def _seed_draft(self, owner: str = "issuer") -> int:
        row = RealEstate(
            title="Nháp gate",
            subtype="apartment",
            location="Q1",
            symbol="NHAP",
            issuer_id=self.users[owner],
            status="draft",
        )
        self.db.add(row)
        self.db.commit()
        return row.id

    def _assert_use_dossier_flow(self, response):
        self.assertEqual(response.status_code, 403, response.text)
        detail = response.json()["detail"]
        self.assertIsInstance(detail, dict)
        self.assertEqual(detail["code"], "use_dossier_flow")
        self.assertIn("hồ sơ phát hành", detail["message"])

    def _assert_role_denied(self, response):
        self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(response.json()["detail"], ROLE_DENIED)

    def _post_all_three(self, draft_id: int):
        return (
            self.client.post("/assets", json=DRAFT_BODY),
            self.client.post("/assets/drafts", json=DRAFT_BODY),
            self.client.post(f"/assets/{draft_id}/tokenize"),
        )

    def _tokenize_patches(self):
        """Run the real `_tokenize` path; only stub IPFS + chain I/O."""
        factory, bump_on_send, state = _factory_stub()
        digest = bytes.fromhex("cd" * 32)
        return (
            patch("app.api.assets.pin_metadata", return_value=("bafy-gate", "ipfs://bafy-gate", digest)),
            patch("app.api.assets.contract", return_value=factory),
            patch("app.api.assets.send_role_tx", side_effect=bump_on_send),
            patch("app.api.assets.Web3.to_checksum_address", side_effect=lambda a: a),
            state,
        )

    def test_issuer_blocked_outside_lab_on_all_three(self):
        self.as_user("issuer")
        draft_id = self._seed_draft("issuer")
        with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=False)):
            for r in self._post_all_three(draft_id):
                self._assert_use_dossier_flow(r)

    def test_admin_tokenize_uses_issuer_signing_key(self):
        """Admin may call the HTTP API outside lab, but on-chain signing stays role=issuer
        (see `_tokenize` → `send_role_tx(role=\"issuer\", ...)`), not the admin wallet."""
        self.as_user("admin")
        draft_id = self._seed_draft("admin")
        pin, contract, send_tx, checksum, state = self._tokenize_patches()
        with (
            patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=False)),
            pin,
            contract,
            send_tx as mock_send,
            checksum,
        ):
            r_create = self.client.post("/assets", json=DRAFT_BODY)
            r_draft = self.client.post("/assets/drafts", json=DRAFT_BODY)
            r_tok = self.client.post(f"/assets/{draft_id}/tokenize")

            self.assertEqual(r_draft.status_code, 200, r_draft.text)
            self.assertEqual(r_create.status_code, 200, r_create.text)
            self.assertEqual(r_tok.status_code, 200, r_tok.text)

            self.assertEqual(r_create.json()["token_address"], "0x" + f"{1:040x}")
            self.assertEqual(r_tok.json()["token_address"], "0x" + f"{2:040x}")
            self.assertNotEqual(r_create.json()["token_address"], r_tok.json()["token_address"])

            self.assertEqual(mock_send.call_count, 2)
            for call in mock_send.call_args_list:
                self.assertEqual(call.kwargs["role"], "issuer")
                self.assertEqual(call.kwargs["user_id"], self.users["admin"])
                self.assertEqual(call.kwargs["action"], "createAsset")
                self.assertEqual(call.kwargs["contract_name"], "AssetFactory")
            self.assertEqual(state["count"], 2)

    def test_issuer_tokenize_in_lab_uses_real_tokenize_path(self):
        self.as_user("issuer")
        draft_id = self._seed_draft("issuer")
        pin, contract, send_tx, checksum, _state = self._tokenize_patches()
        with (
            patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=True)),
            pin,
            contract,
            send_tx as mock_send,
            checksum,
        ):
            r_create, r_draft, r_tok = self._post_all_three(draft_id)
            self.assertEqual(r_draft.status_code, 200, r_draft.text)
            self.assertEqual(r_create.status_code, 200, r_create.text)
            self.assertEqual(r_tok.status_code, 200, r_tok.text)
            self.assertEqual(mock_send.call_count, 2)
            for call in mock_send.call_args_list:
                self.assertEqual(call.kwargs["role"], "issuer")
                self.assertEqual(call.kwargs["user_id"], self.users["issuer"])

    def test_admin_still_refused_in_lab_mode(self):
        """Lab keeps the pre-P1 issuer-only gate so existing role-separation tests stay valid."""
        self.as_user("admin")
        draft_id = self._seed_draft("admin")
        with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=True)):
            for r in self._post_all_three(draft_id):
                self._assert_role_denied(r)

    def test_investor_refused_in_both_modes(self):
        self.as_user("investor")
        draft_id = self._seed_draft("issuer")
        for lab_mode in (False, True):
            with self.subTest(lab_mode=lab_mode):
                with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=lab_mode)):
                    for r in self._post_all_three(draft_id):
                        self._assert_role_denied(r)

    def test_admin_outside_lab_cannot_update_or_delete_draft(self):
        """P1-01 only opens the three create/tokenize routes for admin; draft edit/delete stay issuer-only."""
        self.as_user("admin")
        with patch("app.api.assets.get_settings", return_value=SimpleNamespace(lab_mode=False)):
            created = self.client.post("/assets/drafts", json=DRAFT_BODY)
            self.assertEqual(created.status_code, 200, created.text)
            draft_id = created.json()["id"]
            self._assert_role_denied(
                self.client.put(f"/assets/drafts/{draft_id}", json={**DRAFT_BODY, "title": "Sửa"})
            )
            self._assert_role_denied(self.client.delete(f"/assets/{draft_id}"))

    def test_gate_honours_real_lab_mode_env(self):
        """Drive the gate through Settings/LAB_MODE, not a SimpleNamespace stub."""
        saved = {k: os.environ.get(k) for k in ("LAB_MODE", *_STRONG, *_LAB_ONLY_KEYS)}
        self.addCleanup(lambda: self._restore_env(saved))

        for key, value in _STRONG.items():
            os.environ[key] = value
        for key in _LAB_ONLY_KEYS:
            os.environ[key] = ""

        self.as_user("issuer")

        os.environ["LAB_MODE"] = "false"
        get_settings.cache_clear()
        self.assertFalse(get_settings().lab_mode)
        self._assert_use_dossier_flow(self.client.post("/assets/drafts", json=DRAFT_BODY))

        os.environ["LAB_MODE"] = "true"
        get_settings.cache_clear()
        self.assertTrue(get_settings().lab_mode)
        ok = self.client.post("/assets/drafts", json=DRAFT_BODY)
        self.assertEqual(ok.status_code, 200, ok.text)

    @staticmethod
    def _restore_env(saved: dict[str, str | None]) -> None:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
