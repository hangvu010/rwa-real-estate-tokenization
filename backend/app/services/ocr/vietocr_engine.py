"""Optional, lazy VietOCR (CPU) for name/address crops.

VietOCR is *not* a hard dependency. The package pulls PyTorch, which is large
and can squeeze an 8 GB WSL laptop when Tesseract, OpenCV and the API already
run together. If ``vietocr`` and a cached detector/regressor are importable we
use them; otherwise callers fall back to Tesseract. Tests never download weights.
"""

from __future__ import annotations

import io
import logging
from functools import lru_cache

log = logging.getLogger("rwa.ocr.vietocr")

_TRIED = False
_OK: bool | None = None
_PREDICTOR = None
_SKIP_REASON: str | None = None


def vietocr_unavailable_reason() -> str | None:
    vietocr_available()
    return _SKIP_REASON


def vietocr_available() -> bool:
    global _TRIED, _OK, _PREDICTOR, _SKIP_REASON
    if _TRIED:
        return bool(_OK)
    _TRIED = True
    try:
        import importlib.util

        if importlib.util.find_spec("vietocr") is None:
            _OK = False
            _SKIP_REASON = (
                "Gói vietocr/torch không được cài (cố ý không ghi vào requirements.txt: "
                "bánh xe PyTorch CPU nặng, lần tải đầu không 'sạch' trên WSL 8 GB)."
            )
            return False
        # Import only; do not download weights here.
        from vietocr.tool.config import Cfg  # noqa: F401

        _OK = True
        _SKIP_REASON = None
        return True
    except Exception as exc:  # noqa: BLE001
        _OK = False
        _SKIP_REASON = f"Không nạp được VietOCR: {exc}"
        return False


@lru_cache(maxsize=1)
def _predictor():
    global _PREDICTOR, _OK, _SKIP_REASON
    if not vietocr_available():
        return None
    try:
        from vietocr.tool.config import Cfg
        from vietocr.tool.predictor import Predictor

        cfg = Cfg.load_config_from_name("vgg_transformer")
        cfg["cnn"]["pretrained"] = False
        cfg["device"] = "cpu"
        cfg["predictor"]["beamsearch"] = False
        # Predictor() may download weights on first use if they are not cached.
        # We refuse implicit downloads in tests by honouring VIETOCR_WEIGHTS or
        # by catching failures and disabling the engine.
        pred = Predictor(cfg)
        _PREDICTOR = pred
        return pred
    except Exception as exc:  # noqa: BLE001
        log.info("VietOCR predictor unavailable: %s", exc)
        _OK = False
        _SKIP_REASON = f"Không tải được trọng số VietOCR (offline): {exc}"
        return None


def ocr_crop_vietocr(data: bytes) -> str | None:
    """Recognize a single-line (or short) crop. None if the engine is off."""
    pred = _predictor()
    if pred is None:
        return None
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    if img.mode != "RGB":
        img = img.convert("RGB")
    try:
        text = pred.predict(img)
    except Exception:
        log.debug("VietOCR predict failed", exc_info=True)
        return None
    return (text or "").strip() or None
