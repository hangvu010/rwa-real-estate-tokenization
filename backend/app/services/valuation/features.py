"""Feature engineering shared by training (scripts/train_valuation.py) and inference (model.py).

One function turns a property description into the model's input vector, so the model is served
with exactly the features it was trained on (no train/serve skew).

Data: Tinix Vietnam Real Estate Listings 2025-2026 (tinixai/vietnam-real-estates on Hugging Face,
CC BY-NC 4.0). These are ASKING prices from listings, not notarised transaction prices. Legal status
and street frontage are not columns in the dataset: they are read from the listing text with the
keyword rules below (heuristic, documented in the model card).
"""

from __future__ import annotations

import math
import re
import unicodedata

PROPERTY_TYPES: dict[str, str] = {
    "house": "Nhà",
    "land": "Đất",
    "apartment": "Căn hộ chung cư",
    "villa": "Biệt thự/Nhà liền kề",
    "shophouse": "Shophouse",
}
TYPE_BY_DATASET_NAME = {v: k for k, v in PROPERTY_TYPES.items()}

PROVINCES = ("Hà Nội", "Hồ Chí Minh")

LEGAL_STATUSES: dict[str, str] = {
    "so_do_hong": "Có sổ đỏ / sổ hồng",
    "chua_so": "Hợp đồng mua bán / chờ sổ / vi bằng",
    "khong_ro": "Tin đăng không ghi",
}
LOCATION_KINDS: dict[str, str] = {
    "mat_tien": "Mặt phố / mặt tiền",
    "hem_ngo": "Trong ngõ / hẻm",
    "khong_ro": "Không ghi",
}

# Keyword rules applied to the listing title + description (lower-cased, NFC).
_LEGAL_OK = ("sổ đỏ", "sổ hồng", "sổ riêng", "sổ đẹp", "sẵn sổ", "có sổ")
_LEGAL_PENDING = ("hđmb", "hợp đồng mua bán", "chờ sổ", "đang làm sổ", "vi bằng", "giấy tay", "sổ chung")
_FRONT = ("mặt phố", "mặt tiền", "mặt đường")
_ALLEY = ("ngõ", "hẻm", "kiệt", "ngách")


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").lower()


def legal_from_text(text: str) -> str:
    t = _norm(text)
    if any(k in t for k in _LEGAL_PENDING):
        return "chua_so"
    if any(k in t for k in _LEGAL_OK):
        return "so_do_hong"
    return "khong_ro"


def location_from_text(text: str) -> str:
    t = _norm(text)
    if any(k in t for k in _FRONT):
        return "mat_tien"
    if any(re.search(rf"\b{k}\b", t) for k in _ALLEY):
        return "hem_ngo"
    return "khong_ro"


def normalize_district(district: str) -> str:
    """The dataset names HCM's numbered districts "7"; show and key them as "Quận 7"."""
    d = unicodedata.normalize("NFC", (district or "").strip())
    return f"Quận {d}" if d.isdigit() else d


def district_key(province: str, district: str) -> str:
    return f"{province}|{normalize_district(district)}"


# Numeric inputs: (name, cap, transform). Missing values are imputed with the training median and
# flagged with a "<name>_missing" indicator, so "not given" is its own learned effect.
NUMERIC = (
    ("floors", 10.0, "linear"),
    ("frontage_m", 30.0, "log1p"),
    ("road_width_m", 40.0, "log1p"),
    ("bedrooms", 10.0, "linear"),
)


def _num(value) -> float | None:
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or v <= 0:
        return None
    return v


def _transform(v: float, cap: float, kind: str) -> float:
    v = min(v, cap)
    return math.log1p(v) if kind == "log1p" else v


def feature_names(spec: dict) -> list[str]:
    names = ["log_area"]
    names += [f"log_area×{t}" for t in PROPERTY_TYPES if t != "house"]
    names += [f"type={t}" for t in PROPERTY_TYPES if t != "house"]
    names += [f"district={d}" for d in spec["districts"]]
    names += [f"district×type={d}" for d in spec.get("district_types", [])]
    names += [f"legal={k}" for k in LEGAL_STATUSES if k != "khong_ro"]
    names += [f"location={k}" for k in LOCATION_KINDS if k != "khong_ro"]
    for name, _cap, _kind in NUMERIC:
        names += [name, f"{name}_missing"]
    return names


