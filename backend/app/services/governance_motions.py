"""P2-07: business governance motions (templates, second, discussion, open voting)."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session
from web3 import Web3

from app.core.config import get_settings
from app.core.i18n import tr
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
from app.services.chain import asset_token, get_web3
from app.services.notify import user_by_address

TEMPLATES = (
    "sell_asset",
    "major_renovation",
    "change_manager",
    "change_rent",
    "accept_buyback",
    "new_issuance",
    # After sell_asset put the property ForSale and the sale contract is signed: holders confirm the
    # completed sale -> PropertyRecord Sold, the precondition of RedemptionVault.openLiquidation.
    "confirm_sale",
)

TEMPLATE_ONCHAIN = {
    "sell_asset": 1,
    "major_renovation": 2,
    "change_manager": 3,
    "change_rent": 4,
    "accept_buyback": 5,
    "new_issuance": 6,
    # No contract change: proposeTyped accepts TEMPLATE_OTHER (0). Completing a sale is recorded as a
    # sale-family decision but keeps the simple-majority rule (> 50%), matching the open design note
    # in docs/quan-tri-timelock-multisig.md (finding 7) that set_status(Sold) uses simple majority.
    "confirm_sale": 0,
}

TEMPLATE_THRESHOLD = {
    "sell_asset": {"rule": "supermajority_2_3", "label_vi": "Cần ≥ 66,7%", "label_en": "Requires ≥ 66.7%"},
    "major_renovation": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "change_manager": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "change_rent": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "accept_buyback": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "new_issuance": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
    "confirm_sale": {"rule": "simple_majority", "label_vi": "Cần > 50%", "label_en": "Requires > 50%"},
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
    """Return current UTC time; in Anvil lab mode follow chain time when ahead via lab_advance."""
    s = get_settings()
    if s.lab_mode and s.chain == "anvil":
        try:
            ts = max(int(get_web3().eth.get_block("latest")["timestamp"]), int(time.time()))
            return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)
        except Exception:  # noqa: BLE001
            pass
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
    elif template == "confirm_sale":
        obj = "sold"
    else:
        obj = "other"
    return f"{asset_id}:{template}:{obj}"[:160]


def assert_no_similar_cooldown(db: Session, asset_id: int, key: str, now: datetime | None = None) -> None:
    now = now or _now()
    since = now - timedelta(days=SIMILAR_COOLDOWN_DAYS)
    # Lazy-sync only live peers (not terminal rejected/expired — those must keep their updated_at).
    peers = (
        db.query(GovernanceProposal)
        .filter(
            GovernanceProposal.real_estate_id == asset_id,
            GovernanceProposal.similarity_key == key,
            GovernanceProposal.stage.in_(("awaiting_second", "discussion", "voting")),
        )
        .all()
    )
    staged = False
    for peer in peers:
        prev = peer.stage
        _expire_if_needed(db, peer, None)
        _sync_stage_from_chain(db, peer, None)
        if peer.stage != prev:
            staged = True
    db.flush()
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
        # Persist lazy expire/defeat before refusing — otherwise the HTTP 409 path rolls back.
        if staged:
            db.commit()
        raise MotionError(
            tr(
                "Đề xuất tương tự đã bị bác bỏ hoặc hết hạn trong vòng 90 ngày gần đây.",
                "A similar proposal was rejected or expired within the last 90 days.",
            ),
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
    raise MotionError(
        tr(
            "Chỉ nhà đầu tư nắm giữ token của tài sản hoặc Nhà phát hành mới được tạo đề xuất.",
            "Only token holders of this asset or its Issuer can create proposals.",
        ),
        status=403,
    )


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
    """Map on-chain Governor state onto motion stage after voting opens.

    Terminal stages (rejected / expired / executed) are not re-synced so `updated_at`
    stays as the cooldown clock (90-day similar-proposal window).
    """
    if not row.stage or row.stage not in ("voting", "passed", "queued"):
        return
    if not gov.is_chain_proposal_id(row.proposal_id):
        return
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one_or_none()
    if ga is None:
        return
    try:
        g = gov.governor_of(ga)
        pid = int(row.proposal_id)
        state = gov.STATES[int(g.functions.state(pid).call())]
        against, for_, abstain = (int(x) for x in g.functions.proposalVotes(pid).call())
    except Exception:  # noqa: BLE001
        return
    # Refresh tallies without bumping updated_at (cooldown uses that timestamp).
    row.state = state
    row.for_votes, row.against_votes, row.abstain_votes = str(for_), str(against), str(abstain)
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
    if template == "confirm_sale":
        actions = [{"type": "set_status", "status": "Sold", "note": note or "Xác nhận đã bán xong"}]
        doc = payload.get("document_hash")
        if doc:
            actions.append({"type": "record_decision", "document_hash": doc, "note": note or "Hợp đồng mua bán"})
        return actions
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
            raise MotionError(tr("Vui lòng cung cấp địa chỉ ví của đơn vị quản lý mới.", "Please provide the new property manager wallet address."))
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
                "note": note or f"Chấp nhận mua lại @ {payload.get('buyback_price_raw')}",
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
                "note": f"{detail} (ghi nhận nghị quyết)",
            }
        ]
    raise MotionError(tr(f"Mẫu đề xuất không được hỗ trợ: {template}", f"Unsupported proposal template: {template}"))


def _decision_hash(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def _normalize_payload(template: str, payload: dict) -> None:
    """Checksum addresses / reject junk before the motion is stored."""
    for key in ("manager", "recipient"):
        raw = payload.get(key)
        if not raw:
            continue
        text = str(raw).strip()
        if not Web3.is_address(text):
            raise MotionError(tr(f"Địa chỉ ví không hợp lệ ({key}).", f"Invalid wallet address ({key})."))
        payload[key] = _cs(text)
    if template == "change_manager" and not payload.get("manager"):
        raise MotionError(tr("Vui lòng cung cấp địa chỉ ví của đơn vị quản lý mới.", "Please provide the new property manager wallet address."))
    for key in ("budget_raw", "quote_raw", "new_rent_raw", "buyback_price_raw", "additional_supply"):
        raw = payload.get(key)
        if raw is None or raw == "":
            continue
        text = str(raw).strip()
        if not text.isdigit():
            raise MotionError(tr(f"Giá trị số không hợp lệ ({key}).", f"Invalid numeric value ({key})."))
        payload[key] = text
    doc = payload.get("document_hash")
    if doc:
        raw = str(doc).removeprefix("0x")
        if len(raw) != 64 or any(c not in "0123456789abcdefABCDEF" for c in raw):
            raise MotionError(
                tr("Mã kiểm tra tài liệu phải gồm đúng 64 ký tự hex.", "Document checksum must be 64 hex characters.")
            )
        payload["document_hash"] = raw


def property_status_of(ga: GovernanceAsset) -> str | None:
    try:
        record = gov.at("PropertyRecord", ga.record_address)
        return gov.PROPERTY_STATUS[int(record.functions.status().call())]
    except Exception:  # noqa: BLE001
        return None


def assert_confirm_sale_allowed(ga: GovernanceAsset) -> None:
    """confirm_sale only makes sense once the holders voted to sell (PropertyRecord ForSale)."""
    status = property_status_of(ga)
    if status is not None and status != "ForSale":
        raise MotionError(
            tr(
                f"Chỉ xác nhận đã bán khi tài sản đang ở trạng thái Đang rao bán (hiện tại: {gov.PROPERTY_STATUS_VI.get(status, status)}). Vui lòng thông qua và thực thi đề xuất Bán tài sản trước.",
                f"Sale confirmation is only allowed when the property is For Sale (current status: {gov.PROPERTY_STATUS_EN.get(status, status)}). Please pass and execute a Sell Asset proposal first.",
            ),
            status=409,
            code="property_not_for_sale",
        )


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
        raise MotionError(tr("Mẫu đề xuất không hợp lệ.", "Invalid proposal template."))
    if not title or len(title.strip()) < 4:
        raise MotionError(tr("Tiêu đề đề xuất quá ngắn.", "Proposal title is too short."))
    asset = db.get(RealEstate, asset_id)
    if not asset or not asset.token_address:
        raise MotionError(tr("Không tìm thấy tài sản hoặc token.", "Asset or token not found."), status=404)
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.real_estate_id == asset_id).one_or_none()
    if ga is None:
        raise MotionError(
            tr(
                'Tài sản này chưa bật biểu quyết. Nhà phát hành cần bấm "Bật biểu quyết" trước.',
                'Governance voting is not enabled for this asset yet. The Issuer must enable it first.',
            ),
            status=409,
        )
    if not user.address:
        raise MotionError(tr("Tài khoản chưa liên kết ví.", "Your account does not have a linked wallet."), status=400)
    _require_proposer(db, ga, asset, user)
    payload = dict(payload or {})
    _normalize_payload(template, payload)
    # Validate template fields early (before second/discussion), not only at open_voting.
    actions_for_template(template, payload, title.strip())
    if template == "confirm_sale":
        assert_confirm_sale_allowed(ga)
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
        raise MotionError(tr("Không tìm thấy đề xuất.", "Proposal not found."), status=404)
    if row.author_user_id != user.id and user.role_label not in ("admin",):
        raise MotionError(tr("Chỉ người tạo đề xuất mới có thể gửi duyệt.", "Only the proposal author can submit it."), status=403)
    _expire_if_needed(db, row, user)
    if row.stage != "draft":
        raise MotionError(
            tr(
                f"Chỉ có thể gửi đề xuất ở trạng thái nháp (hiện tại: {row.stage}).",
                f"Only draft proposals can be submitted (current stage: {row.stage}).",
            ),
            status=409,
        )
    assert_no_similar_cooldown(db, row.real_estate_id, row.similarity_key or "")
    row.second_deadline = _now() + timedelta(days=SECOND_DAYS)
    _set_stage(db, row, "awaiting_second", user, "submit")
    db.commit()
    db.refresh(row)
    return row


def second_motion(db: Session, row_id: int, user: User) -> GovernanceProposal:
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError(tr("Không tìm thấy đề xuất.", "Proposal not found."), status=404)
    _expire_if_needed(db, row, user)
    if row.stage != "awaiting_second":
        raise MotionError(
            tr(
                f"Đề xuất không ở giai đoạn chờ ủng hộ (hiện tại: {row.stage}).",
                f"Proposal is not awaiting a second (current stage: {row.stage}).",
            ),
            status=409,
        )
    if not user.address:
        raise MotionError(tr("Tài khoản chưa liên kết ví.", "Your account does not have a linked wallet."), status=400)
    if row.author_user_id == user.id or (row.proposer and row.proposer.lower() == user.address.lower()):
        raise MotionError(
            tr(
                "Người tạo đề xuất không thể tự ủng hộ; cần một nhà đầu tư nắm giữ token khác xác nhận.",
                "The proposal author cannot second their own proposal; another token holder must second it.",
            ),
            status=403,
        )
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
    if not is_token_holder(ga, user.address):
        raise MotionError(
            tr("Chỉ nhà đầu tư nắm giữ token mới có thể ủng hộ đề xuất.", "Only token holders can second this proposal."),
            status=403,
        )
    exists = (
        db.query(ProposalSecond)
        .filter(ProposalSecond.proposal_row_id == row.id, ProposalSecond.user_id == user.id)
        .one_or_none()
    )
    if exists:
        raise MotionError(tr("Bạn đã ủng hộ đề xuất này rồi.", "You have already seconded this proposal."), status=409)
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
        raise MotionError(tr("Không tìm thấy đề xuất.", "Proposal not found."), status=404)
    return (
        db.query(ProposalComment)
        .filter(ProposalComment.proposal_row_id == row_id)
        .order_by(ProposalComment.id)
        .all()
    )


def add_comment(db: Session, row_id: int, user: User, body: str) -> ProposalComment:
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError(tr("Không tìm thấy đề xuất.", "Proposal not found."), status=404)
    if row.stage in ("draft", "expired") or not row.stage:
        raise MotionError(
            tr("Chỉ có thể bình luận khi đề xuất đã được công khai.", "Comments are only allowed on published proposals."),
            status=409,
        )
    text = (body or "").strip()
    if len(text) < 2:
        raise MotionError(tr("Nội dung bình luận quá ngắn.", "Comment is too short."))
    if len(text) > 4000:
        raise MotionError(tr("Nội dung bình luận quá dài.", "Comment is too long."))
    # Roles aligned with POST /motions/{id}/comments router.
    if user.role_label not in ("investor", "issuer", "admin", "compliance"):
        raise MotionError(tr("Bạn không có quyền bình luận.", "You do not have permission to comment."), status=403)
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
    """Advance discussion → on-chain proposeTyped. Keep the same row id (no delete).

    Only the author may send `proposeTyped` so the on-chain proposer matches the motion author.
    """
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError(tr("Không tìm thấy đề xuất.", "Proposal not found."), status=404)
    if row.stage != "discussion":
        raise MotionError(
            tr(
                f"Chỉ có thể mở bỏ phiếu sau giai đoạn thảo luận (hiện tại: {row.stage}).",
                f"Voting can only be opened after the discussion period (current stage: {row.stage}).",
            ),
            status=409,
        )
    if row.discussion_ends_at and _now() < row.discussion_ends_at:
        raise MotionError(
            tr("Chưa hết 48 giờ thảo luận.", "The 48-hour discussion period has not ended yet."),
            status=409,
        )
    if not user.address:
        raise MotionError(tr("Tài khoản chưa liên kết ví.", "Your account does not have a linked wallet."), status=400)
    if row.author_user_id != user.id:
        raise MotionError(
            tr(
                "Chỉ người tạo đề xuất mới có thể mở bỏ phiếu.",
                "Only the proposal author can open voting.",
            ),
            status=403,
        )

    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
    if row.template == "confirm_sale":
        assert_confirm_sale_allowed(ga)
    payload = _payload(row)
    title = row.description.partition("\n")[0].removeprefix("# ").strip()
    actions = actions_for_template(row.template, payload, title)
    targets, values, calldatas, summary = gov.build_actions(ga, actions)
    description = row.description
    g = gov.governor_of(ga)
    template_id = TEMPLATE_ONCHAIN[row.template]
    pid = int(g.functions.hashProposal(targets, values, calldatas, Web3.keccak(text=description)).call())

    fn = g.functions.proposeTyped(template_id, targets, values, calldatas, description)
    # Send first — only bind on-chain id after the tx succeeds so a revert cannot orphan the row.
    tx = send_tx(fn)

    row.proposal_id = str(pid)
    row.targets_json = json.dumps([_cs(t) if isinstance(t, str) else t for t in targets])
    row.values_json = json.dumps([str(v) for v in values])
    row.calldatas_json = json.dumps([_hex_calldata(c) for c in calldatas])
    row.actions_json = json.dumps(summary)
    db.flush()
    apply_receipt(tx)

    db.refresh(row)
    _set_stage(db, row, "voting", user, "open_voting")
    db.commit()
    db.refresh(row)
    return row, tx


def _hex_calldata(c: Any) -> str:
    if isinstance(c, (bytes, bytearray)):
        return "0x" + bytes(c).hex()
    text = str(c)
    return text if text.startswith("0x") else "0x" + text


def get_motion(db: Session, row_id: int, actor: User | None = None) -> GovernanceProposal:
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise MotionError(tr("Không tìm thấy đề xuất.", "Proposal not found."), status=404)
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
    on_chain = gov.is_chain_proposal_id(row.proposal_id)
    # All ACCEPT_BUYBACK proposals exclude ISSUER_ROLE votes on-chain.
    issuer_excluded = row.template == "accept_buyback"
    if on_chain and issuer_excluded:
        ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one_or_none()
        if ga is not None:
            try:
                g = gov.governor_of(ga)
                issuer_excluded = bool(g.functions.proposalIssuerVoteExcluded(int(row.proposal_id)).call())
            except Exception:  # noqa: BLE001
                pass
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
        "issuer_votes_excluded": bool(issuer_excluded),
        **_preconditions(db, row),
        "create_tx": row.create_tx,
        "governor": row.governor_address,
        "on_chain": on_chain,
        "state": row.state,
        "for_votes": row.for_votes,
        "against_votes": row.against_votes,
        "abstain_votes": row.abstain_votes,
    }
    if user:
        out["is_author"] = row.author_user_id == user.id
        out["can_open_voting"] = (
            row.stage == "discussion" and row.author_user_id == user.id and discussion_left == 0
        )
        can_second = False
        if (
            row.stage == "awaiting_second"
            and row.author_user_id != user.id
            and bool(user.address)
            and (row.proposer or "").lower() != (user.address or "").lower()
        ):
            ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one_or_none()
            can_second = bool(ga and is_token_holder(ga, user.address))
        out["can_second"] = can_second
    return out


def _preconditions(db: Session, row: GovernanceProposal) -> dict:
    """Surface business preconditions before voting/executing, instead of a cryptic execute revert."""
    out: dict = {}
    if row.template not in ("sell_asset", "confirm_sale"):
        return out
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one_or_none()
    if ga is None:
        return out
    out["property_status"] = property_status_of(ga)
    if row.template == "sell_asset":
        out["sale_appraisal"] = gov.sale_appraisal_status(ga.token_address)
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
