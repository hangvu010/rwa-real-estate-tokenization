"""AI valuation + appraiser EIP-712 oracle (docs/dinh-gia-ai-oracle.md).

AI side: POST /valuation/estimate runs the offline ridge model (point estimate, 80% interval,
per-factor contributions, model sha256) and stores the run (ai_valuations).
Appraiser side: a licensed appraiser signs an EIP-712 Appraisal that references that AI run
(numbers + model hash) and a report pinned to IPFS. Lab: the server holds the appraiser keys and
signs as if on their device (POST /valuation/appraisals/sign); a real appraiser signs in a wallet
(POST /valuation/appraisals/prepare -> sign the typed data -> POST /valuation/appraisals/{id}/signature).
Anyone relays the signed batch to ValuationOracle (POST /valuation/assets/{id}/relay).
"""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import parse_positive_int
from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import AiValuation, Appraisal, RealEstate, User, get_db
from app.services import ipfs
from app.services.auth import get_current_user, require_role
from app.services.chain import ChainError, asset_token, get_web3, send_address_tx, send_role_tx, top_up_gas
from app.services.valuation import features as F
from app.services.valuation import oracle as O
from app.services.valuation.model import get_model

router = APIRouter(prefix="/valuation", tags=["valuation"])


def _guard(fn):
    try:
        return fn()
    except O.OracleError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    except F.InputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _asset(asset_id: int, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    return row


def _ai_out(row: AiValuation) -> dict:
    return {
        "id": row.id,
        "asset_id": row.real_estate_id,
        "inputs": json.loads(row.inputs_json),
        "estimate_vnd": row.estimate_vnd,
        "low_vnd": row.low_vnd,
        "high_vnd": row.high_vnd,
        "estimate_usdc": row.estimate_usdc,
        "low_usdc": row.low_usdc,
        "high_usdc": row.high_usdc,
        "vnd_per_usdc": row.vnd_per_usdc,
        "contributions": json.loads(row.contributions_json),
        "model_version": row.model_version,
        "model_hash": row.model_hash,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


def _appraisal_out(row: Appraisal) -> dict:
    return {
        "id": row.id,
        "asset_id": row.real_estate_id,
        "ai_valuation_id": row.ai_valuation_id,
        "appraiser": row.appraiser,
        "appraiser_label": O.lab_label(row.appraiser),
        "value_usdc": row.value_usdc,
        "ai_estimate_usdc": row.ai_estimate_usdc,
        "ai_low_usdc": row.ai_low_usdc,
        "ai_high_usdc": row.ai_high_usdc,
        "outside_ai_range": not (int(row.ai_low_usdc) <= int(row.value_usdc) <= int(row.ai_high_usdc)),
        "model_hash": row.model_hash,
        "report_hash": row.report_hash,
        "report_cid": row.report_cid,
        "issued_at": row.issued_at,
        "valid_until": row.valid_until,
        "nonce": row.nonce,
        "signature": row.signature,
        "note": row.note,
        "status": row.status,
        "relay_tx": row.relay_tx,
        "error": row.error,
    }


# ------------------------------------------------------------------ AI model


@router.get("/model")
def model_card(_: User = Depends(get_current_user)):
    card = get_model().card()
    card["vnd_per_usdc"] = get_settings().valuation_vnd_per_usdc
    return card


class EstimateBody(BaseModel):
    asset_id: int | None = None
    inputs: dict


def _run_estimate(db: Session, user: User | None, body: EstimateBody) -> tuple[AiValuation, dict]:
    model = get_model()
    if body.asset_id is not None:
        _asset(body.asset_id, db)
    pred = _guard(lambda: model.predict(body.inputs))
    rate = int(get_settings().valuation_vnd_per_usdc)
    row = AiValuation(
        real_estate_id=body.asset_id,
        requested_by=user.id if user else None,
        inputs_json=json.dumps(pred["inputs"], ensure_ascii=False),
        estimate_vnd=str(pred["estimate_vnd"]),
        low_vnd=str(pred["low_vnd"]),
        high_vnd=str(pred["high_vnd"]),
        estimate_usdc=str(O.vnd_to_usdc_raw(pred["estimate_vnd"])),
        low_usdc=str(O.vnd_to_usdc_raw(pred["low_vnd"])),
        high_usdc=str(O.vnd_to_usdc_raw(pred["high_vnd"])),
        vnd_per_usdc=rate,
        contributions_json=json.dumps(pred["contributions"], ensure_ascii=False),
        model_version=pred["model_version"],
        model_hash=pred["model_hash"],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, pred


def run_estimate(db: Session, user: User | None, body: EstimateBody) -> AiValuation:
    return _run_estimate(db, user, body)[0]


@router.post("/estimate")
def estimate(
    body: EstimateBody,
    user: User = Depends(require_role("admin", "issuer", "compliance", "appraiser")),
    db: Session = Depends(get_db),
):
    row, pred = _run_estimate(db, user, body)
    return _ai_out(row) | {
        "low90_vnd": str(pred["low90_vnd"]),
        "high90_vnd": str(pred["high90_vnd"]),
        "baseline_vnd": str(pred["baseline_vnd"]),
        "interval": pred["interval"],
    }


# ------------------------------------------------------------------ chain views


def _price_check(asset: RealEstate, price_per_token: int, band: float) -> dict:
    """Compare a per-token price with the latest appraisal (per token = value * 1e18 / totalSupply)."""
    if not O.available():
        return {"level": "none", "message": tr("Hệ thống thẩm định giá chưa khả dụng trên môi trường này.", "Valuation service is not available on this environment.")}
    latest = O.latest(asset.token_address)
    if latest is None or not latest["fresh"]:
        return {
            "level": "warn",
            "message": tr("Tài sản chưa có bản thẩm định còn hiệu lực nên giá chưa được đối chiếu.", "No up-to-date appraisal is available yet to benchmark this price."),
            "appraisal": latest,
        }
    supply = int(asset_token(asset.token_address).functions.totalSupply().call())
    if supply == 0:
        return {
            "level": "warn",
            "message": tr("Token chưa được phát hành nên chưa tính được giá mỗi token.", "Tokens have not been issued yet, so per-token value cannot be calculated."),
            "appraisal": latest,
        }
    per_token = int(latest["value_usdc"]) * 10**18 // supply
    dev = (price_per_token - per_token) / per_token
    out = {"appraisal": latest, "appraised_per_token": str(per_token), "deviation": round(dev, 4), "band": band}
    if latest["flagged"]:
        out |= {
            "level": "warn",
            "message": tr(
                "Bản thẩm định đang được đánh dấu cần xem xét (chênh lệch so với ước tính tham khảo), nên bổ sung thêm một thẩm định viên độc lập.",
                "This appraisal is flagged for review (outside the reference range); an additional independent appraiser is recommended.",
            ),
        }
    elif abs(dev) > band:
        out |= {
            "level": "outside",
            "message": tr(
                f"Giá lệch {dev * 100:+.1f}% so với giá thẩm định mỗi token (ngưỡng cho phép ±{band * 100:.0f}%)",
                f"Price deviates {dev * 100:+.1f}% from appraised value per token (allowed band ±{band * 100:.0f}%)",
            ),
        }
    else:
        out |= {
            "level": "ok",
            "message": tr(
                f"Giá lệch {dev * 100:+.1f}% so với giá thẩm định, nằm trong ngưỡng ±{band * 100:.0f}%.",
                f"Price deviates {dev * 100:+.1f}% from appraised value, within the ±{band * 100:.0f}% band.",
            ),
        }
    return out


@router.get("/assets")
def assets(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id.desc()).all()
    on = O.available()
    out = []
    for r in rows:
        last_ai = db.query(AiValuation).filter(AiValuation.real_estate_id == r.id).order_by(AiValuation.id.desc()).first()
        latest = None
        if on:
            try:
                latest = O.latest(r.token_address)
            except Exception:  # noqa: BLE001
                latest = None
        out.append(
            {
                "asset_id": r.id,
                "symbol": r.symbol,
                "title": r.title,
                "location": r.location,
                "subtype": r.subtype,
                "area_m2": r.area_m2,
                "token_address": r.token_address,
                "issuer_id": r.issuer_id,
                "token_valuation": r.valuation or "",
                "ai": _ai_out(last_ai) if last_ai else None,
                "onchain": latest,
                "pending": db.query(Appraisal).filter(Appraisal.real_estate_id == r.id, Appraisal.status == "pending").count(),
            }
        )
    return out


@router.get("/assets/{asset_id}")
def asset_detail(asset_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    a = _asset(asset_id, db)
    ai_rows = db.query(AiValuation).filter(AiValuation.real_estate_id == a.id).order_by(AiValuation.id.desc()).limit(10).all()
    aps = db.query(Appraisal).filter(Appraisal.real_estate_id == a.id).order_by(Appraisal.id.desc()).limit(30).all()
    out = {
        "asset_id": a.id,
        "symbol": a.symbol,
        "title": a.title,
        "location": a.location,
        "token_address": a.token_address,
        "token_valuation": a.valuation or "",
        "ai_valuations": [_ai_out(r) for r in ai_rows],
        "appraisals": [_appraisal_out(r) for r in aps],
        "oracle": None,
        "onchain": None,
        "history": [],
    }
    if O.available():
        out["oracle"] = O.params()
        out["onchain"] = O.latest(a.token_address)
        out["history"] = O.history(a.token_address)
        out["now"] = O.head_timestamp()
        # The AI numbers inside an appraisal are signed by the appraiser, not by the model: check each
        # against the runs this backend actually stored (audit M-3). A wallet that relays straight to the
        # chain with made-up AI numbers shows up here as ai_verified = false.
        runs = {(r.estimate_usdc, r.low_usdc, r.high_usdc, r.model_hash.lower()) for r in db.query(AiValuation).filter(AiValuation.real_estate_id == a.id).all()}
        model_hash = get_model().model_hash.lower()
        for h in out["history"]:
            for s in h["signed_by"]:
                s["ai_verified"] = (s["ai_estimate_usdc"], s.get("ai_low_usdc"), s.get("ai_high_usdc"), (s.get("model_hash") or "").lower()) in runs
                s["current_model"] = (s.get("model_hash") or "").lower() == model_hash
    return out


@router.get("/assets/{asset_id}/price-check")
def price_check(asset_id: int, price_per_token: str, kind: Literal["sale", "market"] = "sale", db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    a = _asset(asset_id, db)
    s = get_settings()
    band = s.valuation_sale_band if kind == "sale" else s.valuation_market_band
    return _price_check(a, parse_positive_int(price_per_token, "price_per_token"), band)


@router.get("/appraisers")
def appraisers(_: User = Depends(get_current_user)):
    return _guard(lambda: {"oracle": O.params(), "appraisers": O.registry(), "lab": [{"index": x.index, "label": x.label, "address": x.address} for x in O.lab_appraisers()]})


class AddAppraiserBody(BaseModel):
    address: str
    license_id: str = Field(min_length=1, max_length=64)
    license_days: int = Field(default=730, ge=1, le=3650)


@router.post("/appraisers")
def add_appraiser(body: AddAppraiserBody, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    """Admin wallet registers an appraiser — only while it still holds DEFAULT_ADMIN_ROLE on the
    oracle. After the handover this answers 409: use the multisig action add_appraiser (timelocked)."""
    from app.services import governance as gov

    o = _guard(O.oracle)
    if not gov.admin_eoa_holds_admin(o):
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Quyền quản trị thẩm định đã được bàn giao cho ban phê duyệt quản trị. Vui lòng thêm thẩm định viên qua mục Quản trị & Biểu quyết.",
                "Valuation administration has been transferred to governance approval. Please add appraisers via Governance.",
            ),
        )
    addr = Web3.to_checksum_address(body.address)
    until = O.head_timestamp() + body.license_days * 86400
    tx = send_role_tx("admin", admin.id, "valuation:addAppraiser", "ValuationOracle", o.functions.addAppraiser(addr, body.license_id, until), db)
    rcpt = get_web3().eth.get_transaction_receipt(tx)
    return {"tx_hash": tx, "gas_used": int(rcpt["gasUsed"]), "appraiser": addr, **O.license_of(addr)}


# ------------------------------------------------------------------ appraiser signing


class PrepareBody(BaseModel):
    asset_id: int
    ai_valuation_id: int
    value_usdc: str  # raw mUSDC (6 decimals) for the whole property
    valid_days: int = Field(default=90, ge=1, le=1095)
    note: str = Field(default="", max_length=2000)
    appraiser: str | None = None  # address (external wallet flow)
    appraiser_index: int | None = None  # lab key (lab signing flow)


def _prepare(db: Session, body: PrepareBody, appraiser_address: str) -> tuple[Appraisal, dict]:
    o = _guard(O.oracle)
    asset = _asset(body.asset_id, db)
    ai = db.get(AiValuation, body.ai_valuation_id)
    if ai is None or ai.real_estate_id != asset.id:
        raise HTTPException(
            status_code=404,
            detail=tr("Không tìm thấy kết quả ước tính giá AI của tài sản này. Vui lòng chạy ước tính giá trước.", "No AI valuation estimate found for this property. Please run an estimate first."),
        )
    if ai.model_hash != get_model().model_hash:
        raise HTTPException(
            status_code=409,
            detail=tr("Kết quả ước tính AI này thuộc phiên bản cũ. Vui lòng chạy ước tính lại.", "This AI estimate used an older model version. Please run a new estimate."),
        )
    value = parse_positive_int(body.value_usdc, "value_usdc")
    lic = O.license_of(appraiser_address)
    if not lic["active"]:
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Ví này không phải thẩm định viên đang hoạt động (chưa đăng ký, bị đình chỉ hoặc chứng chỉ đã hết hạn).",
                "This wallet is not an active licensed appraiser (unregistered, suspended, or license expired).",
            ),
        )
    params = O.params()
    now = O.head_timestamp()
    valid_until = now + body.valid_days * 86400
    if valid_until - now > params["max_validity_seconds"]:
        max_days = params["max_validity_seconds"] // 86400
        raise HTTPException(
            status_code=400,
            detail=tr(f"Thời hạn hiệu lực tối đa là {max_days} ngày.", f"Maximum validity period is {max_days} days."),
        )
    latest = O.latest(asset.token_address)
    if latest and now <= latest["issued_at"]:
        raise HTTPException(
            status_code=409,
            detail=tr("Vừa có bản thẩm định được ghi nhận. Vui lòng đợi vài giây rồi ký lại.", "An appraisal was just recorded. Please wait a moment and try again."),
        )
    report = {
        "type": "rwa-appraisal-report/v1",
        "asset": {"id": asset.id, "symbol": asset.symbol, "title": asset.title, "location": asset.location, "token": asset.token_address},
        "appraiser": appraiser_address,
        "license_id": lic["license_id"],
        "value_usdc": str(value),
        "ai_reference": _ai_out(ai),
        "note": body.note,
        "issued_at": now,
        "valid_until": valid_until,
    }
    raw, report_hash = O.report_bytes(report)
    cid = ""
    try:
        cid = ipfs.add_bytes(raw, f"appraisal-{asset.symbol}-{now}.json")
    except Exception:  # noqa: BLE001  (IPFS down: the hash still binds the report content)
        cid = ""
    row = Appraisal(
        real_estate_id=asset.id,
        ai_valuation_id=ai.id,
        oracle_address=o.address,
        asset_address=Web3.to_checksum_address(asset.token_address),
        appraiser=Web3.to_checksum_address(appraiser_address),
        value_usdc=str(value),
        ai_estimate_usdc=ai.estimate_usdc,
        ai_low_usdc=ai.low_usdc,
        ai_high_usdc=ai.high_usdc,
        model_hash=ai.model_hash,
        report_hash=report_hash,
        report_cid=cid,
        issued_at=now,
        valid_until=valid_until,
        nonce=str(O.new_nonce()),
        signature="",
        note=body.note,
        status="draft",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, O.typed_data(O.message(row), o.address)


def _attach_signature(db: Session, row: Appraisal, signature: str) -> Appraisal:
    td = O.typed_data(O.message(row), row.oracle_address)
    try:
        signer = O.recover(td, signature)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=tr("Chữ ký xác nhận số không hợp lệ.", "Invalid digital signature."),
        ) from exc
    if signer.lower() != row.appraiser.lower():
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Chữ ký thuộc ví {signer}, không khớp với ví thẩm định viên {row.appraiser}.",
                f"Signature belongs to wallet {signer}, expected appraiser wallet {row.appraiser}.",
            ),
        )
    s = int(signature[66:130], 16) if len(signature) == 132 else None
    if s is None or s > 0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0:
        raise HTTPException(
            status_code=400,
            detail=tr("Chữ ký xác nhận số không đúng định dạng. Vui lòng ký lại.", "Invalid digital signature format. Please sign again."),
        )
    row.signature = signature
    row.status = "pending"
    db.commit()
    db.refresh(row)
    return row


