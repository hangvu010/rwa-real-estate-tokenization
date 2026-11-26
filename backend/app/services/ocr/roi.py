"""Template-based ROI crops for lab CCCD (ID-1) and GCN (A4-ish) after flattening."""

from __future__ import annotations

# Fractions of width/height on the canonical templates (see generator.py).
# Generous boxes so a slightly imperfect warp still contains the field.

CCCD_FRONT_ROIS: dict[str, tuple[float, float, float, float]] = {
    # photo is left; values start around x=280/1012≈0.28
    "id_number": (0.26, 0.22, 0.98, 0.34),
    "full_name": (0.26, 0.33, 0.98, 0.45),
    "birth_date": (0.26, 0.44, 0.98, 0.55),
    "sex": (0.26, 0.55, 0.70, 0.66),
    "nationality": (0.26, 0.66, 0.75, 0.76),
    "residence": (0.26, 0.76, 0.98, 0.96),
    # QR lives under / beside the photo on the synthetic front
    "qr": (0.02, 0.68, 0.27, 0.98),
}

CCCD_BACK_ROIS: dict[str, tuple[float, float, float, float]] = {
    "mrz": (0.01, 0.58, 0.99, 0.99),
}

GCN_ROIS: dict[str, tuple[float, float, float, float]] = {
    "serial": (0.04, 0.20, 0.75, 0.28),
    "parcel_number": (0.04, 0.26, 0.75, 0.34),
    "map_sheet": (0.04, 0.32, 0.75, 0.40),
    "area_m2": (0.04, 0.37, 0.75, 0.46),
    "address": (0.04, 0.43, 0.96, 0.52),
    "owner": (0.04, 0.49, 0.96, 0.58),
    "metadata_sha256": (0.04, 0.55, 0.75, 0.64),
    "qr": (0.74, 0.03, 0.98, 0.20),
}


def crop_rois(data: bytes, mapping: dict[str, tuple[float, float, float, float]]) -> dict[str, bytes]:
    from app.services.ocr.preprocess import crop_frac

    return {name: crop_frac(data, box) for name, box in mapping.items()}
