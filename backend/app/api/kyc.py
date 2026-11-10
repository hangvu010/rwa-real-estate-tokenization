from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.models.db import KycApplication, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import contract, send_role_tx

router = APIRouter(prefix="/kyc", tags=["kyc"])


class SubmitKyc(BaseModel):
    full_name: str
    id_number: str
    note: str = ""


@router.post("/submit")
def submit_kyc(
    body: SubmitKyc,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    app = KycApplication(
        user_id=user.id,
        full_name=body.full_name,
        id_number=body.id_number,
        note=body.note,
        status="pending",
    )
    db.add(app)
    db.commit()
    db.refresh(app)
    return {"id": app.id, "status": app.status}


@router.get("/pending")
def list_pending(
    _: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    rows = db.query(KycApplication).filter(KycApplication.status == "pending").all()
    out = []
    for r in rows:
        u = db.get(User, r.user_id)
        out.append(
            {
                "id": r.id,
                "full_name": r.full_name,
                "id_number": r.id_number,
                "note": r.note,
                "status": r.status,
                "user": {"id": u.id, "username": u.username, "address": u.address} if u else None,
            }
        )
    return out


@router.get("/mine")
def my_kyc(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id)
        .order_by(KycApplication.id.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "full_name": r.full_name,
            "status": r.status,
            "tx_hash": r.tx_hash,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/{kyc_id}/approve")
def approve_kyc(
    kyc_id: int,
    reviewer: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    app = db.get(KycApplication, kyc_id)
    if not app:
        raise HTTPException(status_code=404, detail="KYC not found")
    if app.status != "pending":
        raise HTTPException(status_code=400, detail=f"Already {app.status}")
    applicant = db.get(User, app.user_id)
    if not applicant:
        raise HTTPException(status_code=400, detail="Applicant missing")

    registry = contract("IdentityRegistry")
    addr = Web3.to_checksum_address(applicant.address)
    tx_hash = send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action="addToWhitelist",
        contract_name="IdentityRegistry",
        fn=registry.functions.addToWhitelist(addr),
        db=db,
    )
    app.status = "approved"
    app.reviewed_at = datetime.utcnow()
    app.reviewer_id = reviewer.id
    app.tx_hash = tx_hash
    db.commit()
    return {"id": app.id, "status": app.status, "tx_hash": tx_hash, "address": addr}


@router.post("/{kyc_id}/reject")
def reject_kyc(
    kyc_id: int,
    reviewer: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    app = db.get(KycApplication, kyc_id)
    if not app:
        raise HTTPException(status_code=404, detail="KYC not found")
    app.status = "rejected"
    app.reviewed_at = datetime.utcnow()
    app.reviewer_id = reviewer.id
    db.commit()
    return {"id": app.id, "status": app.status}
