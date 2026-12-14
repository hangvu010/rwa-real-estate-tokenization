"""Isolation Forest train / load / score. CPU-only, scikit-learn + joblib."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.services.aml.constants import ARTIFACT_DIR, FEATURE_NAMES, META_PATH, MODEL_PATH, MODEL_VERSION
from app.services.aml.features import vector_row


def _pipeline(random_state: int = 7) -> Pipeline:
    # contamination is only used if we ever train on mixed data; we train on normals and
    # pick a quantile threshold from training scores, so it is set low.
    iforest = IsolationForest(
        n_estimators=200,
        max_samples=256,
        contamination=0.02,
        random_state=random_state,
        n_jobs=1,
    )
    return Pipeline([("scaler", StandardScaler()), ("iforest", iforest)])


def train(X_normal: np.ndarray, *, quantile: float = 0.02, random_state: int = 7) -> dict:
    """Fit on normal rows only. Threshold = given quantile of training decision_function."""
    if X_normal.ndim != 2 or X_normal.shape[1] != len(FEATURE_NAMES):
        raise ValueError(f"expected (*, {len(FEATURE_NAMES)}) normal matrix")
    pipe = _pipeline(random_state)
    pipe.fit(X_normal)
    scores = pipe.decision_function(X_normal)  # higher = more normal
    threshold = float(np.quantile(scores, quantile))
    means = {n: float(X_normal[:, i].mean()) for i, n in enumerate(FEATURE_NAMES)}
    stds = {n: float(X_normal[:, i].std()) for i, n in enumerate(FEATURE_NAMES)}
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipe, MODEL_PATH)
    meta = {
        "model_version": MODEL_VERSION,
        "feature_names": FEATURE_NAMES,
        "threshold": threshold,
        "quantile": quantile,
        "n_train": int(X_normal.shape[0]),
        "means": means,
        "stds": stds,
        "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    return meta


def load() -> tuple[Pipeline, dict]:
    if not MODEL_PATH.exists() or not META_PATH.exists():
        raise FileNotFoundError(f"AML model missing under {ARTIFACT_DIR}. Run scripts/aml_demo.py --train.")
    return joblib.load(MODEL_PATH), json.loads(META_PATH.read_text())


_cache: tuple[Pipeline, dict] | None = None
_load_error: str | None = None
_error_logged = False
log = logging.getLogger(__name__)


def model_status() -> dict:
    """Whether the Isolation Forest artifact loads, so AML pages can show it instead of failing silently."""
    global _load_error, _error_logged
    import sklearn

    status: dict = {
        "model_loaded": False,
        "model_path": str(MODEL_PATH),
        "sklearn_version": sklearn.__version__,
        "error": None,
    }
    try:
        _, meta = get_model()
        status["model_loaded"] = True
        status["model_version"] = meta.get("model_version", MODEL_VERSION)
        status["trained_at"] = meta.get("trained_at")
        _load_error = None
    except Exception as exc:  # noqa: BLE001
        _load_error = f"{type(exc).__name__}: {exc}"
        status["error"] = _load_error
        if not _error_logged:
            log.error(
                "AML Isolation Forest model failed to load (%s). Rule-based flags still run, but ML scores "
                "are unavailable. Check scikit-learn version compatibility or retrain with scripts/train_aml.py.",
                _load_error,
            )
            _error_logged = True
    return status


def get_model() -> tuple[Pipeline, dict]:
    global _cache
    if _cache is None:
        _cache = load()
    return _cache


def reload() -> None:
    global _cache, _error_logged
    _cache = None
    _error_logged = False


def score_features(feat: dict[str, float], pipe: Pipeline | None = None, meta: dict | None = None) -> dict:
    if pipe is None or meta is None:
        pipe, meta = get_model()
    x = np.asarray([vector_row(feat)], dtype=float)
    raw = float(pipe.decision_function(x)[0])
    threshold = float(meta["threshold"])
    # Map decision_function to 0-100 risk. Below threshold → flagged by IF.
    # A convenient scale: 50 at the threshold, rising as the score gets more negative.
    # risk ≈ 50 + 50 * tanh((threshold - raw) / scale)
    scale = max(abs(threshold), 0.05)
    risk = 50.0 + 50.0 * float(np.tanh((threshold - raw) / scale))
    risk = max(0.0, min(100.0, risk))
    return {
        "iforest_score": raw,
        "risk_score": risk,
        "if_flagged": raw < threshold,
        "threshold": threshold,
        "model_version": meta.get("model_version", MODEL_VERSION),
    }
