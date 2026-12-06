#!/usr/bin/env python3
"""Train the offline valuation model (docs/dinh-gia-ai-oracle.md, mục 4 "Model card").

Data: Tinix Vietnam Real Estate Listings 2025-2026, https://huggingface.co/datasets/tinixai/vietnam-real-estates
(CC BY-NC 4.0, non-commercial use with attribution). Pinned revision below. These are ASKING prices
from listings (not transaction prices). Used here: Hà Nội + TP.HCM sale listings.

- shard_0000 (listings published 2025-06-01 .. 2025-07-30): random 70 / 15 / 15 split into train,
  calibration (split-conformal intervals) and test.
- shard_0009 (a later slice of the same dataset): out-of-time test, to show drift honestly.

    .venv/bin/pip install pyarrow pandas      # training only; the API needs neither
    python scripts/train_valuation.py --download      # fetches the two shards (~330 MB) into backend/data/valuation/
    python scripts/train_valuation.py --data-dir /path/with/shards

Writes backend/app/services/valuation/model/valuation-ridge-v1.json (served by the API; its sha256
is the on-chain modelHash) and docs/valuation-metrics.json.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.valuation import features as F  # noqa: E402

DATASET = "tinixai/vietnam-real-estates"
REVISION = "ca3fedcbb089bf65f7e4cfb03316cce4bd0d779f"
SHARD_TRAIN = "shard_0000.parquet"
SHARD_OOT = "shard_0009.parquet"
SEED = 42
MIN_DISTRICT_ROWS = 50
AREA_RANGE = (15.0, 2000.0)
PRICE_RANGE = (3e8, 5e11)  # 300 triệu .. 500 tỷ VND
PPM2_RANGE = (1e7, 1.5e9)  # 10 triệu .. 1,5 tỷ VND/m²
COLUMNS = ["name", "description", "property_type_name", "province_name", "district_name", "price", "area",
           "floor_count", "frontage_width", "road_width", "bedroom_count", "published_at"]
OUT_MODEL = ROOT / "backend" / "app" / "services" / "valuation" / "model" / "valuation-ridge-v1.json"
OUT_METRICS = ROOT / "docs" / "valuation-metrics.json"


def download(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    for shard in (SHARD_TRAIN, SHARD_OOT):
        dest = data_dir / shard
        if dest.exists():
            continue
        url = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/{shard}"
        print("download", url)
        urllib.request.urlretrieve(url, dest)


def load(path: Path):
    import pandas as pd

    df = pd.read_parquet(path, columns=COLUMNS)
    n_raw = len(df)
    df["price"] = pd.to_numeric(df["price"], errors="coerce")  # stored as text in the parquet
    df = df[df["province_name"].isin(F.PROVINCES) & df["property_type_name"].isin(F.TYPE_BY_DATASET_NAME)]
    df = df[df["price"].between(*PRICE_RANGE) & df["area"].between(*AREA_RANGE)]
    ppm2 = df["price"] / df["area"]
    df = df[ppm2.between(*PPM2_RANGE)]
    df = df[df["district_name"].notna()]
    df = df.drop_duplicates(subset=["name", "price", "area"])
    return df.reset_index(drop=True), n_raw


def to_inputs(df) -> list[dict]:
    return [F.inputs_from_listing(r) for r in df.to_dict("records")]


def build_spec(train_inputs: list[dict]) -> dict:
    from collections import Counter

    counts = Counter(F.district_key(i["province"], i["district"]) for i in train_inputs)
    districts = sorted(d for d, n in counts.items() if n >= MIN_DISTRICT_ROWS)
    # District x property type: an apartment in Quận 1 and land in Quận 1 are priced differently.
    dt_counts = Counter(f"{F.district_key(i['province'], i['district'])}|{i['property_type']}" for i in train_inputs)
    district_types = sorted(k for k, n in dt_counts.items() if n >= MIN_DISTRICT_ROWS and k.rsplit("|", 1)[0] in districts)
    impute = {}
    for name, cap, kind in F.NUMERIC:
        vals = [F._transform(min(float(i[name]), cap), cap, kind) for i in train_inputs if F._num(i.get(name)) is not None]
        impute[name] = float(np.median(vals)) if vals else 0.0
    lac = float(np.mean([math.log(float(i["area_m2"])) for i in train_inputs]))
    return {"districts": districts, "district_types": district_types, "log_area_center": round(lac, 6), "impute": impute, "area_range": list(AREA_RANGE)}


def encode_all(inputs: list[dict], spec: dict) -> tuple[np.ndarray, np.ndarray]:
    rows, keep = [], []
    for k, i in enumerate(inputs):
        try:
            clean = F.validate(i, spec)
        except F.InputError:
            continue
        rows.append(F.encode(clean, spec))
        keep.append(k)
    return np.asarray(rows, dtype=float), np.asarray(keep, dtype=int)


def metrics(y_true_vnd: np.ndarray, y_pred_vnd: np.ndarray) -> dict:
    ape = np.abs(y_pred_vnd - y_true_vnd) / y_true_vnd
    log_err = np.log(y_pred_vnd) - np.log(y_true_vnd)
    ss_res = float(np.sum(log_err**2))
    ly = np.log(y_true_vnd)
    ss_tot = float(np.sum((ly - ly.mean()) ** 2))
    return {
        "n": int(len(y_true_vnd)),
        "mae_vnd": float(np.mean(np.abs(y_pred_vnd - y_true_vnd))),
        "median_ae_vnd": float(np.median(np.abs(y_pred_vnd - y_true_vnd))),
        "mape": float(np.mean(ape)),
        "median_ape": float(np.median(ape)),
        "within_10pct": float(np.mean(ape <= 0.10)),
        "within_20pct": float(np.mean(ape <= 0.20)),
        "r2_log": 1 - ss_res / ss_tot,
    }


def baseline_ppm2(train_in, train_y, test_in) -> np.ndarray:
    """Naive comparator: median price per m² of (district, type) x area."""
    from collections import defaultdict

    by = defaultdict(list)
    allp = []
    for i, y in zip(train_in, train_y):
        p = y / float(i["area_m2"])
        by[(i["province"], i["district"], i["property_type"])].append(p)
        allp.append(p)
    med = {k: float(np.median(v)) for k, v in by.items()}
    glob = float(np.median(allp))
    return np.asarray([med.get((i["province"], i["district"], i["property_type"]), glob) * float(i["area_m2"]) for i in test_in])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=ROOT / "backend" / "data" / "valuation")
    ap.add_argument("--download", action="store_true")
    args = ap.parse_args()
    if args.download:
        download(args.data_dir)
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import RidgeCV

    df, n_raw = load(args.data_dir / SHARD_TRAIN)
    rng = np.random.default_rng(SEED)
    idx = rng.permutation(len(df))
    n_tr, n_cal = int(0.70 * len(df)), int(0.15 * len(df))
    parts = {"train": idx[:n_tr], "calibration": idx[n_tr : n_tr + n_cal], "test": idx[n_tr + n_cal :]}
    inputs = to_inputs(df)
    prices = df["price"].to_numpy(dtype=float)
    train_inputs = [inputs[k] for k in parts["train"]]
    spec = build_spec(train_inputs)

    data = {}
    for name, ix in parts.items():
        X, keep = encode_all([inputs[k] for k in ix], spec)
        data[name] = (X, prices[ix][keep], [inputs[ix[k]] for k in keep])
    oot_df, oot_raw = load(args.data_dir / SHARD_OOT)
    X, keep = encode_all(to_inputs(oot_df), spec)
    data["oot"] = (X, oot_df["price"].to_numpy(dtype=float)[keep], None)
    oot_dates = (str(oot_df["published_at"].min())[:10], str(oot_df["published_at"].max())[:10])
    tr_dates = (str(df["published_at"].min())[:10], str(df["published_at"].max())[:10])

    Xtr, ytr, _ = data["train"]
    ridge = RidgeCV(alphas=[0.01, 0.1, 1.0, 3.0, 10.0, 30.0, 100.0]).fit(Xtr, np.log(ytr))
    hgb = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.08, random_state=SEED).fit(Xtr, np.log(ytr))

    Xcal, ycal, _ = data["calibration"]
    res = np.abs(np.log(ycal) - ridge.predict(Xcal))
    n = len(res)
    q80 = float(np.quantile(res, min(1.0, math.ceil((n + 1) * 0.80) / n)))
    q90 = float(np.quantile(res, min(1.0, math.ceil((n + 1) * 0.90) / n)))

    report = {"ridge": {}, "hist_gradient_boosting": {}, "baseline_district_ppm2": {}}
    for split in ("test", "oot"):
        Xs, ys, ins = data[split]
        lp = ridge.predict(Xs)
        m = metrics(ys, np.exp(lp))
        m["coverage_80"] = float(np.mean(np.abs(np.log(ys) - lp) <= q80))
        m["coverage_90"] = float(np.mean(np.abs(np.log(ys) - lp) <= q90))
        report["ridge"][split] = m
        report["hist_gradient_boosting"][split] = metrics(ys, np.exp(hgb.predict(Xs)))
        if ins is not None:
            report["baseline_district_ppm2"][split] = metrics(ys, baseline_ppm2(data["train"][2], data["train"][1], ins))

    names = F.feature_names(spec)
    t = report["ridge"]["test"]
    artifact = {
        "version": "valuation-ridge-v1",
        "algorithm": "Ridge regression on log(price VND), alpha by leave-one-out CV; split-conformal intervals",
        "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data": {
            "name": "Tinix Vietnam Real Estate Listings 2025-2026",
            "source": f"https://huggingface.co/datasets/{DATASET}",
            "revision": REVISION,
            "license": "CC BY-NC 4.0",
            "synthetic": False,
            "kind": "asking prices from sale listings (not transaction prices)",
            "shards": {"train_calibration_test": SHARD_TRAIN, "out_of_time_test": SHARD_OOT},
            "published_range": {"train": tr_dates, "out_of_time": oot_dates},
            "filter": {
                "provinces": list(F.PROVINCES),
                "property_types": list(F.PROPERTY_TYPES.values()),
                "price_vnd": list(PRICE_RANGE),
                "area_m2": list(AREA_RANGE),
                "price_per_m2_vnd": list(PPM2_RANGE),
                "min_rows_per_district": MIN_DISTRICT_ROWS,
                "dedupe": "name + price + area",
            },
            "rows": {"shard_raw": int(n_raw), "after_filter": int(len(df)), **{k: int(len(v[1])) for k, v in data.items()}, "oot_raw": int(oot_raw)},
        },
        "spec": spec,
        "feature_names": names,
        "coef": [round(float(c), 8) for c in ridge.coef_],
        "intercept": round(float(ridge.intercept_), 8),
        "alpha": float(ridge.alpha_),
        "feature_mean": [round(float(v), 8) for v in Xtr.mean(axis=0)],
        "conformal": {"q80": round(q80, 6), "q90": round(q90, 6), "n_calibration": n},
        "metrics": {"test": t, "out_of_time": report["ridge"]["oot"]},
        "limits": [
            "Giá rao bán (asking price) trên tin đăng, không phải giá giao dịch công chứng; thường cao hơn giá chốt.",
            "Chỉ Hà Nội và TP.HCM, 5 loại hình; quận/huyện có dưới 50 tin trong tập huấn luyện bị loại.",
            "Pháp lý và mặt tiền/ngõ đọc từ chữ trong tin đăng bằng từ khóa, có thể sai.",
            "Không có khoảng cách tới trung tâm, tuổi nhà, nội thất, hướng: quận/huyện đại diện cho vị trí.",
            "Dữ liệu 2025-2026; giá thay đổi theo thời gian, cần huấn luyện lại định kỳ (xem out_of_time).",
        ],
    }
    OUT_MODEL.write_text(json.dumps(artifact, ensure_ascii=False, indent=1) + "\n")
    import hashlib

    sha = hashlib.sha256(OUT_MODEL.read_bytes()).hexdigest()
    full = {"model_hash": "0x" + sha, "version": artifact["version"], "alpha": artifact["alpha"],
            "conformal": artifact["conformal"], "data": artifact["data"], "metrics": report}
    OUT_METRICS.write_text(json.dumps(full, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"model_hash": "0x" + sha, "alpha": ridge.alpha_, "q80": q80, "q90": q90, "rows": artifact["data"]["rows"]}, indent=1))
    for algo, splits in report.items():
        for split, m in splits.items():
            print(f"{algo:24s} {split:5s} n={m['n']:6d} MAPE={m['mape']:.3f} medAPE={m['median_ape']:.3f} "
                  f"MAE={m['mae_vnd']/1e9:.2f} tỷ  R2log={m['r2_log']:.3f} w20={m['within_20pct']:.2f}"
                  + (f" cov80={m['coverage_80']:.2f} cov90={m['coverage_90']:.2f}" if "coverage_80" in m else ""))


if __name__ == "__main__":
    main()
