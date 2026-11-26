#!/usr/bin/env python3
"""OCR KYC demo: generate synthetic CCCD/GCN, evaluate, optionally write sample images.

  PYTHONPATH=backend ../.venv/bin/python scripts/ocr_demo.py --eval
  PYTHONPATH=backend ../.venv/bin/python scripts/ocr_demo.py --samples /tmp/ocr-samples
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.ocr.engine import ocr_available
from app.services.ocr.eval import cer, cer_folded, field_equal, summarize
from app.services.ocr.generator import (
    _rng,
    degrade,
    random_person,
    render_cccd_back,
    render_cccd_front,
    render_gcn,
    sample_gcn_fields,
)
from app.services.ocr.pipeline import read_cccd_pair, read_legal

CCCD_KEYS = ("id_number", "full_name", "birth_date", "sex", "nationality", "residence")
LEGAL_KEYS = ("serial", "parcel_number", "map_sheet", "area_m2", "address", "owner", "metadata_sha256")

# Published numbers from the first OCR PR (seed 7, no QR / no MRZ repair / no ROI), 26/11/2026.
BASELINE = {
    "engine": "tesseract-vie",
    "date": "2026-11-26",
    "cccd_mild": {
        "n": 16,
        "per_field": {
            "id_number": {"accuracy": 1.0},
            "full_name": {"accuracy": 0.9375},
            "birth_date": {"accuracy": 1.0},
            "sex": {"accuracy": 0.9375},
            "nationality": {"accuracy": 0.375},
            "residence": {"accuracy": 0.8125},
        },
        "mean_cer": 0.16617549117549119,
        "mrz_checksum_pass_rate": 0.0625,
        "mean_cer_folded_name": 0.0625,
    },
    "cccd_harsh": {
        "n": 8,
        "per_field": {
            "id_number": {"accuracy": 1.0},
            "full_name": {"accuracy": 0.5},
            "birth_date": {"accuracy": 0.375},
            "sex": {"accuracy": 0.5},
            "nationality": {"accuracy": 0.0},
            "residence": {"accuracy": 0.0},
        },
        "mean_cer": 0.6001602564102564,
        "mrz_checksum_pass_rate": 0.25,
        "mean_cer_folded_name": 0.5,
    },
    "legal_mild": {
        "n": 10,
        "per_field": {
            "serial": {"accuracy": 1.0},
            "parcel_number": {"accuracy": 0.8},
            "map_sheet": {"accuracy": 0.9},
            "area_m2": {"accuracy": 1.0},
            "address": {"accuracy": 0.8},
            "owner": {"accuracy": 0.8},
            "metadata_sha256": {"accuracy": 0.0},
        },
        "mean_cer": 0.46649505886136017,
    },
    "legal_harsh": {
        "n": 5,
        "per_field": {
            "serial": {"accuracy": 1.0},
            "parcel_number": {"accuracy": 0.0},
            "map_sheet": {"accuracy": 0.2},
            "area_m2": {"accuracy": 1.0},
            "address": {"accuracy": 0.2},
            "owner": {"accuracy": 0.4},
            "metadata_sha256": {"accuracy": 0.0},
        },
        "mean_cer": 0.6840068887747468,
    },
}


def eval_cccd(n: int, seed: int, level: str) -> dict:
    rng = _rng(seed)
    rows = []
    checksum_ok = 0
    checksum_raw = 0
    qr_ok = 0
    for i in range(n):
        person = random_person(rng)
        front = degrade(render_cccd_front(person), rng, level=level)
        back = degrade(render_cccd_back(person), rng, level=level)
        result = read_cccd_pair(front, back)
        if result.get("mrz_ok"):
            checksum_ok += 1
        if result.get("mrz_ok_raw") or (result.get("mrz") or {}).get("ok_raw"):
            checksum_raw += 1
        if result.get("qr_ok"):
            qr_ok += 1
        fields = result["fields"]
        expected = {
            "id_number": person.id_number,
            "full_name": person.full_name,
            "birth_date": person.birth.strftime("%d/%m/%Y"),
            "sex": person.sex,
            "nationality": person.nationality,
            "residence": person.residence,
        }
        match = {k: field_equal("cccd", k, expected[k], fields.get(k)) for k in CCCD_KEYS}
        text_cer = cer(person.full_name, fields.get("full_name") or "")
        text_cer_fold = cer_folded(person.full_name, fields.get("full_name") or "")
        rows.append({"match": match, "cer": text_cer, "cer_folded": text_cer_fold, "mrz_ok": bool(result.get("mrz_ok"))})
    out = summarize(rows, CCCD_KEYS)
    out["mrz_checksum_pass_rate"] = checksum_ok / n if n else None
    out["mrz_checksum_pass_rate_raw"] = checksum_raw / n if n else None
    out["qr_decode_rate"] = qr_ok / n if n else None
    out["mean_cer_folded_name"] = sum(r["cer_folded"] for r in rows) / n if n else None
    out["level"] = level
    return out


def eval_legal(n: int, seed: int, level: str) -> dict:
    rng = _rng(seed + 99)
    rows = []
    qr_ok = 0
    for i in range(n):
        person = random_person(rng)
        fields = sample_gcn_fields(rng, owner=person.full_name, address=person.residence)
        png = degrade(render_gcn(fields), rng, level=level)
        result = read_legal(png, filename="gcn-scan.png")
        if result.get("qr_ok"):
            qr_ok += 1
        got = result["fields"]
        match = {k: field_equal("legal", k, fields.get(k), got.get(k)) for k in LEGAL_KEYS}
        ref = " | ".join(str(fields.get(k) or "") for k in LEGAL_KEYS)
        hyp = " | ".join(str(got.get(k) or "") for k in LEGAL_KEYS)
        rows.append({"match": match, "cer": cer(ref, hyp)})
    out = summarize(rows, LEGAL_KEYS)
    out["qr_decode_rate"] = qr_ok / n if n else None
    out["level"] = level
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="OCR KYC demo / evaluation")
    parser.add_argument("--eval", action="store_true", help="Run synthetic evaluation and write docs/ocr-metrics.json")
    parser.add_argument("--samples", type=Path, help="Write a front/back/GCN sample trio into this directory")
    parser.add_argument("--n-cccd", type=int, default=16)
    parser.add_argument("--n-legal", type=int, default=10)
    args = parser.parse_args()

    print("tesseract-vie available:", ocr_available())
    if args.samples:
        args.samples.mkdir(parents=True, exist_ok=True)
        rng = _rng(2026)
        person = random_person(rng)
        fields = sample_gcn_fields(rng, owner=person.full_name, address=person.residence, area=72.5)
        (args.samples / "cccd-front.png").write_bytes(render_cccd_front(person))
        (args.samples / "cccd-back.png").write_bytes(render_cccd_back(person))
        (args.samples / "gcn-scan.png").write_bytes(degrade(render_gcn(fields), rng, level="mild"))
        (args.samples / "labels.json").write_text(
            json.dumps(
                {
                    "person": person.__dict__
                    | {
                        "birth": person.birth.isoformat(),
                        "expiry": person.expiry.isoformat(),
                        "issued": person.issued.isoformat(),
                        "full_name": person.full_name,
                    },
                    "gcn": fields,
                },
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        print("wrote samples to", args.samples)

    if args.eval:
        if not ocr_available():
            print("Cannot evaluate: install tesseract-ocr and tesseract-ocr-vie", file=sys.stderr)
            return 2
        report = {
            "engine": "qr+tesseract-vie",
            "notes": (
                "After improvements (CCCD QR as primary source, checksum-guided MRZ repair, "
                "card flatten + ROI crops, nationality from MRZ/QR, address fuzzy-match, GCN metadata QR). "
                "Synthetic templates with an embedded QR + mild/harsh rotation-blur-noise. "
                "This still inflates accuracy versus real phone photos (glare on plastic, worn QR, skewed stamps). "
                "`before` is the published 26/11/2026 baseline (same seeds, no QR/repair/ROI). "
                "mrz_checksum_pass_rate_raw is the rate before checksum-guided correction; "
                "mrz_checksum_pass_rate is after. qr_decode_rate is measured on these synthetic cards/scans."
            ),
            "before": BASELINE,
            "cccd_mild": eval_cccd(args.n_cccd, 7, "mild"),
            "cccd_harsh": eval_cccd(max(args.n_cccd // 2, 4), 17, "harsh"),
            "legal_mild": eval_legal(args.n_legal, 7, "mild"),
            "legal_harsh": eval_legal(max(args.n_legal // 2, 4), 17, "harsh"),
        }
        out = ROOT / "docs" / "ocr-metrics.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
