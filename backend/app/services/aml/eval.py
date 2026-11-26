"""Evaluate rule-only, Isolation-Forest-only, and the hybrid detector."""

from __future__ import annotations

import json
from collections import defaultdict

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
    roc_auc_score,
)

from app.services.aml.features import vector_row
from app.services.aml.model import load, train
from app.services.aml.rules import apply_rules
from app.services.aml.trades import Trade


def _metrics(y_true: np.ndarray, y_pred: np.ndarray, y_score: np.ndarray | None = None) -> dict:
    p, r, f1, _ = precision_recall_fscore_support(y_true, y_pred, average="binary", zero_division=0)
    out = {
        "precision": float(p),
        "recall": float(r),
        "f1": float(f1),
        "support_positive": int(y_true.sum()),
        "support_negative": int((1 - y_true).sum()),
        "confusion": {
            "tn": int(((y_true == 0) & (y_pred == 0)).sum()),
            "fp": int(((y_true == 0) & (y_pred == 1)).sum()),
            "fn": int(((y_true == 1) & (y_pred == 0)).sum()),
            "tp": int(((y_true == 1) & (y_pred == 1)).sum()),
        },
    }
    if y_score is not None and len(set(y_true.tolist())) > 1:
        out["roc_auc"] = float(roc_auc_score(y_true, y_score))
        out["pr_auc"] = float(average_precision_score(y_true, y_score))
    else:
        out["roc_auc"] = None
        out["pr_auc"] = None
    return out


def _per_type(types: list[str], y_pred: np.ndarray) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for name in sorted(set(types)):
        if name == "normal":
            continue
        idx = np.array([t == name for t in types])
        total = int(idx.sum())
        caught = int(y_pred[idx].sum())
        out[name] = {"total": total, "caught": caught, "recall": (caught / total) if total else 0.0}
    return out


def evaluate(X, y, types, feats, trades: list[Trade], *, retrain: bool = True) -> dict:
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=int)
    if retrain:
        train(X[y == 0])
    from app.services.aml.model import load as _load, score_features

    pipe, meta = _load()

    rule_pred = np.zeros(len(y), dtype=int)
    if_pred = np.zeros(len(y), dtype=int)
    if_score = np.zeros(len(y), dtype=float)  # higher = riskier, for AUC
    hybrid = np.zeros(len(y), dtype=int)
    hybrid_score = np.zeros(len(y), dtype=float)

    for i, (feat, tr) in enumerate(zip(feats, trades)):
        flags = apply_rules(tr, feat)
        hard = any(f["severity"] in ("high", "medium") for f in flags)
        rule_pred[i] = 1 if hard else 0
        sc = score_features(feat, pipe, meta)
        if_pred[i] = 1 if sc["if_flagged"] else 0
        if_score[i] = sc["risk_score"]
        hybrid[i] = 1 if (hard or sc["if_flagged"]) else 0
        # Hybrid score: bump to at least 70 when a medium/high rule fires, else IF risk.
        hybrid_score[i] = max(sc["risk_score"], 75.0 if hard else 0.0, 55.0 if flags else 0.0)

    report = {
        "n": int(len(y)),
        "n_normal": int((y == 0).sum()),
        "n_anomaly": int((y == 1).sum()),
        "model_version": meta["model_version"],
        "threshold": meta["threshold"],
        "rule_only": {**_metrics(y, rule_pred), "per_type": _per_type(types, rule_pred)},
        "iforest_only": {**_metrics(y, if_pred, if_score), "per_type": _per_type(types, if_pred)},
        "hybrid": {**_metrics(y, hybrid, hybrid_score), "per_type": _per_type(types, hybrid)},
    }
    return report


def format_markdown(report: dict) -> str:
    def row(name: str, m: dict) -> str:
        roc = m.get("roc_auc")
        pr = m.get("pr_auc")
        roc_s = "—" if roc is None else f"{roc:.3f}"
        pr_s = "—" if pr is None else f"{pr:.3f}"
        c = m["confusion"]
        return (
            f"| {name} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} | {roc_s} | {pr_s} "
            f"| {c['tp']}/{c['fn']}/{c['fp']}/{c['tn']} |"
        )

    lines = [
        "| Bộ phát hiện | Precision | Recall | F1 | ROC-AUC | PR-AUC | TP/FN/FP/TN |",
        "|---|---:|---:|---:|---:|---:|---|",
        row("Chỉ rule", report["rule_only"]),
        row("Chỉ Isolation Forest", report["iforest_only"]),
        row("Lai (rule ∨ IF)", report["hybrid"]),
        "",
        "Recall theo từng loại anomaly (lai):",
        "",
        "| Loại | Tổng | Bắt được | Recall |",
        "|---|---:|---:|---:|",
    ]
    for name, rec in report["hybrid"]["per_type"].items():
        lines.append(f"| `{name}` | {rec['total']} | {rec['caught']} | {rec['recall']:.3f} |")
    return "\n".join(lines) + "\n"
