"""Idempotent 1-click demo scenario seeder for local lab showcases.

Populates 3 realistic properties (all authentic on-chain + IPFS + DB records so
/system/sync-status remains SYNCED with zero drift):
  1. LMR (Landmark Riverside Penthouse, apartment): issued, dual-signed deed,
     active Primary Sale, Investor A purchase, 1 active Marketplace listing,
     and 1 completed USDC Dividend payout.
  2. TTM (Lo Dat Thuong Mai Thu Thiem, land): issued, dual-signed deed,
     active Primary Sale, Investor B (foreign) purchase, 1 off-valuation
     Marketplace trade + AML scan producing a genuine flagged AML alert.
  3. VHR (Biet Thu Vinhomes Riverside, house): saved as a Draft with a draft
     .docx legal deed ready for live Issue & Sign demos.
"""

from __future__ import annotations

import threading
from fastapi import HTTPException
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.assets import CreateAsset, MintBody, create_asset, create_draft, generate_deed, mint_tokens
from app.api.dividends import DistributeBody, distribute
from app.api.kyc import whitelist_lab_wallet
from app.api.market import BuyBody, ListBody, buy_listing, create_listing
from app.api.sales import BuySaleBody, OpenSaleBody, buy_sale, open_sale
from app.api.signatures import AckBody, SignBody, acknowledge_purchase, sign_document
from app.api.usdc import FaucetBody, faucet
from app.models.db import AmlAlert, DividendDistribution, MarketListing, PrimarySaleRow, RealEstate, User
from app.services.aml.pipeline import index_and_score
from app.services.chain import contract, get_web3
from app.services.ipfs import is_up

TOKEN = 10**18
USDC = 10**6

# Prevent concurrent double-clicks from racing on nonce / duplicate assets.
_SEED_LOCK = threading.Lock()


def _user_by_username(db: Session, username: str) -> User:
    u = db.query(User).filter(User.username == username).first()
    if not u:
        raise HTTPException(
            status_code=400,
            detail=f"Chưa khởi tạo tài khoản dùng thử ({username}). Hãy chạy seed trước.",
        )
    return u