@router.post("/appraisals/prepare")
def prepare(
    body: PrepareBody,
    db: Session = Depends(get_db),
    _: User = Depends(require_role("admin", "issuer", "compliance", "appraiser")),
):
    """External wallet flow: returns the EIP-712 typed data to sign (eth_signTypedData_v4 / cast wallet sign --data)."""
    if not body.appraiser:
        raise HTTPException(status_code=400, detail=tr("Vui lòng cung cấp địa chỉ ví thẩm định viên.", "Appraiser wallet address is required."))
    row, td = _prepare(db, body, Web3.to_checksum_address(body.appraiser))
    return {"appraisal": _appraisal_out(row), "typed_data": O.typed_data_json(td), "digest": O.digest(td)}


class SignatureBody(BaseModel):
    signature: str = Field(pattern=r"^0x[0-9a-fA-F]+$")


@router.post("/appraisals/{appraisal_id}/signature")
def attach_signature(
    appraisal_id: int,
    body: SignatureBody,
    db: Session = Depends(get_db),
    _: User = Depends(require_role("admin", "issuer", "compliance", "appraiser")),
):
    row = db.get(Appraisal, appraisal_id)
    if row is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy bản thẩm định.", "Appraisal not found."))
    if row.status != "draft":
        raise HTTPException(status_code=409, detail=tr("Bản thẩm định này đã có chữ ký.", "This appraisal has already been signed."))
    return _appraisal_out(_attach_signature(db, row, body.signature))


