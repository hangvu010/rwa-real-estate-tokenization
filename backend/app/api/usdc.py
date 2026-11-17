from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import parse_positive_int
from app.models.db import User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import contract, send_address_tx

router = APIRouter(prefix="/usdc", tags=["usdc"])

# Lab faucet cap: 1_000_000 mUSDC per call.
_FAUCET_CAP = 1_000_000 * 10**6


class FaucetBody(BaseModel):
    amount: str


def _balance(address: str) -> int:
    usdc = contract("MockUSDC")
    return int(usdc.functions.balanceOf(Web3.to_checksum_address(address)).call())


@router.get("/me")
def my_balance(user: User = Depends(get_current_user)):
    balance = _balance(user.address)
    return {"address": user.address, "balance": str(balance), "decimals": 6}


@router.get("/balance/{address}")
def balance_of(address: str, _: User = Depends(get_current_user)):
    try:
        checksum = Web3.to_checksum_address(address)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Địa chỉ ví không hợp lệ") from exc
    return {"address": checksum, "balance": str(_balance(checksum)), "decimals": 6}


@router.post("/faucet")
def faucet(
    body: FaucetBody,
    user: User = Depends(require_role("issuer", "investor")),
    db: Session = Depends(get_db),
):
    """Mint MockUSDC to the logged-in lab wallet. Signing stays server-side."""
    amount = parse_positive_int(body.amount, "amount")
    if amount > _FAUCET_CAP:
        raise HTTPException(status_code=400, detail="Mỗi lần nhận tối đa 1.000.000 mUSDC")
    usdc = contract("MockUSDC")
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="faucet",
        contract_name="MockUSDC",
        fn=usdc.functions.faucet(amount),
        db=db,
    )
    return {
        "address": user.address,
        "amount": str(amount),
        "balance": str(_balance(user.address)),
        "tx_hash": tx_hash,
    }
