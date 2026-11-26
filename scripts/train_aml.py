#!/usr/bin/env python3
"""Train Isolation Forest on synthetic normals, evaluate hybrid detector, write artifacts + metrics."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models.db import AmlModelRun, SessionLocal  # noqa: E402
from app.services.aml.eval import evaluate, format_markdown  # noqa: E402
from app.services.aml.generator import featurize, generate  # noqa: E402
from datetime import datetime


def main() -> None:
    rows = generate(n_normal=8000, n_each=250, seed=7)
    X, y, types, feats, trades = featurize(rows)
    report = evaluate(X, y, types, feats, trades, retrain=True)
    report["seed"] = 7
    report["n_normal_requested"] = 8000
    report["n_each_anomaly"] = 250
    out_json = ROOT / "docs" / "aml-metrics.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    md = format_markdown(report)
    print(md)
    print("Wrote", out_json)
    # Record a model run if the lab DB is migrated (optional).
    try:
        db = SessionLocal()
        db.add(
            AmlModelRun(
                model_version=report["model_version"],
                n_train=report["n_normal"],
                metrics_json=json.dumps(report, ensure_ascii=False),
                notes="synthetic train (scripts/train_aml.py)",
                trained_at=datetime.utcnow(),
            )
        )
        db.commit()
        db.close()
    except Exception as exc:  # noqa: BLE001
        print("Note: did not write aml_model_runs (DB not migrated yet?):", exc)


if __name__ == "__main__":
    main()
