from decimal import Decimal

from fastapi import HTTPException

from app.core.i18n import tr

TOKEN_DECIMALS = 18
USDC_DECIMALS = 6

# Field names in API bodies -> localized (vi, en) labels for error messages.
_LABELS = {
    "amount": ("Số lượng", "Amount"),
    "price_per_token": ("Giá mỗi token", "Price per token"),
}


def parse_positive_int(raw: str, label: str) -> int:
    pair = _LABELS.get(label)
    name = tr(*pair) if pair else label
    try:
        value = int(str(raw).strip(), 10)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=tr(f"{name} không hợp lệ.", f"Invalid {name.lower()}.")) from exc
    if value <= 0:
        raise HTTPException(status_code=400, detail=tr(f"{name} phải lớn hơn 0.", f"{name} must be greater than 0."))
    if value >= 2**256:
        raise HTTPException(status_code=400, detail=tr(f"{name} quá lớn.", f"{name} is too large."))
    return value


def human(raw: int | str, decimals: int) -> str:
    """Raw integer units -> Vietnamese number: 1500000000000000000 (18) -> '1,5'."""
    value = Decimal(int(raw)) / (Decimal(10) ** decimals)
    text = f"{value:,.4f}".rstrip("0").rstrip(".")
    return text.replace(",", "\u00a0").replace(".", ",").replace("\u00a0", ".")


def fmt_tokens(raw: int | str, symbol: str = "") -> str:
    text = human(raw, TOKEN_DECIMALS)
    return f"{text} {symbol}".strip()


def fmt_usdc(raw: int | str) -> str:
    return f"{human(raw, USDC_DECIMALS)} mUSDC"


def parse_address(raw: str) -> str:
    from web3 import Web3

    try:
        return Web3.to_checksum_address(str(raw).strip())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=tr("Địa chỉ ví không hợp lệ.", "Invalid wallet address.")) from exc