@router.post("/appraisals/sign")
def lab_sign(body: PrepareBody, db: Session = Depends(get_db), _: User = Depends(require_role("admin", "issuer", "compliance", "appraiser"))):
    """Lab flow: the server signs with the appraiser's lab key, as the appraiser's own wallet would."""
    labs = O.lab_appraisers()
    if body.appraiser_index is None or not (0 <= body.appraiser_index < len(labs)):
        raise HTTPException(status_code=400, detail=tr("Vui lòng chọn thẩm định viên thử nghiệm hợp lệ.", "Please select a valid demo appraiser."))
    lab = labs[body.appraiser_index]
    row, td = _prepare(db, body, lab.address)
    row = _attach_signature(db, row, O.sign(td, lab.key))
    return {"appraisal": _appraisal_out(row), "typed_data": O.typed_data_json(td), "digest": O.digest(td)}


# ------------------------------------------------------------------ relay + token sync


class RelayBody(BaseModel):
    appraisal_ids: list[int] | None = None


@router.post("/assets/{asset_id}/relay")
def relay(
    asset_id: int,
    body: RelayBody | None = None,
    user: User = Depends(require_role("admin", "issuer", "compliance", "appraiser", "investor")),
    db: Session = Depends(get_db),
):
    """Submit signed appraisals (newest per appraiser) to ValuationOracle. Anyone may relay."""
    o = _guard(O.oracle)
    asset = _asset(asset_id, db)
    q = db.query(Appraisal).filter(Appraisal.real_estate_id == asset.id, Appraisal.status == "pending", Appraisal.oracle_address == o.address)
    if body and body.appraisal_ids:
        q = q.filter(Appraisal.id.in_(body.appraisal_ids))
    rows = q.order_by(Appraisal.id.desc()).all()
    now = O.head_timestamp()
    picked: dict[str, Appraisal] = {}
    for r in rows:
        if r.valid_until < now:
            r.status, r.error = "rejected", "Hết hạn trước khi được nộp"
            continue
        picked.setdefault(r.appraiser.lower(), r)
    db.commit()
    if not picked:
        raise HTTPException(status_code=409, detail=tr("Không có bản thẩm định đã ký nào đang chờ gửi.", "There are no signed appraisals ready to submit."))
    batch = sorted(picked.values(), key=lambda r: int(r.appraiser, 16))
    params = O.params()
    if len(batch) < params["min_appraisers"]:
        raise HTTPException(
            status_code=409,
            detail=tr(
                f"Cần ít nhất {params['min_appraisers']} thẩm định viên độc lập, hiện mới có {len(batch)}.",
                f"At least {params['min_appraisers']} independent appraisers are required ({len(batch)} signed so far).",
            ),
        )
    tuples = [tuple(O.message(r).values()) for r in batch]
    sigs = [bytes.fromhex(r.signature.removeprefix("0x")) for r in batch]
    # Lab only: a relayer wallet (e.g. the appraiser) with no ETH cannot pay gas; top it up first.
    try:
        top_up_gas(user.address)
    except Exception:  # noqa: BLE001 - best effort; the relay itself reports a failure
        pass
    try:
        tx = send_address_tx(user.address, user.role_label, user.id, "valuation:submitAppraisals", "ValuationOracle", o.functions.submitAppraisals(tuples, sigs), db)
    except ChainError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:  # account without a lab key
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rcpt = get_web3().eth.get_transaction_receipt(tx)
    for r in batch:
        r.status, r.relay_tx, r.relayed_by, r.error = "recorded", tx, user.id, None
    db.commit()
    return {"tx_hash": tx, "gas_used": int(rcpt["gasUsed"]), "appraisers": len(batch), "onchain": O.latest(asset.token_address)}


