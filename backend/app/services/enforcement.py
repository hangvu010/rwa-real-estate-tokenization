"""Opt-in KYC claim revocation on enforcement (freeze / AML freeze).

Freezing a wallet only blocks it on one asset. Revoking the investor's KYC blocks them on every
asset: the platform claims on their ONCHAINID are revoked (ClaimIdentityRegistry.isVerified turns
false) and the wallet leaves the legacy IdentityRegistry whitelist (old assets, Marketplace,
DocumentRegistry, DividendDistributor). It is opt-in: compliance ticks "Thu hồi KYC (ONCHAINID)".

The helper is idempotent and retry-safe: claims already revoked are skipped, the legacy whitelist is
only touched while the wallet is still on it, an already revoked profile is left alone, and a retry
of a completed revocation does not write a second claim_revoke row. A revoked holder can still exit
through liquidation or buyback (burnFromVault skips the compliance checks). Unfreezing does not
restore KYC; the investor has to redo KYC.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import EnforcementAction, KycApplication, User
from app.services import onchainid
from app.services.chain import contract, send_role_tx

logger = logging.getLogger(__name__)

MSG_OK_VI = "Đã thu hồi KYC (Hồ sơ định danh số) và gỡ trạng thái xác minh của ví."
MSG_OK_EN = "KYC (Digital Identity) revoked and wallet verification removed."
MSG_ALREADY_VI = "KYC của ví này đã được thu hồi từ trước."
MSG_ALREADY_EN = "This wallet's KYC was already revoked."
MSG_PARTIAL_VI = (
    "Đã tạm khóa tài khoản, nhưng thu hồi KYC chưa hoàn tất. Vui lòng thử lại thao tác thu hồi KYC "
    "(an toàn khi lặp lại) hoặc gỡ trạng thái xác minh thủ công."
)
MSG_PARTIAL_EN = (
    "The account was frozen, but KYC revocation did not complete. Please retry the KYC revocation "
    "(safe to repeat) or remove the verified status manually."
)


def _legacy_verified(addr: str) -> bool:
    return bool(contract("IdentityRegistry").functions.isVerified(addr).call())


def _profile_status(db: Session, user: User) -> str | None:
    if user.role_label != "investor":
        return None
    from app.services import workflow as wf

    return wf.investor_profile(db, user.id).kyc_status


def _already_recorded(db: Session, target: User | None) -> bool:
    if target is None or not hasattr(db, "query"):
        return False
    return (
        db.query(EnforcementAction)
        .filter(EnforcementAction.kind == "claim_revoke", EnforcementAction.target_user_id == target.id)
        .first()
        is not None
    )


def revoke_kyc_on_enforcement(
    db: Session,
    *,
    target: User | None,
    wallet: str,
    actor: User,
    asset_id: int | None,
    reason: dict,
) -> dict:
    """Revoke KYC claims + legacy whitelist for `wallet`. Never raises: failures come back as a
    partial result so the caller (whose freeze already succeeded) can report it."""
    from app.api.auditor import record_enforcement
    from app.api.kyc import _profile_to

    addr = Web3.to_checksum_address(wallet)
    out: dict = {
        "requested": True,
        "ok": False,
        "partial": True,
        "wallet": addr,
        "claim_tx_hashes": [],
        "whitelist_tx_hash": None,
        "tx_hashes": [],
        "profile_status": None,
        "already_revoked": False,
        "message_vi": MSG_PARTIAL_VI,
        "message_en": MSG_PARTIAL_EN,
        "error": None,
    }
    try:
        prof_before = _profile_status(db, target) if target is not None else None
        claims_before = bool(onchainid.status(addr).get("verified")) if onchainid.available() else False
        legacy_before = _legacy_verified(addr)

        claim_hashes = list(onchainid.revoke_claims(db, wallet=addr, actor_id=actor.id) or [])
        out["claim_tx_hashes"] = claim_hashes
        whitelist_hash = None
        if legacy_before:
            registry = contract("IdentityRegistry")
            whitelist_hash = send_role_tx(
                role="compliance",
                user_id=actor.id,
                action="removeFromWhitelist",
                contract_name="IdentityRegistry",
                fn=registry.functions.removeFromWhitelist(addr),
                db=db,
            )
        out["whitelist_tx_hash"] = whitelist_hash
        hashes = claim_hashes + ([whitelist_hash] if whitelist_hash else [])
        out["tx_hashes"] = hashes

        changed = bool(hashes) or claims_before or legacy_before
        if target is not None and target.role_label == "investor":
            if prof_before == "approved":
                _profile_to(db, target, "revoked", actor,
                            reason=reason.get("reason_text") or "Thu hồi KYC khi xử lý vi phạm",
                            reason_code=reason.get("reason_code") or "OTHER")
                changed = True
            elif prof_before != "revoked" and changed:
                # Lab wallets whitelisted straight on chain keep profile "none" (or expired/pending);
                # the state machine has no revoke edge from there, so record the revocation directly.
                from app.services import workflow as wf

                prof = wf.investor_profile(db, target.id)
                prof.kyc_status = "revoked"
                wf.append_audit(db, "kyc", prof.id, prof_before or "none", "revoked", actor, {
                    "reason": reason.get("reason_text") or "Thu hồi KYC khi xử lý vi phạm",
                    "reason_code": reason.get("reason_code") or "OTHER",
                    "now": datetime.utcnow(),
                })
                db.commit()
            out["profile_status"] = _profile_status(db, target)
            if changed:
                # Same marker as POST /kyc/unwhitelist so the investor dashboard says "removed".
                db.add(
                    KycApplication(
                        user_id=target.id,
                        full_name=target.display_name,
                        id_number="lab-removed",
                        note="KYC revoked by compliance during enforcement",
                        status="removed",
                        reviewed_at=datetime.utcnow(),
                        reviewer_id=actor.id,
                        tx_hash=whitelist_hash or (claim_hashes[0] if claim_hashes else ""),
                    )
                )
                db.commit()

        if changed or not _already_recorded(db, target):
            record_enforcement(
                db,
                kind="claim_revoke",
                asset_id=asset_id,
                target_user_id=target.id if target is not None else None,
                actor=actor,
                reason=reason,
                tx_hash=hashes[0] if hashes else "",
            )
        out.update(ok=True, partial=False, message_vi=MSG_OK_VI, message_en=MSG_OK_EN)
        if not changed:
            out.update(already_revoked=True, message_vi=MSG_ALREADY_VI, message_en=MSG_ALREADY_EN)
    except Exception as exc:  # noqa: BLE001 - report partial failure instead of a 500
        logger.warning("kyc revocation after freeze failed for %s: %s", addr, exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        detail = getattr(exc, "detail", None) or str(exc)
        out["error"] = str(detail)[:300]
    return out
