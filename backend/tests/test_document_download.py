"""Download route: Vietnamese filenames must survive Content-Disposition and CORS."""

from __future__ import annotations

import hashlib
import json
import os
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import unquote

from fastapi.testclient import TestClient

from app.main import app
from app.services.auth import get_current_user
from app.services.documents import content_disposition, filename_from_content_disposition

VIET_NAME = "sổ hồng căn hộ.pdf"
PAYLOAD = "Nội dung sổ hồng căn hộ\n".encode()
CID = "bafkrei0123456789012345678901234567890123456789012345"


class HeaderTests(unittest.TestCase):
    def test_vietnamese_name_is_latin1_and_roundtrips(self):
        header = content_disposition(VIET_NAME)
        header.encode("latin-1")
        self.assertIn('filename="so hong can ho.pdf"', header)
        self.assertIn("filename*=UTF-8''", header)
        self.assertEqual(filename_from_content_disposition(header), VIET_NAME)
        encoded = header.split("filename*=UTF-8''", 1)[1]
        self.assertEqual(unquote(encoded), VIET_NAME)


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.row = SimpleNamespace(id=1, token_address="0x" + "11" * 20, metadata_cid="bafkreimeta")
        self.doc = SimpleNamespace(
            filename=VIET_NAME,
            content_type="application/pdf",
            cid=CID,
            real_estate_id=1,
        )
        self.db = _DB(self.row, self.doc)
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, role_label="issuer")

        def _db():
            yield self.db

        from app.models.db import get_db

        app.dependency_overrides[get_db] = _db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_download_vietnamese_filename(self):
        with (
            patch("app.api.assets._token_for_asset", return_value=(self.row, None)),
            patch("app.api.assets.cat", return_value=PAYLOAD),
        ):
            res = self.client.get(
                f"/assets/1/documents/{CID}",
                headers={"Origin": "http://127.0.0.1:3000"},
            )
        self.assertEqual(res.status_code, 200, res.text)
        disposition = res.headers["content-disposition"]
        disposition.encode("latin-1")
        self.assertEqual(filename_from_content_disposition(disposition), VIET_NAME)
        self.assertEqual(hashlib.sha256(res.content).hexdigest(), hashlib.sha256(PAYLOAD).hexdigest())
        self.assertEqual(res.headers["access-control-allow-origin"], "http://127.0.0.1:3000")
        self.assertIn("content-disposition", res.headers["access-control-expose-headers"].lower())

    def test_unhandled_error_is_json_with_cors(self):
        with (
            patch("app.api.assets._token_for_asset", return_value=(self.row, None)),
            patch("app.api.assets.cat", side_effect=RuntimeError("disk read failed")),
        ):
            res = self.client.get(
                f"/assets/1/documents/{CID}",
                headers={"Origin": "http://127.0.0.1:3000"},
            )
        self.assertEqual(res.status_code, 500)
        self.assertIn("application/json", res.headers["content-type"])
        self.assertIn("disk read failed", res.json()["detail"])
        self.assertEqual(res.headers["access-control-allow-origin"], "http://127.0.0.1:3000")
        self.assertNotIn(b"Internal Server Error", res.content)


class LiveUploadDownloadTests(unittest.TestCase):
    """Full path through the running lab (Anvil + Kubo + API)."""

    def test_upload_and_download_vietnamese_certificate(self):
        api = os.environ.get("LAB_API_URL", "http://127.0.0.1:8000")
        try:
            health = _call(api, "GET", "/health")
        except Exception as exc:
            self.skipTest(f"lab API is not up: {exc}")
        if not health.get("ipfs"):
            self.skipTest("IPFS daemon is not up")

        token = _call(api, "POST", "/auth/login", {"username": "issuer", "password": "lab"})["access_token"]
        asset = _call(
            api,
            "POST",
            "/assets",
            {
                "title": "Can ho download VN",
                "subtype": "apartment",
                "location": "Q7",
                "description": "download test",
                "symbol": "DLVN",
                "area_m2": 72,
                "legal_status": "so hong",
            },
            token=token,
        )
        import httpx

        uploaded_res = httpx.post(
            f"{api}/assets/{asset['id']}/documents",
            headers={"authorization": f"Bearer {token}"},
            files={"files": (VIET_NAME, PAYLOAD, "application/pdf")},
            timeout=60,
        )
        self.assertEqual(uploaded_res.status_code, 200, uploaded_res.text)
        uploaded = uploaded_res.json()
        match = next(doc for doc in uploaded["documents"] if doc["filename"] == VIET_NAME)
        self.assertEqual(match["sha256"], hashlib.sha256(PAYLOAD).hexdigest())

        status, headers, data = _call_raw(
            api,
            "GET",
            f"/assets/{asset['id']}/documents/{match['cid']}",
            token=token,
            origin="http://127.0.0.1:3000",
        )
        self.assertEqual(status, 200)
        disposition = headers["content-disposition"]
        disposition.encode("latin-1")
        self.assertEqual(filename_from_content_disposition(disposition), VIET_NAME)
        self.assertEqual(hashlib.sha256(data).digest(), hashlib.sha256(PAYLOAD).digest())
        self.assertEqual(data, PAYLOAD)
        self.assertEqual(headers["access-control-allow-origin"], "http://127.0.0.1:3000")
        self.assertIn("content-disposition", headers["access-control-expose-headers"].lower())
        with open("/tmp/viet-download.json", "w") as handle:
            handle.write(json.dumps({"asset_id": asset["id"], "cid": match["cid"], "sha256": match["sha256"]}))


class _Query:
    def __init__(self, doc):
        self.doc = doc

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self.doc


class _DB:
    def __init__(self, row, doc):
        self.row = row
        self.doc = doc

    def get(self, model, ident):
        return self.row

    def query(self, model):
        return _Query(self.doc)


def _call(api, method, path, body=None, token=None, raw=None, content_type=None):
    status, headers, data = _call_raw(api, method, path, body, token, raw, content_type)
    if status >= 400:
        raise AssertionError(f"{method} {path} -> {status} {data[:300]!r}")
    ctype = headers.get("content-type", "")
    if "application/json" in ctype:
        return json.loads(data)
    return data


def _call_raw(api, method, path, body=None, token=None, raw=None, content_type=None, origin=None):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    headers = {}
    if content_type:
        headers["content-type"] = content_type
    elif body is not None:
        headers["content-type"] = "application/json"
    if token:
        headers["authorization"] = f"Bearer {token}"
    if origin:
        headers["origin"] = origin
    req = urllib.request.Request(api + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            return res.status, {k.lower(): v for k, v in res.headers.items()}, res.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


if __name__ == "__main__":
    unittest.main()
