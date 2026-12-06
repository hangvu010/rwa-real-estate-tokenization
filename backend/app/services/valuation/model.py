"""Serve the offline valuation model (ridge regression on log price, JSON artifact).

No pickle and no scikit-learn at runtime: the artifact is plain JSON (weights, feature spec,
conformal quantiles, metrics) and its sha256 is the model hash an appraiser signs on-chain
(Appraisal.modelHash). Change one weight and the hash, so the on-chain reference, changes too.
"""

from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

from app.services.valuation import features as F

MODEL_DIR = Path(__file__).resolve().parent / "model"
DEFAULT_ARTIFACT = MODEL_DIR / "valuation-ridge-v1.json"


class ValuationModel:
    def __init__(self, path: Path = DEFAULT_ARTIFACT):
        self.path = Path(path)
        raw = self.path.read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()
        self.art = json.loads(raw)
        self.spec = self.art["spec"]
        self.names = F.feature_names(self.spec)
        if self.names != self.art["feature_names"]:
            raise RuntimeError("model artifact does not match features.py (retrain: scripts/train_valuation.py)")
        self.coef = self.art["coef"]
        self.intercept = float(self.art["intercept"])
        self.mean = self.art["feature_mean"]
        # log-price of the "average training listing" (all features at their training mean)
        self.base_log = self.intercept + sum(w * m for w, m in zip(self.coef, self.mean))

    @property
    def model_hash(self) -> str:
        return "0x" + self.sha256

    @property
    def version(self) -> str:
        return self.art["version"]

    def predict(self, inputs: dict) -> dict:
        clean = F.validate(inputs, self.spec)
        x = F.encode(clean, self.spec)
        log_pred = self.intercept + sum(w * v for w, v in zip(self.coef, x))
        # Exact additive attribution in log space: log_pred = base_log + sum(contrib).
        groups: dict[str, float] = {}
        for name, w, v, m in zip(self.names, self.coef, x, self.mean):
            g = F.group_of(name)
            groups[g] = groups.get(g, 0.0) + w * (v - m)
        contributions = sorted(
            (
                {
                    "factor": g,
                    "label": F.GROUP_LABELS.get(g, g),
                    "log_contribution": round(c, 6),
                    "percent": round((math.exp(c) - 1) * 100, 1),
                }
                for g, c in groups.items()
            ),
            key=lambda item: -abs(item["log_contribution"]),
        )
        q80 = float(self.art["conformal"]["q80"])
        q90 = float(self.art["conformal"]["q90"])
        vnd = math.exp(log_pred)
        return {
            "inputs": clean,
            "estimate_vnd": round(vnd),
            "low_vnd": round(math.exp(log_pred - q80)),
            "high_vnd": round(math.exp(log_pred + q80)),
            "low90_vnd": round(math.exp(log_pred - q90)),
            "high90_vnd": round(math.exp(log_pred + q90)),
            "interval": "80% (split conformal, held-out calibration set)",
            "baseline_vnd": round(math.exp(self.base_log)),
            "contributions": contributions,
            "model_version": self.version,
            "model_hash": self.model_hash,
        }

    def card(self) -> dict:
        a = self.art
        return {
            "version": a["version"],
            "model_hash": self.model_hash,
            "algorithm": a["algorithm"],
            "trained_at": a["trained_at"],
            "data": a["data"],
            "metrics": a["metrics"],
            "conformal": a["conformal"],
            "limits": a["limits"],
            "options": {
                "property_types": F.PROPERTY_TYPES,
                "legal_statuses": F.LEGAL_STATUSES,
                "location_kinds": F.LOCATION_KINDS,
                "districts": {
                    p: sorted(d.split("|", 1)[1] for d in self.spec["districts"] if d.startswith(p + "|")) for p in F.PROVINCES
                },
                "area_range": self.spec["area_range"],
            },
        }


@lru_cache
def get_model() -> ValuationModel:
    return ValuationModel()
