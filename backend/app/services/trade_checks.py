"""Shared fail-fast on-chain prechecks for primary sales and secondary market buys.

Used across PurchaseAck (signatures.py), OTP issuance (payments.py), and execution
(sales.py / market.py) so all steps enforce the exact same preconditions before
creating EIP-712 signatures, issuing OTPs, or sending transactions.
"""

from __future__ import annotations

from fastapi import HTTPException
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc
from app.models.db import RealEstate, User
from app.services.chain import asset_token, contract, revert_detail


def validate_primary_buy(asset: RealEstate, user: User, amount: int) -> tuple[str, int, int]:
    """Validate primary sale purchase preconditions. Returns (seller, price, cost)."""
    sale = contract("PrimarySale")
    token_addr = Web3.to_checksum_address(asset.token_address)
    seller, price, _receiver, inventory, is_open = sale.functions.sales(token_addr).call()
    if not is_open:
        raise HTTPException(status_code=400, detail="Đợt bán đã đóng")
    if amount > int(inventory):
        raise HTTPException(status_code=400, detail=f"Đợt bán chỉ còn {fmt_tokens(inventory, asset.symbol)}")

    token = asset_token(asset.token_address)
    if bool(token.functions.paused().call()):
        raise HTTPException(status_code=400, detail=revert_detail("EnforcedPause()"))
    if bool(token.functions.isFrozen(Web3.to_checksum_address(str(seller))).call()):
        raise HTTPException(status_code=400, detail=revert_detail("SellerFrozen(address)"))
    if bool(token.functions.isFrozen(Web3.to_checksum_address(user.address)).call()):
        raise HTTPException(status_code=400, detail=revert_detail("BuyerFrozen(address)"))

    registry = contract("IdentityRegistry")
    if not bool(registry.functions.isVerified(Web3.to_checksum_address(user.address)).call()):
        raise HTTPException(status_code=400, detail=revert_detail("NotVerified(address)"))

    cost = int(sale.functions.quote(amount, int(price)).call())
    usdc = contract("MockUSDC")
    usdc_bal = int(usdc.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
    if usdc_bal < cost:
        raise HTTPException(
            status_code=400,
            detail=f"Cần {fmt_usdc(cost)}, ví chỉ có {fmt_usdc(usdc_bal)}. Hãy nhận thêm mUSDC trước.",
        )
    return str(seller), int(price), cost


def validate_market_buy(chain_id: int, symbol: str, user: User, amount: int) -> tuple[str, str, int, int]:
    """Validate secondary market buy preconditions. Returns (seller, token_addr, price, cost)."""
    market = contract("Marketplace")
    seller, token_addr, remaining, price, active = market.functions.listings(chain_id).call()
    if not active:
        raise HTTPException(status_code=400, detail="Lệnh bán đã kết thúc")
    if amount > int(remaining):
        raise HTTPException(status_code=400, detail=f"Lệnh bán chỉ còn {fmt_tokens(remaining, symbol)}")
    if user.address.lower() == str(seller).lower():
        raise HTTPException(status_code=400, detail="Không thể mua lệnh bán của chính mình")

    seller_token = asset_token(str(token_addr))
    if bool(seller_token.functions.paused().call()):
        raise HTTPException(status_code=400, detail=revert_detail("EnforcedPause()"))
    if bool(seller_token.functions.isFrozen(Web3.to_checksum_address(str(seller))).call()):
        raise HTTPException(status_code=400, detail=revert_detail("SellerFrozen(address)"))
    if bool(seller_token.functions.isFrozen(Web3.to_checksum_address(user.address)).call()):
        raise HTTPException(status_code=400, detail=revert_detail("BuyerFrozen(address)"))

    registry = contract("IdentityRegistry")
    if not bool(registry.functions.isVerified(Web3.to_checksum_address(user.address)).call()):
        raise HTTPException(status_code=400, detail=revert_detail("NotVerified(address)"))

    cost = int(market.functions.quote(amount, int(price)).call())
    usdc = contract("MockUSDC")
    usdc_bal = int(usdc.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
    if usdc_bal < cost:
        raise HTTPException(
            status_code=400,
            detail=f"Cần {fmt_usdc(cost)}, ví chỉ có {fmt_usdc(usdc_bal)}. Hãy nhận thêm mUSDC trước.",
        )

    seller_free = int(seller_token.functions.transferableBalanceOf(Web3.to_checksum_address(str(seller))).call())
    if seller_free < amount:
        raise HTTPException(
            status_code=400,
            detail=f"Người bán hiện chỉ còn {fmt_tokens(seller_free, symbol)} có thể chuyển, không đủ cho lệnh này",
        )
    return str(seller), str(token_addr), int(price), cost