# Feature -> human group shown in the UI as one factor.
def group_of(feature: str) -> str:
    if feature.startswith("log_area"):
        return "area"
    if feature.startswith("type="):
        return "property_type"
    if feature.startswith("district"):
        return "district"
    if feature.startswith("legal="):
        return "legal_status"
    if feature.startswith("location="):
        return "location_kind"
    return feature.removesuffix("_missing")


GROUP_LABELS = {
    "area": "Diện tích",
    "property_type": "Loại hình",
    "district": "Quận / huyện",
    "legal_status": "Pháp lý",
    "location_kind": "Mặt tiền / trong ngõ",
    "floors": "Số tầng",
    "frontage_m": "Mặt tiền (m)",
    "road_width_m": "Đường trước nhà (m)",
    "bedrooms": "Phòng ngủ",
}


class InputError(ValueError):
    pass


def validate(inputs: dict, spec: dict) -> dict:
    """Normalise API inputs; raise InputError with a Vietnamese message."""
    ptype = inputs.get("property_type")
    if ptype not in PROPERTY_TYPES:
        raise InputError("Loại hình không hợp lệ (house, land, apartment, villa, shophouse)")
    province = inputs.get("province")
    if province not in PROVINCES:
        raise InputError("Mô hình chỉ học dữ liệu Hà Nội và TP.HCM")
    district = normalize_district(inputs.get("district") or "")
    if district_key(province, district) not in spec["districts"]:
        raise InputError(f"Quận/huyện '{district}' không có trong dữ liệu huấn luyện của {province}")
    area = _num(inputs.get("area_m2"))
    lo, hi = spec["area_range"]
    if area is None or not (lo <= area <= hi):
        raise InputError(f"Diện tích phải trong khoảng {lo:g}–{hi:g} m² (phạm vi dữ liệu huấn luyện)")
    legal = inputs.get("legal_status") or "khong_ro"
    if legal not in LEGAL_STATUSES:
        raise InputError("Tình trạng pháp lý không hợp lệ")
    loc = inputs.get("location_kind") or "khong_ro"
    if loc not in LOCATION_KINDS:
        raise InputError("Vị trí (mặt tiền / ngõ) không hợp lệ")
    out = {"property_type": ptype, "province": province, "district": district, "area_m2": area, "legal_status": legal, "location_kind": loc}
    for name, cap, _kind in NUMERIC:
        v = _num(inputs.get(name))
        if inputs.get(name) not in (None, "") and v is None:
            raise InputError(f"{GROUP_LABELS[name]} phải là số dương")
        out[name] = v if v is None else min(v, cap)
    return out


def encode(clean: dict, spec: dict) -> list[float]:
    """Validated inputs -> feature vector in feature_names(spec) order."""
    x: list[float] = []
    la = math.log(clean["area_m2"])
    x.append(la)
    # Area slope per type, centred on the training mean so "type" and "area" read independently.
    lc = spec.get("log_area_center", 0.0)
    x += [la - lc if clean["property_type"] == t else 0.0 for t in PROPERTY_TYPES if t != "house"]
    x += [1.0 if clean["property_type"] == t else 0.0 for t in PROPERTY_TYPES if t != "house"]
    dk = district_key(clean["province"], clean["district"])
    x += [1.0 if dk == d else 0.0 for d in spec["districts"]]
    dtk = f"{dk}|{clean['property_type']}"
    x += [1.0 if dtk == d else 0.0 for d in spec.get("district_types", [])]
    x += [1.0 if clean["legal_status"] == k else 0.0 for k in LEGAL_STATUSES if k != "khong_ro"]
    x += [1.0 if clean["location_kind"] == k else 0.0 for k in LOCATION_KINDS if k != "khong_ro"]
    for name, cap, kind in NUMERIC:
        v = clean.get(name)
        if v is None:
            x += [spec["impute"][name], 1.0]
        else:
            x += [_transform(v, cap, kind), 0.0]
    return x


def inputs_from_listing(row: dict) -> dict:
    """One dataset row -> API-style inputs (used by the training script)."""
    text = f"{row.get('name') or ''} {row.get('description') or ''}"
    return {
        "property_type": TYPE_BY_DATASET_NAME.get(row.get("property_type_name") or ""),
        "province": row.get("province_name"),
        "district": normalize_district(row.get("district_name") or ""),
        "area_m2": row.get("area"),
        # NaN / 0 in the dataset = not given
        "floors": _num(row.get("floor_count")),
        "frontage_m": _num(row.get("frontage_width")),
        "road_width_m": _num(row.get("road_width")),
        "bedrooms": _num(row.get("bedroom_count")),
        "legal_status": legal_from_text(text),
        "location_kind": location_from_text(text),
    }