@router.post("/assets/{asset_id}/sync-token")
def sync_token(asset_id: int, issuer: User = Depends(require_role("issuer")), db: Session = Depends(get_db)):
    """Issuer copies the latest fresh, unflagged appraisal into AssetToken.valuation (shown everywhere,
    used by the AML price-deviation rule) instead of typing a self-declared number."""
    from app.api.assets import _set_valuation_onchain

    asset = _asset(asset_id, db)
    if asset.issuer_id != issuer.id:
        raise HTTPException(
            status_code=403,
            detail=tr("Chỉ đơn vị phát hành của tài sản mới được cập nhật giá thẩm định.", "Only the property issuer can sync the appraised valuation."),
        )
    latest = _guard(lambda: O.latest(asset.token_address))
    if latest is None or not latest["fresh"]:
        raise HTTPException(status_code=409, detail=tr("Tài sản chưa có bản thẩm định còn hiệu lực.", "No up-to-date appraisal is available yet."))
    if latest["flagged"]:
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Bản thẩm định đang bị gắn cờ xem xét. Cần bổ sung thêm một thẩm định viên độc lập trước.",
                "This appraisal is flagged for review and requires an additional independent appraiser first.",
            ),
        )
    tx = _set_valuation_onchain(asset, int(latest["value_usdc"]), issuer, db)
    db.commit()
    return {"tx_hash": tx, "valuation": latest["value_usdc"]}

