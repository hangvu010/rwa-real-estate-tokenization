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


def _on_chain_verified(address: str) -> bool:
    registry = contract("IdentityRegistry")
    return bool(registry.functions.isVerified(Web3.to_checksum_address(address)).call())


def _whitelist_address(*, address: str, reviewer: User, db: Session, action: str = "addToWhitelist") -> str:
    registry = contract("IdentityRegistry")
    addr = Web3.to_checksum_address(address)
    if registry.functions.isVerified(addr).call():
        return ""  # already whitelisted; caller may treat as no-op
    return send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action=action,
        contract_name="IdentityRegistry",
        fn=registry.functions.addToWhitelist(addr),
        db=db,
    )


@router.get("/lab-wallets")
def list_lab_wallets(
    _: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    """All seeded lab wallets + on-chain whitelist status (issuer included, no submit required)."""
    users = db.query(User).order_by(User.id).all()
    out = []
    for u in users:
        latest = (
            db.query(KycApplication)
            .filter(KycApplication.user_id == u.id)
            .order_by(KycApplication.id.desc())
            .first()
        )
        pending = (
            db.query(KycApplication)
            .filter(KycApplication.user_id == u.id, KycApplication.status == "pending")
            .order_by(KycApplication.id.desc())
            .first()
        )
        try:
            verified = _on_chain_verified(u.address)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"RPC/registry unavailable: {exc}") from exc
        out.append(
            {
                "id": u.id,
                "username": u.username,
                "display_name": u.display_name,
                "role_label": u.role_label,
                "address": u.address,
                "verified": verified,
                "kyc_status": latest.status if latest else None,
                "pending_kyc_id": pending.id if pending else None,
            }
        )
    return out


@router.post("/whitelist/{user_id}")
def whitelist_lab_wallet(
    user_id: int,
    reviewer: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    """Whitelist any lab wallet on-chain without a KYC submit (needed for Issuer Lab mint/transfer)."""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Lab user not found")

    addr = Web3.to_checksum_address(target.address)
    if _on_chain_verified(addr):
        return {
            "user_id": target.id,
            "username": target.username,
            "address": addr,
            "verified": True,
            "tx_hash": None,
            "already_whitelisted": True,
        }

    tx_hash = _whitelist_address(address=addr, reviewer=reviewer, db=db)

    # Mark any pending KYC apps for this user as approved so UI stays consistent.
    pending_rows = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == target.id, KycApplication.status == "pending")
        .all()
    )
    now = datetime.utcnow()
    for app in pending_rows:
        app.status = "approved"
        app.reviewed_at = now
        app.reviewer_id = reviewer.id
        app.tx_hash = tx_hash

    # If issuer/admin never submitted KYC, record a lab whitelist audit row.
    if not pending_rows and target.role_label != "investor":
        db.add(
            KycApplication(
                user_id=target.id,
                full_name=target.display_name,
                id_number="lab-direct",
                note="Direct lab whitelist (no investor KYC submit)",
                status="approved",
                reviewed_at=now,
                reviewer_id=reviewer.id,
                tx_hash=tx_hash,
            )
        )
    db.commit()
    return {
        "user_id": target.id,
        "username": target.username,
        "address": addr,
        "verified": True,
        "tx_hash": tx_hash,
        "already_whitelisted": False,
    }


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

    addr = Web3.to_checksum_address(applicant.address)
    if _on_chain_verified(addr):
        tx_hash = None
    else:
        tx_hash = _whitelist_address(address=addr, reviewer=reviewer, db=db)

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
