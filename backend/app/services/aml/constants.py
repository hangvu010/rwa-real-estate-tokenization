from __future__ import annotations

from pathlib import Path

from app.core.config import ROOT

ASSET_UNIT = 10**18
USDC_UNIT = 10**6
ZERO = "0x0000000000000000000000000000000000000000"

# Trade kinds that the detector scores.
TRADE_KINDS = ("primary_buy", "market_buy", "p2p_transfer")

FEATURE_NAMES = [
    "price_deviation",
    "log_amount",
    "log_cost",
    "hour_of_day",
    "day_of_week",
    "tx_count_1h",
    "tx_count_24h",
    "value_24h_log",
    "unique_counterparties_7d",
    "wallet_age_hours",
    "is_new_wallet",
    "p2p_ratio_7d",
    "near_threshold_count_24h",
    "foreign_share_bps",
    "foreign_headroom_bps",
    "is_market",
    "is_p2p",
    "cycle2",
    "cycle3",
    "opposite_pair_24h",
]

ARTIFACT_DIR = Path(ROOT) / "backend" / "data" / "aml"
MODEL_PATH = ARTIFACT_DIR / "iforest.joblib"
META_PATH = ARTIFACT_DIR / "meta.json"
MODEL_VERSION = "iforest-v1"

# Decision codes stored on RiskAnchor
DECISION_DISMISSED = 0
DECISION_ESCALATED = 1
DECISION_FROZEN = 2

RULE_LABELS = {
    "price_deviation": "Giá lệch xa định giá on-chain (valuationPerToken)",
    "velocity": "Vận tốc giao dịch bất thường trong 1 giờ",
    "wash": "Dấu hiệu rửa tiền / giao dịch vòng (A→B→A)",
    "cycle3": "Chu trình 3 ví (A→B→C→A) trong cửa sổ ngắn",
    "new_wallet_burst": "Ví mới phát sinh nhiều giao dịch trong thời gian ngắn",
    "structuring": "Nhiều lệnh sát dưới ngưỡng khai báo (structuring)",
    "foreign_cap_edge": "Giao dịch đẩy tỷ lệ sở hữu nước ngoài sát trần",
    "odd_hour": "Giao dịch vào giờ bất thường (đêm khuya)",
}
