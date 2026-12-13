"""P2-07: business governance motions (templates, second, discussion, open voting)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session
from web3 import Web3

from app.models.db import (
    GovernanceAsset,
    GovernanceProposal,
    ProposalComment,
    ProposalSecond,
    RealEstate,
    User,
)
from app.services import governance as gov
from app.services import workflow as wf
from app.services.chain import asset_token
from app.services.notify import user_by_address

TEMPLATES = (
    "sell_asset",
    "major_renovation",
    "change_manager",
    "change_rent",
    "accept_buyback",
    "new_issuance",
)

TEMPLATE_ONCHAIN = {
    "sell_asset": 1,
    "major_renovation": 2,
    "change_manager": 3,
    "change_rent": 4,
    "accept_buyback": 5,
    "new_issuance": 6,
}

TEMPLATE_THRESHOLD = {
    "sell_asset": {"rule": "supermajority_2_3", "label_vi": "Cần ≥ 66,7%", "label_en": "Requires ≥ 66.7%"},
    "major_renovation": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "change_manager": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "change_rent": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "accept_buyback": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "new_issuance": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
}

STAGES = (
    "draft",
    "awaiting_second",
    "discussion",
    "voting",
    "passed",
    "rejected",
    "queued",
    "executed",
    "expired",
)

SECOND_DAYS = 7
DISCUSSION_HOURS = 48
SIMILAR_COOLDOWN_DAYS = 90
ENTITY = "governance_motion"


class MotionError(Exception):
    def __init__(self, message: str, status: int = 400, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def _now() -> datetime:
    return datetime.utcnow()


def _cs(addr: str) -> str:
    return Web3.to_checksum_address(addr)


def _payload(row: GovernanceProposal) -> dict:
    try:
        return json.loads(row.payload_json or "{}")
    except json.JSONDecodeError:
        return {}


def similarity_key(asset_id: int, template: str, payload: dict) -> str:
    """Stable key for 90-day similar-proposal cooldown."""
    if template == "sell_asset":
        obj = "sell"
    elif template == "major_renovation":
        obj = str(payload.get("budget_raw") or payload.get("quote_raw") or "renovation")
    elif template == "change_manager":
        obj = (payload.get("manager") or "").lower()
    elif template == "change_rent":
        obj = str(payload.get("new_rent_raw") or "rent")
    elif template == "accept_buyback":
        obj = str(payload.get("buyback_price_raw") or "buyback")
    elif template == "new_issuance":
        obj = str(payload.get("additional_supply") or "issuance")
    else:
        obj = "other"
    return f"{asset_id}:{template}:{obj}"[:160]


def assert_no_similar_cooldown(db: Session, asset_id: int, key: str, now: datetime | None = None) -> None:
    now = now or _now()
    since = now - timedelta(days=SIMILAR_COOLDOWN_DAYS)
    row = (
        db.query(GovernanceProposal)
        .filter(
            GovernanceProposal.real_estate_id == asset_id,
            GovernanceProposal.similarity_key == key,
            GovernanceProposal.stage.in_(("rejected", "expired")),
            GovernanceProposal.updated_at >= since,
        )
        .order_by(GovernanceProposal.id.desc())
        .first()
    )
    if row is not None:
        raise MotionError(
            "Đề xuất tương tự đã bị bác bỏ hoặc hết hạn trong 90 ngày gần đây",
            status=409,
            code="similar_proposal_cooldown",
        )


def is_token_holder(ga: GovernanceAsset, address: str | None) -> bool:
    """True when wallet holds > 0 of the asset token (live balance)."""
    if not address:
        return False
    try:
        bal = int(asset_token(ga.token_address).functions.balanceOf(_cs(address)).call())
        return bal > 0
    except Exception:  # noqa: BLE001 — offline / missing RPC in unit tests
        return False


def _require_proposer(db: Session, ga: GovernanceAsset, asset: RealEstate, user: User) -> None:
    if user.role_label == "issuer" and (asset.issuer_id is None or asset.issuer_id == user.id):
        return
    if is_token_holder(ga, user.address):
        return
    raise MotionError("Chỉ người nắm token của tài sản hoặc Issuer mới tạo đề xuất được", status=403)


def _set_stage(db: Session, row: GovernanceProposal, to_stage: str, actor: User | None, reason: str = "") -> None:
    from_stage = row.stage or ""
    if from_stage == to_stage:
        return
    row.stage = to_stage
    row.updated_at = _now()
    wf.append_audit(
        db,
        ENTITY,
        row.id,
        from_stage or "none",
        to_stage,
        actor,
        {"reason": reason or f"motion:{from_stage}->{to_stage}", "now": _now()},
    )


def _expire_if_needed(db: Session, row: GovernanceProposal, actor: User | None = None) -> GovernanceProposal:
    if row.stage == "awaiting_second" and row.second_deadline and _now() > row.second_deadline:
        _set_stage(db, row, "expired", actor, "second_deadline_passed")
        db.flush()
    return row


def _sync_stage_from_chain(db: Session, row: GovernanceProposal, actor: User | None = None) -> None:
    """Map on-chain Governor state onto motion stage after voting opens."""
    if not row.stage or row.stage not in ("voting", "passed", "rejected", "queued", "executed"):
        return
    if not row.proposal_id or row.proposal_id.startswith("motion:"):
        return
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one_or_none()
    if ga is None:
        return
    try:
        g = gov.governor_of(ga)
        state = gov.STATES[int(g.functions.state(int(row.proposal_id)).call())]
    except Exception:  # noqa: BLE001
        return
    mapping = {
        "Succeeded": "passed",
        "Defeated": "rejected",
        "Canceled": "rejected",
        "Expired": "expired",
        "Queued": "queued",
        "Executed": "executed",
        "Active": "voting",
        "Pending": "voting",
    }
    target = mapping.get(state)
    if target and target != row.stage:
        _set_stage(db, row, target, actor, f"chain_state:{state}")


def actions_for_template(template: str, payload: dict, title: str) -> list[dict]:
    """Map a business template + payload to technical Governor actions."""
    note = (payload.get("note") or title or "")[:200]
    if template == "sell_asset":
        return [{"type": "set_status", "status": "ForSale", "note": note or "Bán tài sản"}]
    if template == "major_renovation":
        actions: list[dict] = [
            {"type": "set_status", "status": "UnderRenovation", "note": note or "Cải tạo lớn"},
        ]
        recipient = payload.get("recipient")
        amount = payload.get("budget_raw") or payload.get("quote_raw")
        if recipient and amount:
            actions.insert(0, {"type": "treasury_payout", "recipient": recipient, "amount": str(amount)})
        doc = payload.get("document_hash")
        if doc:
            actions.append({"type": "record_decision", "document_hash": doc, "note": note or "Báo giá cải tạo"})
        return actions
    if template == "change_manager":
        mgr = payload.get("manager")
        if not mgr:
            raise MotionError("Thiếu ví đơn vị quản lý mới")
        return [
            {
                "type": "set_manager",
                "manager": mgr,
                "name": payload.get("manager_name") or "",
                "note": note or "Đổi đơn vị quản lý",
            }
        ]
    if template == "change_rent":
        raw = payload.get("document_hash") or _decision_hash(f"rent:{payload.get('new_rent_raw')}:{note}")
        return [
            {
                "type": "record_decision",
                "document_hash": raw,
                "note": note or f"Đổi giá thuê → {payload.get('new_rent_raw')}",
            }
        ]
    if template == "accept_buyback":
        raw = payload.get("document_hash") or _decision_hash(f"buyback:{payload.get('buyback_price_raw')}:{note}")
        return [
            {
                "type": "record_decision",
                "document_hash": raw,
                "note": note or f"Chấp nhận buyback @ {payload.get('buyback_price_raw')}",
            }
        ]
    if template == "new_issuance":
        # AssetToken has no timelock-driven maxSupply bump — record the board decision only.
        raw = payload.get("document_hash") or _decision_hash(f"issuance:{payload.get('additional_supply')}:{note}")
        detail = note or f"Phát hành thêm {payload.get('additional_supply')}"
        return [
            {
                "type": "record_decision",
                "document_hash": raw,
                "note": f"{detail} (ghi biên bản; chưa tăng maxSupply on-chain)",
            }
        ]
    raise MotionError(f"Mẫu đề xuất không hỗ trợ: {template}")


def _decision_hash(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def create_motion(
    db: Session,
    *,
    asset_id: int,
    user: User,
    template: str,
    title: str,
    body: str = "",
    payload: dict | None = None,
) -> GovernanceProposal:
    if template not in TEMPLATES:
        raise MotionError("Mẫu đề xuất không hợp lệ")
    if not title or len(title.strip()) < 4:
        raise MotionError("Tiêu đề đề xuất quá ngắn")
    asset = db.get(RealEstate, asset_id)
    if not asset or not asset.token_address:
        raise MotionError("Không tìm thấy tài sản hoặc token", status=404)
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.real_estate_id == asset_id).one_or_none()
    if ga is None:
        raise MotionError('Tài sản này chưa bật biểu quyết (issuer bấm "Bật biểu quyết" trước)', status=409)
    if not user.address:
        raise MotionError("Tài khoản chưa gắn ví", status=400)
    _require_proposer(db, ga, asset, user)
    payload = dict(payload or {})
    key = similarity_key(asset_id, template, payload)
    assert_no_similar_cooldown(db, asset_id, key)

    description = f"# {title.strip()}"
    if body.strip():
        description += "\n\n" + body.strip()

    row = GovernanceProposal(
        real_estate_id=asset_id,
        governor_address=ga.governor_address,
        proposal_id=f"motion:tmp:{uuid4().hex}",
        proposer=_cs(user.address),
        description=description,
        targets_json="[]",
        values_json="[]",
        calldatas_json="[]",
        actions_json="[]",
        vote_start=0,
        vote_end=0,
        state="Pending",
        template=template,
        stage="draft",
        author_user_id=user.id,
        payload_json=json.dumps(payload, ensure_ascii=False),
        similarity_key=key,
    )
    db.add(row)
    db.flush()
    row.proposal_id = f"motion:{row.id}"
    db.flush()
    wf.append_audit(
        db,
        ENTITY,
        row.id,
        "none",
        "draft",
        user,
        {"reason": f"create:{template}", "now": _now()},
    )
    db.commit()
    db.refresh(row)
    return row


def submit_motion(db: Session, row_id: int, user: User) -> GovernanceProposal:
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError("Không tìm thấy đề xuất nghiệp vụ", status=404)
    if row.author_user_id != user.id and user.role_label not in ("admin",):
        raise MotionError("Chỉ người tạo đề xuất mới nộp được", status=403)
    _expire_if_needed(db, row, user)
    if row.stage != "draft":
        raise MotionError(f"Chỉ nộp được đề xuất ở trạng thái nháp (hiện tại: {row.stage})", status=409)
    assert_no_similar_cooldown(db, row.real_estate_id, row.similarity_key or "")
    row.second_deadline = _now() + timedelta(days=SECOND_DAYS)
    _set_stage(db, row, "awaiting_second", user, "submit")
    db.commit()
    db.refresh(row)
    return row


def second_motion(db: Session, row_id: int, user: User) -> GovernanceProposal:
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError("Không tìm thấy đề xuất nghiệp vụ", status=404)
    _expire_if_needed(db, row, user)
    if row.stage != "awaiting_second":
        raise MotionError(f"Đề xuất không đang chờ ủng hộ (hiện tại: {row.stage})", status=409)
    if not user.address:
        raise MotionError("Tài khoản chưa gắn ví", status=400)
    if row.author_user_id == user.id or (row.proposer and row.proposer.lower() == user.address.lower()):
        raise MotionError("Người đề xuất không tự ủng hộ được; cần người nắm token khác", status=403)
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
    if not is_token_holder(ga, user.address):
        raise MotionError("Chỉ người nắm token mới ủng hộ được", status=403)
    exists = (
        db.query(ProposalSecond)
        .filter(ProposalSecond.proposal_row_id == row.id, ProposalSecond.user_id == user.id)
        .one_or_none()
    )
    if exists:
        raise MotionError("Bạn đã ủng hộ đề xuất này rồi", status=409)
    db.add(
        ProposalSecond(
            proposal_row_id=row.id,
            user_id=user.id,
            wallet=_cs(user.address),
        )
    )
    row.seconded_by = _cs(user.address)
    row.seconded_at = _now()
    row.discussion_ends_at = _now() + timedelta(hours=DISCUSSION_HOURS)
    _set_stage(db, row, "discussion", user, "seconded")
    db.commit()
    db.refresh(row)
    return row


def list_comments(db: Session, row_id: int) -> list[ProposalComment]:
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError("Không tìm thấy đề xuất nghiệp vụ", status=404)
    return (
        db.query(ProposalComment)
        .filter(ProposalComment.proposal_row_id == row_id)
        .order_by(ProposalComment.id)
        .all()
    )


def add_comment(db: Session, row_id: int, user: User, body: str) -> ProposalComment:
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError("Không tìm thấy đề xuất nghiệp vụ", status=404)
    if row.stage not in ("discussion", "voting", "awaiting_second", "passed", "rejected", "queued", "executed"):
        raise MotionError("Chỉ bình luận được khi đề xuất đã công khai", status=409)
    text = (body or "").strip()
    if len(text) < 2:
        raise MotionError("Nội dung bình luận quá ngắn")
    if len(text) > 4000:
        raise MotionError("Nội dung bình luận quá dài")
    # Issuer may always reply; holders / author may comment during discussion
    asset = db.get(RealEstate, row.real_estate_id)
    is_issuer = user.role_label == "issuer" and asset and asset.issuer_id == user.id
    if not is_issuer and user.role_label not in ("investor", "issuer", "admin", "compliance", "auditor"):
        raise MotionError("Không có quyền bình luận", status=403)
    c = ProposalComment(proposal_row_id=row.id, author_id=user.id, body=text)
    db.add(c)
    db.flush()
    db.commit()
    db.refresh(c)
    return c


def open_voting(
    db: Session,
    row_id: int,
    user: User,
    *,
    send_tx,
    apply_receipt,
) -> tuple[GovernanceProposal, str | None]:
    """Advance discussion → on-chain proposeTyped. `send_tx` / `apply_receipt` injected for tests."""
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError("Không tìm thấy đề xuất nghiệp vụ", status=404)
    if row.stage != "discussion":
        raise MotionError(f"Chỉ mở bỏ phiếu sau thảo luận (hiện tại: {row.stage})", status=409)
    if row.discussion_ends_at and _now() < row.discussion_ends_at:
        raise MotionError("Chưa hết 48 giờ thảo luận", status=409)
    if row.author_user_id != user.id and user.role_label not in ("admin", "issuer"):
        raise MotionError("Chỉ người tạo đề xuất hoặc Issuer mới mở bỏ phiếu được", status=403)

    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
    payload = _payload(row)
    title = row.description.partition("\n")[0].removeprefix("# ").strip()
    actions = actions_for_template(row.template, payload, title)
    targets, values, calldatas, summary = gov.build_actions(ga, actions)
    description = row.description
    g = gov.governor_of(ga)
    template_id = TEMPLATE_ONCHAIN[row.template]
    pid = int(g.functions.hashProposal(targets, values, calldatas, Web3.keccak(text=description)).call())

    # Drop draft placeholder id so ProposalCreated can insert (or we re-bind below).
    meta = {
        "template": row.template,
        "stage": row.stage,
        "author_user_id": row.author_user_id,
        "seconded_by": row.seconded_by,
        "seconded_at": row.seconded_at,
        "second_deadline": row.second_deadline,
        "discussion_ends_at": row.discussion_ends_at,
        "payload_json": row.payload_json,
        "similarity_key": row.similarity_key,
        "description": row.description,
        "old_id": row.id,
    }
    comments = list(db.query(ProposalComment).filter(ProposalComment.proposal_row_id == row.id).all())
    seconds = list(db.query(ProposalSecond).filter(ProposalSecond.proposal_row_id == row.id).all())

    fn = g.functions.proposeTyped(template_id, targets, values, calldatas, description)
    tx = send_tx(fn)
    apply_receipt(tx)

    new_row = gov._proposal_row(db, ga, pid)
    if new_row is None:
        # Offline / mocked: keep updating the draft row in place.
        row.proposal_id = str(pid)
        row.targets_json = json.dumps([_cs(t) if isinstance(t, str) else t for t in targets])
        row.values_json = json.dumps([str(v) for v in values])
        row.calldatas_json = json.dumps([_hex_calldata(c) for c in calldatas])
        row.actions_json = json.dumps(summary)
        _set_stage(db, row, "voting", user, "open_voting")
        db.commit()
        db.refresh(row)
        return row, tx

    # Re-link comments/seconds from draft onto the on-chain row, then remove draft.
    new_row.template = meta["template"]
    new_row.author_user_id = meta["author_user_id"]
    new_row.seconded_by = meta["seconded_by"]
    new_row.seconded_at = meta["seconded_at"]
    new_row.second_deadline = meta["second_deadline"]
    new_row.discussion_ends_at = meta["discussion_ends_at"]
    new_row.payload_json = meta["payload_json"]
    new_row.similarity_key = meta["similarity_key"]
    new_row.actions_json = json.dumps(summary)
    if not new_row.description:
        new_row.description = meta["description"]
    for c in comments:
        c.proposal_row_id = new_row.id
    for s in seconds:
        s.proposal_row_id = new_row.id
    old_id = meta["old_id"]
    if new_row.id != old_id:
        db.delete(row)
        db.flush()
        _set_stage(db, new_row, "voting", user, "open_voting")
    else:
        _set_stage(db, new_row, "voting", user, "open_voting")
    db.commit()
    db.refresh(new_row)
    return new_row, tx


def _hex_calldata(c: Any) -> str:
    if isinstance(c, (bytes, bytearray)):
        return "0x" + bytes(c).hex()
    text = str(c)
    return text if text.startswith("0x") else "0x" + text


def get_motion(db: Session, row_id: int, actor: User | None = None) -> GovernanceProposal:
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError("Không tìm thấy đề xuất nghiệp vụ", status=404)
    _expire_if_needed(db, row, actor)
    _sync_stage_from_chain(db, row, actor)
    db.commit()
    db.refresh(row)
    return row


def list_motions(db: Session, asset_id: int | None = None, actor: User | None = None) -> list[GovernanceProposal]:
    q = db.query(GovernanceProposal).filter(GovernanceProposal.template.isnot(None))
    if asset_id is not None:
        q = q.filter(GovernanceProposal.real_estate_id == asset_id)
    rows = q.order_by(GovernanceProposal.id.desc()).limit(100).all()
    for r in rows:
        _expire_if_needed(db, r, actor)
        _sync_stage_from_chain(db, r, actor)
    db.commit()
    return rows


def motion_out(db: Session, row: GovernanceProposal, user: User | None = None) -> dict:
    asset = db.get(RealEstate, row.real_estate_id)
    payload = _payload(row)
    title, _, rest = row.description.partition("\n")
    threshold = TEMPLATE_THRESHOLD.get(row.template or "", TEMPLATE_THRESHOLD["major_renovation"])
    issuer_excluded = row.template == "accept_buyback" and (
        # Prefer on-chain flag when proposal is live; otherwise document backend policy.
        True  # issuer votes excluded for issuer-proposed buyback (enforced on-chain when voting)
    )
    # Only mark COI when author is issuer of the asset
    is_issuer_author = False
    if asset and row.author_user_id:
        author = db.get(User, row.author_user_id)
        if author and author.role_label == "issuer" and asset.issuer_id == author.id:
            is_issuer_author = True
    second_left = None
    discussion_left = None
    now = _now()
    if row.stage == "awaiting_second" and row.second_deadline:
        second_left = max(0, int((row.second_deadline - now).total_seconds()))
    if row.stage == "discussion" and row.discussion_ends_at:
        discussion_left = max(0, int((row.discussion_ends_at - now).total_seconds()))
    proposer_user = user_by_address(db, row.proposer) if row.proposer else None
    out = {
        "id": row.id,
        "asset_id": row.real_estate_id,
        "symbol": asset.symbol if asset else "",
        "asset_title": asset.title if asset else "",
        "proposal_id": row.proposal_id,
        "template": row.template,
        "stage": row.stage,
        "title": title.removeprefix("# ").strip(),
        "body": rest.strip(),
        "payload": payload,
        "proposer": row.proposer,
        "proposer_name": proposer_user.display_name if proposer_user else None,
        "author_user_id": row.author_user_id,
        "seconded_by": row.seconded_by,
        "seconded_at": row.seconded_at.isoformat() if row.seconded_at else None,
        "second_deadline": row.second_deadline.isoformat() if row.second_deadline else None,
        "discussion_ends_at": row.discussion_ends_at.isoformat() if row.discussion_ends_at else None,
        "second_seconds_left": second_left,
        "discussion_seconds_left": discussion_left,
        "similarity_key": row.similarity_key,
        "actions": json.loads(row.actions_json or "[]"),
        "threshold": threshold,
        "issuer_votes_excluded": bool(issuer_excluded and is_issuer_author),
        "create_tx": row.create_tx,
        "governor": row.governor_address,
        "on_chain": bool(row.proposal_id and not str(row.proposal_id).startswith("motion:")),
        "state": row.state,
        "for_votes": row.for_votes,
        "against_votes": row.against_votes,
        "abstain_votes": row.abstain_votes,
    }
    if user:
        out["is_author"] = row.author_user_id == user.id
        out["can_second"] = (
            row.stage == "awaiting_second"
            and row.author_user_id != user.id
            and bool(user.address)
            and (row.proposer or "").lower() != (user.address or "").lower()
        )
    return out


def comment_out(db: Session, c: ProposalComment) -> dict:
    author = db.get(User, c.author_id)
    return {
        "id": c.id,
        "proposal_row_id": c.proposal_row_id,
        "author_id": c.author_id,
        "author_name": author.display_name if author else None,
        "author_role": author.role_label if author else None,
        "body": c.body,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }
