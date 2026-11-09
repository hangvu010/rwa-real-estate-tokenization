from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.models.db import RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import (
    contract,
    get_web3,
    load_abi,
    load_deployments,
    send_address_tx,
    send_role_tx,
)
from app.services.ipfs import pin_json

router = APIRouter(prefix="/assets", tags=["assets"])


class CreateAsset(BaseModel):
    title: str
    subtype: str = "apartment"
    location: str
    description: str = ""
    symbol: str


class MintBody(BaseModel):
    to: str
    amount: str  # integer string (wei / raw units)


class TransferBody(BaseModel):
    to: str
    amount: str  # integer string (wei / raw units)


@router.get("/chain/status")
def chain_status():
    deps = load_deployments()
    try:
        w3 = get_web3()
        connected = w3.is_connected()
        block = w3.eth.block_number if connected else None
        chain_id = w3.eth.chain_id if connected else None
    except Exception as exc:
        return {"connected": False, "error": str(exc), "deployments": deps}
    from app.core.config import get_settings

    return {
        "connected": connected,
        "block": block,
        "chainId": chain_id,
        "rpc": get_settings().anvil_rpc_url,
        "deployments": deps,
    }


@router.get("")
def list_assets(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.query(RealEstate).order_by(RealEstate.id.desc()).all()
    return [
        {
            "id": r.id,
            "title": r.title,
            "subtype": r.subtype,
            "location": r.location,
            "description": r.description,
            "metadata_uri": r.metadata_uri,
            "token_address": r.token_address,
            "symbol": r.symbol,
            "create_tx_hash": r.create_tx_hash,
        }
        for r in rows
    ]


@router.post("")
def create_asset(
    body: CreateAsset,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    metadata = {
        "title": body.title,
        "subtype": body.subtype,
        "location": body.location,
        "description": body.description,
        "symbol": body.symbol,
    }
    uri = pin_json(metadata)
    factory = contract("AssetFactory")
    name = body.title[:32]

    w3 = get_web3()
    # Pre-read count to find new token after tx
    before = factory.functions.assetCount().call()

    tx_hash = send_role_tx(
        role="issuer",
        user_id=issuer.id,
        action="createAsset",
        contract_name="AssetFactory",
        fn=factory.functions.createAsset(name, body.symbol, uri),
        db=db,
    )

    # Resolve created token address
    after = factory.functions.assetCount().call()
    if after <= before:
        raise HTTPException(status_code=500, detail="AssetFactory did not create token")
    token_addr = factory.functions.allAssets(after - 1).call()

    row = RealEstate(
        title=body.title,
        subtype=body.subtype,
        location=body.location,
        description=body.description,
        metadata_uri=uri,
        token_address=Web3.to_checksum_address(token_addr),
        symbol=body.symbol,
        issuer_id=issuer.id,
        create_tx_hash=tx_hash,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "token_address": row.token_address,
        "metadata_uri": row.metadata_uri,
        "tx_hash": tx_hash,
    }


def _token_for_asset(asset_id: int, db: Session):
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail="Asset/token not found")
    w3 = get_web3()
    token = w3.eth.contract(
        address=Web3.to_checksum_address(row.token_address),
        abi=load_abi("AssetToken"),
    )
    return row, token


@router.get("/{asset_id}/balance/{address}")
def read_balance(asset_id: int, address: str, db: Session = Depends(get_db)):
    """balanceOf qua RPC env (Anvil tuần 1; sau có thể trỏ Besu)."""
    row, token = _token_for_asset(asset_id, db)
    bal = token.functions.balanceOf(Web3.to_checksum_address(address)).call()
    return {"token_address": row.token_address, "address": address, "balance": str(bal)}


@router.post("/{asset_id}/mint")
def mint_tokens(
    asset_id: int,
    body: MintBody,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row, token = _token_for_asset(asset_id, db)
    to = Web3.to_checksum_address(body.to)
    amount = int(body.amount)
    tx_hash = send_role_tx(
        role="issuer",
        user_id=issuer.id,
        action="mint",
        contract_name="AssetToken",
        fn=token.functions.mint(to, amount),
        db=db,
    )
    return {"token_address": row.token_address, "to": to, "amount": str(amount), "tx_hash": tx_hash}


@router.post("/{asset_id}/transfer")
def transfer_tokens(
    asset_id: int,
    body: TransferBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Server-side transfer bằng lab key của user đang đăng nhập (cần KYC on-chain)."""
    row, token = _token_for_asset(asset_id, db)
    to = Web3.to_checksum_address(body.to)
    amount = int(body.amount)
    tx_hash = send_address_tx(
        address=user.address,
        role_label=user.role_label,
        user_id=user.id,
        action="transfer",
        contract_name="AssetToken",
        fn=token.functions.transfer(to, amount),
        db=db,
    )
    return {
        "token_address": row.token_address,
        "from": user.address,
        "to": to,
        "amount": str(amount),
        "tx_hash": tx_hash,
    }
