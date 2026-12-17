"""Admin = system owner: role management, overview, pause.

Admin has no KYC/whitelist/freeze endpoints and no balances or trading. The
contracts enforce the same split (SeparatedAccessControl): the admin wallet
cannot be granted COMPLIANCE_ROLE or ISSUER_ROLE, and compliance cannot grant
roles.
"""

import json
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import (
    AssetDossier,
    AuditSign,
    KycApplication,
    MarketListing,
    Offering,
    PrimarySaleRow,
    RealEstate,
    User,
    get_db,
)
from app.services.auth import require_role
from app.services.chain import asset_token, contract, get_web3, send_role_tx

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

ADMIN_ROLE = b"\x00" * 32
ONCHAIN_OPERATIONAL_ROLES = ("issuer", "compliance")
APP_MANAGED_ROLES = ("appraiser", "property_manager", "auditor")
ManagedRole = Literal["issuer", "compliance", "appraiser", "property_manager", "auditor"]


def _role_id(c, name: str) -> bytes:
    return getattr(c.functions, name)().call()


def _issuer_targets(db: Session) -> list[tuple[str, object]]:
    """Every contract where ISSUER_ROLE matters: factory, primary sale, each property token."""
    targets: list[tuple[str, object]] = [
        ("AssetFactory", contract("AssetFactory")),
        ("PrimarySale", contract("PrimarySale")),
    ]
    for row in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id).all():
        targets.append(("AssetToken", asset_token(row.token_address)))
    return targets


def _roles_of(address: str) -> dict:
    addr = Web3.to_checksum_address(address)
    registry = contract("IdentityRegistry")
    factory = contract("AssetFactory")
    return {
        "admin": bool(registry.functions.hasRole(ADMIN_ROLE, addr).call()),
        "compliance": bool(registry.functions.hasRole(_role_id(registry, "COMPLIANCE_ROLE"), addr).call()),
        "issuer": bool(factory.functions.hasRole(_role_id(factory, "ISSUER_ROLE"), addr).call()),
    }


@router.get("/overview")
def overview(_: User = Depends(require_role("admin", "auditor")), db: Session = Depends(get_db)):
    try:
        w3 = get_web3()
        chain = {"connected": True, "block": w3.eth.block_number, "chain_id": w3.eth.chain_id}
    except Exception as exc:
        chain = {"connected": False, "error": str(exc)}
    assets = []
    for row in db.query(RealEstate).order_by(RealEstate.id.desc()).all():
        paused = None
        supply = None
        if row.token_address and chain["connected"]:
            token = asset_token(row.token_address)
            paused = bool(token.functions.paused().call())
            supply = str(token.functions.totalSupply().call())
        assets.append(
            {
                "id": row.id,
                "title": row.title,
                "symbol": row.symbol,
                "subtype": row.subtype,
                "token_address": row.token_address,
                "paused": paused,
                "total_supply": supply,
                "status": row.status or ("tokenized" if row.token_address else "draft"),
                "valuation": row.valuation or "",
            }
        )
    open_offerings = db.query(Offering).filter(Offering.state.in_(("open", "paused"))).count()
    return {
        "chain": chain,
        "counts": {
            "users": db.query(User).count(),
            "assets": len(assets),
            "open_sales": db.query(PrimarySaleRow).filter(PrimarySaleRow.open.is_(True)).count() + open_offerings,
            "active_listings": db.query(MarketListing).filter(MarketListing.active.is_(True)).count(),
            "pending_kyc": db.query(KycApplication).filter(KycApplication.status == "pending").count(),
            "pending_listing_review": db.query(AssetDossier).filter(AssetDossier.state == "listing_review").count(),
        },
        "assets": assets,
    }


@router.get("/roles")
def list_roles(_: User = Depends(require_role("admin", "auditor")), db: Session = Depends(get_db)):
    out = []
    for u in db.query(User).order_by(User.id).all():
        try:
            roles = _roles_of(u.address)
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=tr("Không thể kết nối tới mạng hệ thống. Vui lòng thử lại sau.", "Unable to connect to the network. Please try again later."),
            ) from exc
        out.append(
            {
                "id": u.id,
                "username": u.username,
                "display_name": u.display_name,
                "role_label": u.role_label,
                "address": u.address,
                "roles": roles,
            }
        )
    return out


