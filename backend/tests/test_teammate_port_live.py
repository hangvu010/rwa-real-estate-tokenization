"""Ported teammate features end to end against a running demo-up lab (skips otherwise).

draft -> tokenize -> valuation -> .docx deed preview -> dividends -> sync -> CSV ->
self-registration + KYC + OTP-protected primary buy. Each run creates its own property.
"""

from __future__ import annotations

import secrets
import unittest
from tests.live_wallet import legacy_transfer
from app.core.config import LAB_DEFAULTS
import urllib.error
import urllib.request

from doc_signing_helpers import ack, sign_deed
from tests.test_compliance_rules import API, TOKEN, USDC, _call
from tests.lab_seed import mint_legacy  # noqa: E402


def _raw(path: str, token: str) -> tuple[int, bytes]:
    req = urllib.request.Request(f"{API}{path}", headers={"authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class LiveTeammatePort(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            _, health = _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        if not health.get("ipfs"):
            raise unittest.SkipTest("IPFS is not up")
        cls.t = {}
        for name in ("admin", "compliance", "issuer", "investorA", "investorB"):
            status, body = _call("POST", "/auth/login", {"username": name, "password": "lab"})
            if status != 200:
                raise unittest.SkipTest("lab users not seeded")
            cls.t[name] = body["access_token"]
        _, accounts = _call("GET", "/auth/accounts")
        cls.acc = {a["username"]: a for a in accounts}
        comp = cls.t["compliance"]
        for name in ("issuer", "investorA", "investorB"):
            status, body = _call("POST", f"/kyc/whitelist/{cls.acc[name]['id']}?foreign=false", token=comp)
            assert status == 200, body
        cls.sym = "P" + secrets.token_hex(2).upper()
        cls.asset_id = None

    def test_1_draft_update_delete_is_offchain_and_audited(self):
        iss = self.t["issuer"]
        status, draft = _call(
            "POST",
            "/assets/drafts",
            {"title": "Draft test", "subtype": "apartment", "location": "Q1", "symbol": "D" + self.sym[1:]},
            iss,
        )
        self.assertEqual(status, 200, draft)
        self.assertEqual(draft["status"], "draft")
        self.assertFalse(draft["token_address"])
        status, upd = _call(
            "PUT", f"/assets/drafts/{draft['id']}", {"title": "Draft test 2", "subtype": "apartment", "location": "Q1", "symbol": draft["symbol"]}, iss
        )
        self.assertEqual(status, 200, upd)
        self.assertEqual(upd["title"], "Draft test 2")
        # Investors never see another issuer's drafts.
        _, listed = _call("GET", "/assets", token=self.t["investorA"])
        self.assertNotIn(draft["id"], [a["id"] for a in listed])
        status, body = _call("DELETE", f"/assets/{draft['id']}", token=self.t["investorA"])
        self.assertEqual(status, 403, body)
        status, body = _call("DELETE", f"/assets/{draft['id']}", token=iss)
        self.assertEqual(status, 200, body)
        status, _ = _call("GET", f"/assets/{draft['id']}", token=iss)
        self.assertEqual(status, 404)
        _, audit = _call("GET", "/system/audit?limit=20", token=self.t["admin"])
        row = next(r for r in audit if r["action"] == "deleteDraft")
        self.assertEqual(row["contract"], "off-chain")
        self.assertIn("Draft test 2", row["payload"])

    def test_2_tokenize_with_valuation_and_update(self):
        iss = self.t["issuer"]
        status, draft = _call(
            "POST",
            "/assets/drafts",
            {
                "title": "Port live",
                "subtype": "apartment",
                "location": "Q7",
                "symbol": self.sym,
                "legal_status": "Sổ hồng",
                "valuation": str(1_000_000 * USDC),
            },
            iss,
        )
        self.assertEqual(status, 200, draft)
        status, tok = _call("POST", f"/assets/{draft['id']}/tokenize", token=iss)
        self.assertEqual(status, 200, tok)
        self.assertTrue(tok["token_address"])
        self.assertTrue(tok["valuation_tx_hash"])
        type(self).asset_id = draft["id"]
        type(self).token_address = tok["token_address"]
        status, body = _call("DELETE", f"/assets/{draft['id']}", token=iss)
        self.assertEqual(status, 409, body)

        aid = self.asset_id
        issuer_addr = self.acc["issuer"]["address"]
        mint_legacy(tok["token_address"], issuer_addr, 1000 * TOKEN)
        status, detail = _call("GET", f"/assets/{aid}", token=iss)
        self.assertEqual(detail["chain"]["valuation"], str(1_000_000 * USDC))
        self.assertEqual(detail["chain"]["valuation_per_token"], str(1000 * USDC))

        status, body = _call("POST", f"/assets/{aid}/valuation", {"valuation": str(2_000_000 * USDC)}, self.t["investorA"])
        self.assertEqual(status, 403, body)
        status, body = _call("POST", f"/assets/{aid}/valuation", {"valuation": "0"}, iss)
        self.assertEqual(status, 400, body)
        status, body = _call("POST", f"/assets/{aid}/valuation", {"valuation": str(2_000_000 * USDC)}, iss)
        self.assertEqual(status, 200, body)
        _, hist = _call("GET", f"/assets/{aid}/valuations", token=iss)
        self.assertEqual([h["valuation"] for h in hist][:2], [str(2_000_000 * USDC), str(1_000_000 * USDC)])

    def test_3_deed_docx_is_pinned_and_previewed(self):
        self.assertIsNotNone(self.asset_id)
        status, res = _call("POST", f"/assets/{self.asset_id}/documents/deed", token=self.t["issuer"])
        self.assertEqual(status, 200, res)
        self.assertTrue(res["tx_hash"])  # tokenized: metadata re-published on-chain
        cid = res["document"]["cid"]
        status, prev = _call("GET", f"/assets/{self.asset_id}/documents/{cid}/preview", token=self.t["investorA"])
        self.assertEqual(status, 200, prev)
        self.assertEqual(prev["integrity"], "verified")
        self.assertEqual(prev["format"], "docx")
        self.assertIn("Port live", prev["html"])
        status, detail = _call("GET", f"/assets/{self.asset_id}", token=self.t["issuer"])
        self.assertEqual(detail["verification"]["status"], "verified", detail["verification"])

    def test_4_dividends_pro_rata_from_snapshot(self):
        aid, iss = self.asset_id, self.t["issuer"]
        for name, qty in (("investorA", 300), ("investorB", 100)):
            status, body = legacy_transfer(self.token_address, LAB_DEFAULTS["issuer_private_key"], self.acc[name]["address"], qty * TOKEN)
            self.assertEqual(status, 200, body)
        _call("POST", "/usdc/faucet", {"amount": str(10_000 * USDC)}, iss)
        status, plan = _call("GET", f"/dividends/preview?asset_id={aid}&total_amount={1000 * USDC}", token=iss)
        self.assertEqual(status, 200, plan)
        by = {p["address"].lower(): p for p in plan["payouts"]}
        self.assertEqual(by[self.acc["investorA"]["address"].lower()]["amount"], str(750 * USDC))
        self.assertEqual(by[self.acc["investorB"]["address"].lower()]["amount"], str(250 * USDC))
        self.assertIn(self.acc["issuer"]["address"].lower(), [x["address"].lower() for x in plan["excluded"]])

        _, before = _call("GET", "/usdc/me", token=self.t["investorA"])
        status, dist = _call(
            "POST", "/dividends/distribute", {"asset_id": aid, "total_amount": str(1000 * USDC), "period_label": "Q4 test"}, iss
        )
        self.assertEqual(status, 200, dist)
        self.assertEqual(dist["status"], "done", dist)
        self.assertEqual(dist["recipients_count"], 2)
        _, after = _call("GET", "/usdc/me", token=self.t["investorA"])
        self.assertEqual(int(after["balance"]) - int(before["balance"]), 750 * USDC)
        _, mine = _call("GET", "/dividends/mine", token=self.t["investorA"])
        self.assertIn(dist["id"], [p["distribution_id"] for p in mine["items"]])
        _, notes = _call("GET", "/notifications", token=self.t["investorA"])
        self.assertTrue(any(n["category"] == "dividend" for n in notes["items"]))
        status, body = _call("POST", "/dividends/distribute", {"asset_id": aid, "total_amount": str(USDC), "period_label": "x"}, self.t["investorA"])
        self.assertEqual(status, 403, body)

        status, csv = _raw(f"/export/dividends/{dist['id']}.csv", iss)
        self.assertEqual(status, 200)
        self.assertTrue(csv.startswith(b"\xef\xbb\xbf"))
        self.assertIn(self.acc["investorA"]["address"].encode(), csv)

    def test_5_sync_status_and_csv(self):
        _, cfg = _call("GET", "/config")
        status, rep = _call("GET", "/system/sync-status", token=self.t["admin"])
        self.assertEqual(status, 200, rep)
        self.assertTrue(rep["rpc_connected"])
        self.assertEqual(rep["chain_id"], cfg["chain_id"])
        self.assertIn(rep["status"], ("SYNCED", "DRIFT_DETECTED"))
        status, body = _call("POST", "/system/reconcile", token=self.t["investorA"])
        self.assertEqual(status, 403, body)
        status, body = _call("POST", "/system/reconcile", token=self.t["compliance"])
        self.assertEqual(status, 200, body)
        self.assertFalse([d for d in body["sync_report"]["drifts"] if d["fixable"]], body["sync_report"]["drifts"])

        status, csv = _raw(f"/export/holders/{self.asset_id}.csv", self.t["issuer"])
        self.assertEqual(status, 200)
        self.assertIn(self.acc["investorB"]["address"].encode(), csv)
        status, _ = _raw(f"/export/holders/{self.asset_id}.csv", self.t["investorA"])
        self.assertEqual(status, 403)
        status, _ = _raw("/export/audit.csv", self.t["investorA"])
        self.assertEqual(status, 403)

    def test_6_register_kyc_and_otp_buy(self):
        _, slots = _call("GET", "/auth/register/slots")
        if slots["free"] == 0:
            self.skipTest("no free lab wallet (#5..#9) left; make demo-reset to reuse them")
        suffix = secrets.token_hex(3)
        cccd = "0790" + str(secrets.randbelow(10**8)).zfill(8)
        status, reg = _call(
            "POST",
            "/auth/register",
            {
                "username": f"nd{suffix}",
                "password": "matkhau123",
                "display_name": "NĐT tự đăng ký",
                "email": f"nd{suffix}@example.com",
                "full_name": "Trần Thị B",
                "cccd": cccd,
            },
        )
        self.assertEqual(status, 200, reg)
        me_token = reg["access_token"]
        uid = reg["user"]["id"]
        status, body = _call("POST", "/auth/login", {"username": f"nd{suffix}", "password": "lab"})
        self.assertEqual(status, 401, body)

        comp = self.t["compliance"]
        _, pending = _call("GET", "/kyc/pending", token=comp)
        app = next(k for k in pending if k["user"] and k["user"]["id"] == uid)
        self.assertNotIn(cccd, app["id_number"])
        self.assertTrue(app["id_number"].endswith(cccd[-4:]))
        status, ident = _call("GET", f"/kyc/{app['id']}/identity", token=self.t["admin"])
        self.assertEqual(status, 403, ident)
        status, ident = _call("GET", f"/kyc/{app['id']}/identity", token=comp)
        self.assertEqual(status, 200, ident)
        self.assertEqual(ident["id_number"], cccd)
        status, body = _call("POST", f"/kyc/{app['id']}/approve?foreign=false", token=comp)
        self.assertEqual(status, 200, body)

        aid, iss = self.asset_id, self.t["issuer"]
        sign_deed(_call, aid, iss, comp)
        status, body = _call("POST", "/sales", {"asset_id": aid, "amount": str(100 * TOKEN), "price_per_token": str(USDC)}, iss)
        self.assertEqual(status, 200, body)
        _call("POST", "/usdc/faucet", {"amount": str(1000 * USDC)}, me_token)
        _, pc = _call("GET", "/payments/config", token=me_token)
        self.assertTrue(pc["otp_required"])

        amount = str(5 * TOKEN)
        ack(_call, aid, amount, me_token)  # EIP-712 PurchaseAck comes before OTP
        status, body = _call("POST", f"/sales/{aid}/buy", {"amount": amount}, me_token)
        self.assertEqual(status, 428, body)
        status, otp = _call("POST", "/payments/otp", {"tx_type": "PRIMARY_BUY", "target_id": aid, "amount": amount}, me_token)
        self.assertEqual(status, 200, otp)
        if "lab_code" not in otp:
            self.skipTest("SMTP configured or LAB_SHOW_OTP off: code is not returned to the API")
        wrong = "000000" if otp["lab_code"] != "000000" else "111111"
        status, body = _call("POST", f"/sales/{aid}/buy", {"amount": amount, "otp_id": otp["otp_id"], "otp_code": wrong}, me_token)
        self.assertEqual(status, 400, body)
        # A code issued for 5 tokens cannot pay for 6.
        status, body = _call(
            "POST", f"/sales/{aid}/buy", {"amount": str(6 * TOKEN), "otp_id": otp["otp_id"], "otp_code": otp["lab_code"]}, me_token
        )
        self.assertEqual(status, 400, body)
        status, body = _call(
            "POST", f"/sales/{aid}/buy", {"amount": amount, "otp_id": otp["otp_id"], "otp_code": otp["lab_code"]}, me_token
        )
        self.assertEqual(status, 200, body)
        ack(_call, aid, amount, me_token)  # fresh PurchaseAck, so the 400 below is the spent OTP
        status, body = _call(
            "POST", f"/sales/{aid}/buy", {"amount": amount, "otp_id": otp["otp_id"], "otp_code": otp["lab_code"]}, me_token
        )
        self.assertEqual(status, 400, body)  # single use
        self.assertIn("OTP", body["detail"])
        _, receipts = _call("GET", "/payments/receipts", token=me_token)
        self.assertTrue(receipts and receipts[0]["tx_hash"])


if __name__ == "__main__":
    unittest.main()
