"""Deterministic red-flag rules. Human-readable; they can flag a trade even when IF is calm."""

from __future__ import annotations

from app.core.config import get_settings
from app.services.aml.constants import RULE_LABELS, USDC_UNIT
from app.services.aml.trades import Trade


def apply_rules(trade: Trade, feat: dict[str, float]) -> list[dict]:
    s = get_settings()
    flags: list[dict] = []

    def add(code: str, severity: str, detail: str) -> None:
        flags.append({"code": code, "label": RULE_LABELS[code], "severity": severity, "detail": detail})

    dev = feat.get("price_deviation") or 0.0
    if trade.kind in ("primary_buy", "market_buy") and trade.valuation_per_token and dev >= s.aml_price_dev:
        add(
            "price_deviation",
            "high",
            f"Giá {trade.price_per_token} lệch {dev:.0%} so với valuationPerToken {trade.valuation_per_token} "
            f"(ngưỡng {s.aml_price_dev:.0%})",
        )

    if feat.get("tx_count_1h", 0) >= s.aml_velocity_1h:
        add("velocity", "medium", f"{int(feat['tx_count_1h'])} giao dịch trong 1 giờ (ngưỡng {s.aml_velocity_1h})")

    if feat.get("cycle2"):
        add("wash", "high", "Cặp ví đảo chiều A→B rồi B→A, cùng tài sản, lượng gần nhau, trong cửa sổ ngắn")

    if feat.get("cycle3"):
        add("cycle3", "high", "Chu trình 3 ví A→B→C→A trên cùng tài sản trong cửa sổ ngắn")

    if feat.get("is_new_wallet") and feat.get("tx_count_24h", 0) >= s.aml_new_wallet_burst:
        add(
            "new_wallet_burst",
            "high",
            f"Ví mới ({feat['wallet_age_hours']:.1f} giờ) đã có {int(feat['tx_count_24h'])} giao dịch / 24h",
        )

    threshold = int(s.aml_structuring_usdc) * USDC_UNIT
    if feat.get("near_threshold_count_24h", 0) >= 3 and trade.cost:
        add(
            "structuring",
            "medium",
            f"{int(feat['near_threshold_count_24h'])} lệnh trong 24h nằm ở "
            f"{s.aml_structuring_ratio:.0%}–100% ngưỡng {s.aml_structuring_usdc} mUSDC",
        )

    if trade.kind in ("primary_buy", "market_buy") and feat.get("foreign_share_bps", 0) >= s.aml_foreign_edge_bps:
        add(
            "foreign_cap_edge",
            "medium",
            f"Tỷ lệ sở hữu nước ngoài {int(feat['foreign_share_bps'])} bps, sát/vượt "
            f"{s.aml_foreign_edge_bps} bps (trần asset {trade.foreign_cap_bps} bps)",
        )

    hour = int(feat.get("hour_of_day") or 0)
    if hour >= 1 and hour <= 4:
        add("odd_hour", "low", f"Giao dịch lúc {hour:02d}h (giờ UTC của block.timestamp)")

    return flags