def _handed_over_msg() -> str:
    return tr(
        "Quyền quản trị đã được bàn giao cho cơ chế phê duyệt đa chữ ký (2/3) và thời gian chờ bảo mật. "
        "Vui lòng vào mục «Quản trị & Biểu quyết» để tạo yêu cầu: tạm dừng khẩn cấp có hiệu lực ngay khi đủ 2 xác nhận, "
        "còn thay đổi vai trò và mở lại giao dịch sẽ áp dụng sau thời gian chờ.",
        "Administrator control has been handed over to 2-of-3 multi-approval governance with a security waiting period. "
        "Please open Governance to submit a request: emergency pauses take effect after 2 approvals, while role changes and resuming trading require the waiting period.",
    )


def _require_admin_eoa(contracts: list) -> None:
    """After the governance handover the admin wallet no longer holds DEFAULT_ADMIN_ROLE: refuse
    with a pointer to the multisig instead of a raw AccessControl revert."""
    from app.services.governance import admin_eoa_holds_admin

    for c in contracts:
        if not admin_eoa_holds_admin(c):
            raise HTTPException(status_code=409, detail=_handed_over_msg())


class RoleBody(BaseModel):
    user_id: int
    role: ManagedRole


def _change_app_role(target: User, addr: str, body: RoleBody, admin: User, db: Session, grant: bool) -> dict:
    if target.role_label == "admin":
        msg = (
            tr("Tài khoản quản trị viên không được giữ thêm vai trò nghiệp vụ.", "Administrator accounts cannot hold operational roles.")
            if grant
            else tr("Không thể thu hồi vai trò của tài khoản quản trị viên.", "Cannot revoke roles from an administrator account.")
        )
        raise HTTPException(status_code=400, detail=msg)
    if target.role_label in ONCHAIN_OPERATIONAL_ROLES:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Tài khoản đang giữ vai trò Phát hành hoặc Tuân thủ. Vui lòng thu hồi vai trò hiện tại trước.",
                "This account holds an Issuer or Compliance role. Please revoke that role first.",
            ),
        )
    try:
        roles = _roles_of(addr)
    except Exception as exc:
        logger.warning("Failed to verify on-chain roles for %s: %s", addr, exc)
        raise HTTPException(
            status_code=503,
            detail=tr("Không thể xác minh quyền tài khoản từ mạng hệ thống. Vui lòng thử lại sau.", "Could not verify account permissions from the network. Please try again later."),
        ) from exc

    if roles["admin"]:
        msg = (
            tr("Tài khoản quản trị viên không được giữ thêm vai trò nghiệp vụ.", "Administrator accounts cannot hold operational roles.")
            if grant
            else tr("Không thể thu hồi vai trò của tài khoản quản trị viên.", "Cannot revoke roles from an administrator account.")
        )
        raise HTTPException(status_code=400, detail=msg)
    if roles["issuer"] or roles["compliance"]:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Ví này đang giữ vai trò Phát hành hoặc Tuân thủ. Vui lòng thu hồi trước khi cấp vai trò mới.",
                "This wallet holds an Issuer or Compliance role. Please revoke it before assigning a new role.",
            ),
        )

    if grant:
        if target.role_label != body.role:
            prev = target.role_label
            target.role_label = body.role
            db.add(
                AuditSign(
                    user_id=admin.id,
                    role_label=admin.role_label,
                    action=f"grant:{body.role}",
                    contract="off-chain",
                    tx_hash="",
                    payload=json.dumps(
                        {
                            "target_user_id": target.id,
                            "username": target.username,
                            "from_role": prev,
                            "to_role": body.role,
                        }
                    ),
                )
            )
            db.commit()
    elif target.role_label == body.role:
        prev = target.role_label
        target.role_label = "investor"
        db.add(
            AuditSign(
                user_id=admin.id,
                role_label=admin.role_label,
                action=f"revoke:{body.role}",
                contract="off-chain",
                tx_hash="",
                payload=json.dumps(
                    {
                        "target_user_id": target.id,
                        "username": target.username,
                        "from_role": prev,
                        "to_role": "investor",
                    }
                ),
            )
        )
        db.commit()

    return {
        "user_id": target.id,
        "address": addr,
        "role": body.role,
        "granted": grant,
        "role_label": target.role_label,
        "tx_hashes": [],
        "roles": roles,
    }


