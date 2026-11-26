#!/usr/bin/env python3
"""Minh họa AML: in bảng metric (không cần chain); --live cấy anomaly trên lab và chấm điểm.

  .venv/bin/python scripts/aml_demo.py
  .venv/bin/python scripts/aml_demo.py --live
  .venv/bin/python scripts/aml_demo.py --train   # huấn luyện lại artifact
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

API = "http://127.0.0.1:8000"
TOKEN = 10**18
USDC = 10**6
PRICE = 50 * USDC  # 50 mUSDC / token, khớp valuationPerToken
OFF = 150 * USDC  # 3× định giá


def _train() -> None:
    from scripts_train import main as train_main  # type: ignore

    raise SystemExit("Dùng scripts/train_aml.py để huấn luyện lại.")


def _print_offline() -> None:
    from app.services.aml.constants import META_PATH, MODEL_PATH
    from app.services.aml.eval import format_markdown
    from app.services.aml.report import compute_report_hash

    metrics = ROOT / "docs" / "aml-metrics.json"
    if not metrics.exists() or not MODEL_PATH.exists():
        print("Chưa có artifact. Đang huấn luyện (vài phút)…")
        sys.path.insert(0, str(ROOT / "scripts"))
        import train_aml

        train_aml.main()
    report = json.loads(metrics.read_text())
    meta = json.loads(META_PATH.read_text())
    print("=== Phát hiện giao dịch bất thường (AML) — TTCS-RWA ===")
    print(f"Mô hình: {meta['model_version']}  train n={meta['n_train']}  ngưỡng IF={meta['threshold']:.4g}")
    print(f"Artifact: {MODEL_PATH}")
    print()
    print(format_markdown(report))
    print()
    sample = compute_report_hash(
        tx_hash="0x" + "ab" * 32,
        log_index=3,
        risk_score=81.2,
        rule_codes=["wash", "velocity"],
        features={"price_deviation": 0.1, "cycle2": 1.0},
        model_version="iforest-v1",
        created_at_ts=1_700_000_000,
    )
    print("Ví dụ reportHash (keccak256 của điểm + rule + đặc trưng):")
    print(" ", sample)
    print()
    print("AI chỉ gợi ý, Compliance quyết định. Đóng băng = AssetToken.setFrozen, neo = RiskAnchor.anchor.")
    print("Lab đang chạy: thêm --live để cấy rửa tiền / lệch giá / dồn lệnh rồi quét cảnh báo.")


def _call(method: str, path: str, body=None, token: str | None = None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=180) as res:
            raw = res.read()
            return res.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"detail": raw.decode()[:400]}
        return exc.code, payload


def _must(status, body, expect=200, what=""):
    if status != expect:
        raise SystemExit(f"{what} -> HTTP {status}: {body}")
    return body


def _live() -> None:

    # doc_signing_helpers lives under backend/tests
    sys.path.insert(0, str(ROOT / "backend" / "tests"))
    from doc_signing_helpers import ack_and_buy, sign_deed  # noqa: WPS433

    def call(method, path, body=None, token=None):
        return _call(method, path, body, token)

    status, health = _call("GET", "/health")
    if status != 200 or not health.get("ok"):
        raise SystemExit("Lab API không chạy. Hãy `make demo-up` rồi thử lại.")
    tokens = {}
    for name in ("issuer", "compliance", "investorA", "investorB"):
        status, body = _call("POST", "/auth/login", {"username": name, "password": "lab"})
        _must(status, body, what=f"login {name}")
        tokens[name] = body["access_token"]
    status, accounts = _call("GET", "/auth/accounts")
    acc = {a["username"]: a for a in accounts}
    # KYC just in case
    for name in ("issuer", "investorA", "investorB"):
        _call("POST", f"/kyc/whitelist/{acc[name]['id']}?foreign=false", token=tokens["compliance"])
    for name in ("investorA", "investorB", "issuer"):
        _call("POST", "/usdc/faucet", {"amount": str(200_000 * USDC)}, tokens[name])

    stamp = time.strftime("%H%M")
    status, asset = _call(
        "POST",
        "/assets",
        {
            "title": f"Căn hộ AML demo {stamp}",
            "subtype": "apartment",
            "location": "22 Nguyễn Huệ, Q.1, TP.HCM",
            "description": "Tài sản minh họa phát hiện AML",
            "symbol": "AML",
            "area_m2": 80,
            "legal_status": "Sổ hồng riêng",
        },
        tokens["issuer"],
    )
    asset = _must(status, asset, what="create asset")
    aid = asset["id"]
    _must(
        *_call(
            "POST",
            f"/assets/{aid}/mint",
            {"to": acc["issuer"]["address"], "amount": str(5_000 * TOKEN)},
            tokens["issuer"],
        ),
        what="mint",
    )
    # 5_000 token × 50 mUSDC = 250_000 mUSDC tổng định giá
    _must(
        *_call("POST", f"/assets/{aid}/valuation", {"valuation": str(250_000 * USDC)}, tokens["issuer"]),
        what="valuation",
    )
    # lock-up = 0 để mua sơ cấp xong niêm yết ngay
    _must(
        *_call(
            "PUT",
            f"/rules/{aid}",
            {"foreign_cap_bps": 3000, "max_holders": 0, "lockup_seconds": 0},
            tokens["compliance"],
        ),
        what="rules",
    )
    sign_deed(call, aid, tokens["issuer"], tokens["compliance"])
    _must(
        *_call(
            "POST",
            "/sales",
            {"asset_id": aid, "amount": str(1_000 * TOKEN), "price_per_token": str(PRICE)},
            tokens["issuer"],
        ),
        what="open sale",
    )
    for who, qty in (("investorA", 80), ("investorB", 80)):
        status, body = ack_and_buy(call, aid, {"amount": str(qty * TOKEN)}, tokens[who])
        _must(status, body, what=f"primary buy {who}")

    def list_and_buy(seller, buyer, amount, price, tag):
        status, listing = _call(
            "POST",
            "/market/listings",
            {"asset_id": aid, "amount": str(amount * TOKEN), "price_per_token": str(price)},
            tokens[seller],
        )
        _must(status, listing, what=f"list {tag}")
        chain_id = listing["chain_id"]
        status, bought = _call(
            "POST",
            f"/market/listings/{chain_id}/buy",
            {"amount": str(amount * TOKEN)},
            tokens[buyer],
        )
        _must(status, bought, what=f"buy {tag}")
        return listing, bought

    print(f"Tài sản demo id={aid}  định giá 50 mUSDC/token")
    print("→ Cấy rửa tiền: A bán 15 AML cho B, B bán lại 15 AML cho A (giá sát định giá)")
    list_and_buy("investorA", "investorB", 15, PRICE, "wash-leg1")
    list_and_buy("investorB", "investorA", 15, PRICE, "wash-leg2")
    print("→ Cấy lệch giá: A niêm yết 8 AML giá 150 mUSDC (3× định giá), B mua")
    list_and_buy("investorA", "investorB", 8, OFF, "off-price")
    print("→ Cấy dồn lệnh: B mua 5 lệnh nhỏ liên tiếp từ A (vận tốc 1 giờ)")
    for i in range(5):
        list_and_buy("investorA", "investorB", 2, PRICE, f"burst-{i+1}")

    print("→ Quét chain và chấm điểm…")
    status, indexed = _call("POST", "/compliance/aml/index", token=tokens["compliance"])
    _must(status, indexed, what="index")
    print(json.dumps(indexed, ensure_ascii=False, indent=2))
    status, queue = _call("GET", "/compliance/aml/alerts?status=open", token=tokens["compliance"])
    _must(status, queue, what="alerts")
    print(f"Hàng đợi mở: {queue['open']} cảnh báo")
    for row in queue["items"][:12]:
        rules = ",".join(f["code"] for f in row.get("rule_flags") or []) or "IF"
        print(
            f"  #{row['id']:>3}  điểm {row['risk_score']:5.1f}  {row['kind']:14}  "
            f"{row.get('wallet_name') or row['wallet'][:10]}  {rules}  {row['tx_hash'][:12]}…"
        )
    print()
    print("Mở http://localhost:3000/dashboard/aml (đăng nhập compliance / lab) để xem giải thích và ra quyết định.")
    print("AI chỉ gợi ý — hãy bấm Bỏ qua / Nâng cấp / Đóng băng; hash sẽ được neo lên RiskAnchor.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Minh họa phát hiện giao dịch bất thường AML")
    parser.add_argument("--live", action="store_true", help="Cấy anomaly trên lab đang chạy rồi quét cảnh báo")
    parser.add_argument("--train", action="store_true", help="Huấn luyện lại Isolation Forest")
    args = parser.parse_args()
    if args.train:
        sys.path.insert(0, str(ROOT / "scripts"))
        import train_aml

        train_aml.main()
        return
    _print_offline()
    if args.live:
        print()
        _live()


if __name__ == "__main__":
    main()
