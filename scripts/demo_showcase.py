#!/usr/bin/env python3
"""Showcase data for screenshots and demos: realistic Vietnamese assets in every step of the dossier flow.

Run on a fresh lab (make demo-reset && make demo-up), before any e2e run, so the lists hold only these:
  API_URL=http://127.0.0.1:8000 python scripts/demo_showcase.py

Creates, for the lab issuer:
  operating        Căn hộ 2PN Lam Sơn Residence, B-1207  (offering settled, investors A and B hold tokens)
  offering (open)  Nhà phố thương mại Thảo Điền, lô SH-04 (part subscribed)
  approved         Shophouse Bạch Đằng, căn SH-11          (tokenized, offering not yet drafted)
  listing_review   Nhà phố 4 tầng Kim Mã
  legal_review     Căn hộ dịch vụ Dịch Vọng                (checklist passed, waiting for the appraisal)
  legal_review     Đất nền Long Phước, thửa 312            (just taken by Compliance)
  submitted        Căn hộ 1PN Ecopark Sky Oasis
  needs_info       Kho xưởng Tân Uyên                       (owner name on the certificate differs)
  rejected         Đất nền Nhơn Trạch                       (mortgaged, no release letter)
  draft            Văn phòng tầng 9, tòa Bitexco            (certificate not uploaded yet)
"""

from __future__ import annotations

import os
import secrets
import sys
import time
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab_offering as L  # noqa: E402

USDC = 10**6


def dossier(api, acc, title, subtype, address, area, supply, desc, spv=True, cert=True):
    d = api.as_("issuer", "POST", "/workflow/dossiers", {
        "title": title, "subtype": subtype, "address": address, "area_m2": area, "description": desc,
        "certificate_no": ("CS " + secrets.token_hex(3).upper()) if cert else "",
        "certificate_sha256": secrets.token_hex(32) if cert else "", "max_supply_tokens": supply})
    if spv:
        api.as_("issuer", "PUT", f"/workflow/dossiers/{d['id']}/spv", {
            "name": f"Công ty TNHH SPV {title.split(',')[0]}"[:120], "enterprise_code": "03" + secrets.token_hex(4),
            "wallet_address": acc["issuer"]["address"]})
    return d


def move(api, who, d, to, **kw):
    return api.as_(who, "POST", f"/workflow/dossiers/{d['id']}/transitions", {"to": to, **kw})