def _change_role(body: RoleBody, admin: User, db: Session, grant: bool) -> dict:
    target = db.get(User, body.user_id)
    if not target:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài khoản.", "Account not found."))
    addr = Web3.to_checksum_address(target.address)
    if body.role in APP_MANAGED_ROLES:
        return _change_app_role(target, addr, body, admin, db, grant)
    if grant and target.role_label in APP_MANAGED_ROLES:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Tài khoản đang giữ vai trò nghiệp vụ khác. Vui lòng thu hồi vai trò hiện tại trước.",
                "This account already holds another operational role. Please revoke it first.",
            ),
        )
    if grant and _roles_of(addr)["admin"]:
        raise HTTPException(
            status_code=400,
            detail=tr("Tài khoản quản trị viên không được giữ thêm vai trò nghiệp vụ.", "Administrator accounts cannot hold operational roles."),
        )

    if body.role == "compliance":
        registry = contract("IdentityRegistry")
        targets = [("IdentityRegistry", registry)]
        role_name = "COMPLIANCE_ROLE"
    else:
        targets = _issuer_targets(db)
        role_name = "ISSUER_ROLE"

    _require_admin_eoa([c for _, c in targets])
    txs = []
    for name, c in targets:
        role_id = _role_id(c, role_name)
        has = bool(c.functions.hasRole(role_id, addr).call())
        if has == grant:
            continue
        fn = c.functions.grantRole(role_id, addr) if grant else c.functions.revokeRole(role_id, addr)
        txs.append(
            send_role_tx(
                role="admin",
                user_id=admin.id,
                action=f"{'grant' if grant else 'revoke'}:{body.role}",
                contract_name=name,
                fn=fn,
                db=db,
            )
        )
    new_roles = _roles_of(addr)
    if grant:
        if target.role_label != body.role:
            target.role_label = body.role
            db.commit()
    elif target.role_label == body.role and not new_roles["issuer"] and not new_roles["compliance"]:
        target.role_label = "investor"
        db.commit()
    return {
        "user_id": target.id,
        "address": addr,
        "role": body.role,
        "granted": grant,
        "role_label": target.role_label,
        "tx_hashes": txs,
        "roles": new_roles,
    }


@router.post("/roles/grant")
def grant_role(body: RoleBody, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return _change_role(body, admin, db, grant=True)


@router.post("/roles/revoke")
def revoke_role(body: RoleBody, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return _change_role(body, admin, db, grant=False)


def _set_paused(asset_id: int, paused: bool, admin: User, db: Session) -> dict:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(
            status_code=404,
            detail=tr("Không tìm thấy tài sản hoặc token tương ứng.", "Property or token not found."),
        )
    token = asset_token(row.token_address)
    _require_admin_eoa([token])
    if bool(token.functions.paused().call()) == paused:
        return {"asset_id": row.id, "paused": paused, "tx_hash": None}
    tx_hash = send_role_tx(
        role="admin",
        user_id=admin.id,
        action="pause" if paused else "unpause",
        contract_name="AssetToken",
        fn=token.functions.pause() if paused else token.functions.unpause(),
        db=db,
    )
    return {"asset_id": row.id, "paused": paused, "tx_hash": tx_hash}


@router.post("/assets/{asset_id}/pause")
def pause_asset(asset_id: int, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return _set_paused(asset_id, True, admin, db)


@router.post("/assets/{asset_id}/unpause")
def unpause_asset(asset_id: int, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return _set_paused(asset_id, False, admin, db)