def _ensure_usdc(user: User, min_whole: int, db: Session) -> None:
    usdc = contract("MockUSDC")
    bal = int(usdc.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
    target = min_whole * USDC
    if bal < target:
        faucet(FaucetBody(amount=str(target - bal)), user=user, db=db)


def _find_by_symbol(db: Session, symbol: str) -> RealEstate | None:
    return db.query(RealEstate).filter(RealEstate.symbol == symbol).order_by(RealEstate.id.asc()).first()


def seed_demo_scenario(db: Session) -> dict:
    """Create the 3-property showcase idempotently. Safe to click repeatedly."""
    if not _SEED_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Đang khởi tạo dữ liệu mẫu, vui lòng chờ vài giây…")
    try:
        return _run_seed(db)
    finally:
        _SEED_LOCK.release()


def _run_seed(db: Session) -> dict:
    try:
        if not get_web3().is_connected():
            raise HTTPException(status_code=503, detail="Hệ thống sổ cái đang tạm gián đoạn kết nối.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Không kết nối được node blockchain: {exc}") from exc

    if not is_up():
        raise HTTPException(
            status_code=503,
            detail="Kho lưu trữ hồ sơ pháp lý tạm thời chưa kết nối được. Vui lòng thử lại sau.",
        )

    issuer = _user_by_username(db, "issuer")
    compliance = _user_by_username(db, "compliance")
    investor_a = _user_by_username(db, "investorA")
    investor_b = _user_by_username(db, "investorB")

    created: list[str] = []

    # 1. KYC whitelist: Issuer (VN), Investor A (VN), Investor B (Foreign -> demonstrates 30% cap)
    whitelist_lab_wallet(issuer.id, foreign=False, reviewer=compliance, db=db)
    whitelist_lab_wallet(investor_a.id, foreign=False, reviewer=compliance, db=db)
    whitelist_lab_wallet(investor_b.id, foreign=True, reviewer=compliance, db=db)

    # 2. Ensure comfortable test USD balances for live demos
    _ensure_usdc(issuer, 25_000, db)
    _ensure_usdc(investor_a, 100_000, db)
    _ensure_usdc(investor_b, 100_000, db)

    # 3. Property 1: LMR — Luxury Apartment (Issued + Sale + Listing + Dividend)
    lmr = _find_by_symbol(db, "LMR")
    if lmr is None:
        res = create_asset(
            CreateAsset(
                title="Landmark Riverside Penthouse",
                subtype="apartment",
                location="208 Nguyễn Hữu Cảnh, Bình Thạnh, TP.HCM",
                description="Căn hộ penthouse hai tầng hướng sông Sài Gòn, hoàn thiện nội thất cao cấp và cho thuê ổn định dài hạn.",
                symbol="LMR",
                area_m2=245.0,
                legal_status="Sổ hồng riêng, đã thẩm định pháp lý",
                valuation=str(2_500_000 * USDC),
                cover_image="/properties/apartment.jpg",
            ),
            issuer=issuer,
            db=db,
        )
        lmr = db.get(RealEstate, res["id"])
        assert lmr is not None
        mint_tokens(lmr.id, MintBody(to=issuer.address, amount=str(10_000 * TOKEN)), issuer=issuer, db=db)
        deed = generate_deed(lmr.id, issuer=issuer, db=db)["document"]
        sign_document(lmr.id, deed["cid"], SignBody(purpose="issuer_attest"), user=issuer, db=db)
        sign_document(lmr.id, deed["cid"], SignBody(purpose="compliance_review"), user=compliance, db=db)
        open_sale(
            OpenSaleBody(asset_id=lmr.id, amount=str(5_000 * TOKEN), price_per_token=str(250 * USDC)),
            issuer=issuer,
            db=db,
        )
        # Investor A buys 120 LMR ($30,000) in Primary Sale
        acknowledge_purchase(lmr.id, AckBody(amount=str(120 * TOKEN)), user=investor_a, db=db)
        buy_sale(lmr.id, BuySaleBody(amount=str(120 * TOKEN)), user=investor_a, db=db)
        # Investor A lists 30 LMR at $265 on Secondary Marketplace (stays active for demo!)
        create_listing(
            ListBody(asset_id=lmr.id, amount=str(30 * TOKEN), price_per_token=str(265 * USDC)),
            user=investor_a,
            db=db,
        )
        # Issuer distributes $5,000 Q4/2026 rental dividend to eligible holders
        distribute(
            DistributeBody(
                asset_id=lmr.id,
                total_amount=str(5_000 * USDC),
                period_label="Quý 4/2026",
                notes="Chi trả lợi tức cho thuê căn hộ quý 4/2026",
            ),
            issuer=issuer,
            db=db,
        )
        created.append("LMR")

    # 4. Property 2: TTM — Commercial Land Plot (Issued + Sale + Foreign Buy + Flagged AML Alert)
    ttm = _find_by_symbol(db, "TTM")
    if ttm is None:
        res = create_asset(
            CreateAsset(
                title="Lô Đất Thương Mại Thủ Thiêm",
                subtype="land",
                location="Đại lộ Vòng Cung, Khu đô thị Thủ Thiêm, TP. Thủ Đức",
                description="Quỹ đất quy hoạch thương mại dịch vụ mặt tiền đại lộ trung tâm, kết nối trực tiếp Quận 1.",
                symbol="TTM",
                area_m2=480.0,
                legal_status="Giấy CN QSDĐ đất thương mại dịch vụ",
                valuation=str(1_800_000 * USDC),
                cover_image="/properties/land.jpg",
            ),
            issuer=issuer,
            db=db,
        )
        ttm = db.get(RealEstate, res["id"])
        assert ttm is not None
        mint_tokens(ttm.id, MintBody(to=issuer.address, amount=str(10_000 * TOKEN)), issuer=issuer, db=db)
        deed = generate_deed(ttm.id, issuer=issuer, db=db)["document"]
        sign_document(ttm.id, deed["cid"], SignBody(purpose="issuer_attest"), user=issuer, db=db)
        sign_document(ttm.id, deed["cid"], SignBody(purpose="compliance_review"), user=compliance, db=db)
        open_sale(
            OpenSaleBody(asset_id=ttm.id, amount=str(5_000 * TOKEN), price_per_token=str(180 * USDC)),
            issuer=issuer,
            db=db,
        )
        # Investor B (foreign) buys 200 TTM ($36,000 -> populates Foreign Ownership meter)
        acknowledge_purchase(ttm.id, AckBody(amount=str(200 * TOKEN)), user=investor_b, db=db)
        buy_sale(ttm.id, BuySaleBody(amount=str(200 * TOKEN)), user=investor_b, db=db)
        # Off-valuation secondary trade ($420 vs $180 valuation -> +133% deviation -> genuine AML alert)
        lst = create_listing(
            ListBody(asset_id=ttm.id, amount=str(20 * TOKEN), price_per_token=str(420 * USDC)),
            user=investor_b,
            db=db,
        )
        buy_listing(lst["chain_id"], BuyBody(amount=str(5 * TOKEN)), user=investor_a, db=db)
        created.append("TTM")

    # 5. Property 3: VHR — Riverside Villa saved as Draft with draft legal deed
    vhr = _find_by_symbol(db, "VHR")
    if vhr is None:
        res = create_draft(
            CreateAsset(
                title="Biệt Thự Vinhomes Riverside",
                subtype="house",
                location="Khu Nguyệt Quế, Vinhomes Riverside, Long Biên, Hà Nội",
                description="Biệt thự đơn lập góc hướng hồ trung tâm kèm hồ bơi riêng, sẵn sàng thẩm định để phát hành cổ phần.",
                symbol="VHR",
                area_m2=360.0,
                legal_status="Sổ đỏ lâu dài, đang hoàn thiện hồ sơ phát hành",
                valuation=str(3_200_000 * USDC),
                cover_image="/properties/house.jpg",
            ),
            issuer=issuer,
            db=db,
        )
        vhr = db.get(RealEstate, res["id"])
        assert vhr is not None
        generate_deed(vhr.id, issuer=issuer, db=db)
        created.append("VHR")

    # 6. Index & score on-chain trades so Compliance AML queue has the flagged alert ready
    aml_summary = {}
    try:
        aml_summary = index_and_score(db)
    except Exception:
        aml_summary = {}

    return {
        "ok": True,
        "already_seeded": len(created) == 0,
        "created": created,
        "counts": {
            "properties": db.query(RealEstate).count(),
            "open_sales": db.query(PrimarySaleRow).filter(PrimarySaleRow.open.is_(True)).count(),
            "active_listings": db.query(MarketListing).filter(MarketListing.active.is_(True)).count(),
            "dividends": db.query(DividendDistribution).count(),
            "aml_alerts": db.query(AmlAlert).filter(AmlAlert.status == "open").count(),
        },
        "aml": aml_summary,
    }