def main() -> None:
    api = L.Api(os.environ.get("API_URL", "http://127.0.0.1:8000"))
    acc = {a["username"]: a for a in api.call("GET", "/auth/accounts")}
    for n in ("issuer", "investorA", "investorB"):
        api.as_("compliance", "POST", f"/kyc/whitelist/{acc[n]['id']}?foreign=false&tier=2")

    L.issue(api, holders={"investorA": 600, "investorB": 300}, retained=100, symbol="LSB1207",
            title="Căn hộ 2PN Lam Sơn Residence, B-1207", address="12 Lam Sơn, phường Sài Gòn, TP.HCM", area_m2=74,
            description="Căn hộ 2 phòng ngủ tầng 12, hướng Đông Nam, đang cho thuê 18 triệu đồng/tháng.")

    d = L.approved_dossier(api, title="Nhà phố thương mại Thảo Điền, lô SH-04", max_supply=2000, subtype="shophouse",
                           area_m2=126, address="18 Quốc Hương, phường An Khánh, TP.HCM", valuation_raw=240_000 * USDC,
                           description="Nhà phố 1 trệt 3 lầu mặt tiền Quốc Hương, có hợp đồng thuê 5 năm với chuỗi cà phê.")
    api.as_("issuer", "POST", f"/workflow/dossiers/{d['id']}/tokenize", {"symbol": "TDSH04"})
    now = api.chain_time()
    o = api.as_("issuer", "POST", f"/workflow/dossiers/{d['id']}/offerings", {
        "price_raw": str(120 * USDC), "soft_cap_tokens": 900, "hard_cap_tokens": 1800, "min_purchase_tokens": 5,
        "tier1_max_tokens": 200, "tier2_max_tokens": 800, "opens_at": L._iso(now + timedelta(seconds=3)),
        "closes_at": L._iso(now + timedelta(days=10)), "fee_bps": 150, "retained_tokens": 200,
        "retained_lockup_days": 365})
    api.as_("issuer", "POST", f"/workflow/offerings/{o['id']}/transitions", {"to": "scheduled"})
    for n in ("investorA", "investorB"):
        api.as_(n, "POST", "/usdc/faucet", {"amount": str(100_000 * USDC)})
    for _ in range(60):
        if api.as_("issuer", "GET", f"/offerings/{o['id']}")["state"] == "open":
            break
        time.sleep(1)
    api.as_("investorA", "POST", f"/offerings/{o['id']}/subscribe", {"amount": "420"})
    api.as_("investorB", "POST", f"/offerings/{o['id']}/subscribe", {"amount": "180"})

    d = L.approved_dossier(api, title="Shophouse Bạch Đằng, căn SH-11", max_supply=4720, subtype="shophouse",
                           area_m2=98, address="74 Bạch Đằng, phường Hải Châu, Đà Nẵng",
                           description="Shophouse 2 mặt tiền ven sông Hàn, tầng trệt đang cho thuê làm showroom.")
    api.as_("issuer", "POST", f"/workflow/dossiers/{d['id']}/tokenize", {"symbol": "BDSH11"})

    checklist = {k: {"passed": True} for k in L.LEGAL_CHECKLIST}
    d = dossier(api, acc, "Nhà phố 4 tầng Kim Mã", "building", "215 Kim Mã, phường Giảng Võ, Hà Nội", 62, 8240,
                "Nhà phố 4 tầng, mặt tiền 4,5 m, đang cho thuê văn phòng.")
    move(api, "issuer", d, "submitted")
    move(api, "compliance", d, "legal_review")
    api.as_("compliance", "PUT", f"/workflow/dossiers/{d['id']}/legal-review", {
        "legal_checklist": checklist, "valuation_raw": str(412_000 * USDC),
        "valuation_valid_until": L._iso(api.chain_time() + timedelta(days=90)), "spv_status": "registered"})
    move(api, "compliance", d, "listing_review")

    d = dossier(api, acc, "Căn hộ dịch vụ Dịch Vọng", "apartment", "35 Dịch Vọng Hậu, phường Cầu Giấy, Hà Nội", 55,
                3200, "Căn hộ dịch vụ 1 phòng ngủ, có nội thất, khai thác cho thuê ngắn hạn.")
    move(api, "issuer", d, "submitted")
    move(api, "compliance", d, "legal_review")
    api.as_("compliance", "PUT", f"/workflow/dossiers/{d['id']}/legal-review", {"legal_checklist": checklist})

    d = dossier(api, acc, "Đất nền Long Phước, thửa 312", "land", "Phường Long Phước, TP.HCM", 450, 5000,
                "Đất thổ cư, mặt tiền đường 12 m, đã có quy hoạch chi tiết 1/500.")
    move(api, "issuer", d, "submitted")
    move(api, "compliance", d, "legal_review")

    d = dossier(api, acc, "Căn hộ 1PN Ecopark Sky Oasis", "apartment", "Khu đô thị Ecopark, xã Nghĩa Trụ, Hưng Yên", 46,
                2100, "Căn hộ 1 phòng ngủ tầng 21, bàn giao hoàn thiện cơ bản.")
    move(api, "issuer", d, "submitted")

    d = dossier(api, acc, "Kho xưởng Tân Uyên", "building", "KCN Nam Tân Uyên, phường Tân Uyên, TP.HCM", 1850, 15000,
                "Kho xưởng khung thép, có hợp đồng thuê 3 năm với doanh nghiệp logistics.")
    move(api, "issuer", d, "submitted")
    move(api, "compliance", d, "legal_review")
    move(api, "compliance", d, "needs_info",
         reason="Tên chủ sở hữu trên GCN khác tên doanh nghiệp trong hồ sơ KYB; bổ sung văn bản đổi tên.")

    d = dossier(api, acc, "Đất nền Nhơn Trạch", "land", "Xã Nhơn Trạch, Đồng Nai", 300, 2400,
                "Đất ở tại nông thôn, mặt tiền đường liên xã.")
    move(api, "issuer", d, "submitted")
    move(api, "compliance", d, "legal_review")
    move(api, "compliance", d, "rejected", reason="Thửa đất đang thế chấp tại ngân hàng, chưa có văn bản giải chấp.",
         reason_code="mortgaged")

    dossier(api, acc, "Văn phòng tầng 9, tòa Bitexco", "building", "2 Hải Triều, phường Sài Gòn, TP.HCM", 310, 0,
            "Sàn văn phòng hạng A, đang chờ chủ sở hữu gửi bản scan GCN.", spv=False, cert=False)
    print("showcase ready")


if __name__ == "__main__":
    main()
