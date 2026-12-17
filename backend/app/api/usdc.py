from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import parse_positive_int
from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import contract, key_for_address, send_address_tx, send_role_tx, top_up_gas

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
        raise HTTPException(status_code=400, detail=tr("Địa chỉ ví không hợp lệ.", "Invalid wallet address.")) from exc
    return {"address": checksum, "balance": str(_balance(checksum)), "decimals": 6}


class _LabOnlyRoute(APIRoute):
    """Gate a route on LAB_MODE before FastAPI parses the request body or auth dependencies."""

    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            if not get_settings().lab_mode:
                raise HTTPException(status_code=404, detail="Not Found")
            return await original(request)

        return handler


_lab_router = APIRouter(route_class=_LabOnlyRoute)


@_lab_router.post("/faucet", include_in_schema=get_settings().lab_mode)
def faucet(
    body: FaucetBody,
    user: User = Depends(require_role("issuer", "investor")),
    db: Session = Depends(get_db),
):
    """Mint MockUSDC to the logged-in lab wallet. Signing stays server-side."""
    amount = parse_positive_int(body.amount, "amount")
    if amount > _FAUCET_CAP:
        raise HTTPException(
            status_code=400,
            detail=tr("Mỗi lần nhận tiền thử nghiệm tối đa 1.000.000 mUSDC.", "You can request up to 1,000,000 mUSDC in demo funds per request."),
        )
    usdc = contract("MockUSDC")
    if key_for_address(user.address):
        tx_hash = send_address_tx(
            address=user.address,
            role_label=user.role_label,
            user_id=user.id,
            action="faucet",
            contract_name="MockUSDC",
            fn=usdc.functions.faucet(amount),
            db=db,
        )
    else:
        # Browser-wallet investor: the lab faucet costs them nothing. The admin wallet mints to itself
        # and transfers, and (lab chain only) tops up a little ETH for gas on Anvil.
        send_role_tx("admin", user.id, "faucet", "MockUSDC", usdc.functions.faucet(amount), db)
        tx_hash = send_role_tx(
            "admin", user.id, "faucetTransfer", "MockUSDC",
            usdc.functions.transfer(Web3.to_checksum_address(user.address), amount), db,
        )
        top_up_gas(user.address)
    return {
        "address": user.address,
        "amount": str(amount),
        "balance": str(_balance(user.address)),
        "tx_hash": tx_hash,
    }


router.include_router(_lab_router)
