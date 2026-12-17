import logging

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    admin,
    aml,
    asset_overview,
    assets,
    auditor,
    auth,
    corporate_actions,
    disclosures,
    dividends,
    export,
    forced,
    governance,
    kyc,
    market,
    notifications,
    ocr,
    offerings,
    operations,
    orderbook,
    payments,
    rules,
    sales,
    signatures,
    system,
    tickets,
    usdc,
    valuation,
    wallet,
    workflow,
)
from app.core.config import get_settings
from app.core.i18n import parse_accept_language, reset_lang, set_lang, tr
from app.services.chain import ChainError, get_web3, load_deployments
from app.services.wallet import WalletActionRequired, wallet_headers
from app.services.mailer import smtp_configured
from app.services.ipfs import IpfsError, IpfsUnavailable, is_up

settings = get_settings()

app = FastAPI(title=settings.app_name, version="0.2.0", dependencies=[Depends(wallet_headers)])
log = logging.getLogger("rwa.api")


@app.middleware("http")
async def unhandled_as_json(request: Request, call_next):
    """Any unexpected error becomes JSON 500. Registered before CORSMiddleware, so
    CORS stays the outer layer and the browser can read the error (otherwise the
    UI only sees a network failure)."""
    lang_token = set_lang(parse_accept_language(request.headers.get("Accept-Language")))
    try:
        return await call_next(request)
    except Exception as exc:  # noqa: BLE001
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": tr(f"Lỗi máy chủ: {exc}", f"Server error: {exc}")})
    finally:
        reset_lang(lang_token)


origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # downloadDocument reads filename* from this header in the browser.
    expose_headers=["Content-Disposition"],
)

app.include_router(auth.router)
app.include_router(kyc.router)
app.include_router(ocr.router)
app.include_router(assets.router)
app.include_router(usdc.router)
app.include_router(sales.router)
app.include_router(market.router)
app.include_router(admin.router)
app.include_router(rules.router)
app.include_router(forced.router)
app.include_router(aml.router)
app.include_router(notifications.router)
app.include_router(dividends.router)
app.include_router(payments.router)
app.include_router(system.router)
app.include_router(export.router)
app.include_router(signatures.router)
app.include_router(governance.router)
app.include_router(valuation.router)
app.include_router(wallet.router)
app.include_router(workflow.router)
app.include_router(offerings.router)
app.include_router(asset_overview.router)
app.include_router(operations.router)
app.include_router(orderbook.router)
app.include_router(corporate_actions.router)
app.include_router(disclosures.router)
app.include_router(tickets.router)
app.include_router(auditor.router)


@app.exception_handler(WalletActionRequired)
def wallet_action_required(_request, exc: WalletActionRequired):
    """The investor signs in the browser wallet: 409 + the unsigned tx / typed data."""
    return JSONResponse(status_code=409, content={"detail": exc.payload})


@app.exception_handler(ChainError)
def chain_error(_request, exc: ChainError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(IpfsUnavailable)
def ipfs_down(_request, exc: IpfsUnavailable):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(IpfsError)
def ipfs_error(_request, exc: IpfsError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.get("/health")
def health():
    return {
        "ok": True,
        "chain": settings.chain,
        "chain_id": settings.chain_id,
        "rpc": settings.anvil_rpc_url,
        "ipfs": is_up(),
    }


@app.get("/config")
def public_config():
    """What the UI needs to show the network: never hardcode chain id / RPC in the frontend."""
    current = get_settings()
    chain_id = current.chain_id
    if chain_id is None:
        try:
            chain_id = int(get_web3().eth.chain_id)
        except Exception:  # noqa: BLE001
            chain_id = None
    deps = load_deployments()
    return {
        "chain": current.chain,
        "chain_id": chain_id,
        "rpc_url": current.anvil_rpc_url,
        "network_name": (
            tr("Mạng nội bộ Địa Số (4 nút xác thực)", "Địa Số Private Network (4 validator nodes)")
            if current.chain == "besu"
            else tr("Môi trường thử nghiệm nội bộ", "Local Demo Environment")
        ),
        "contracts": {k: v for k, v in deps.items() if isinstance(v, str) and v.startswith("0x")},
        "payment_otp": current.payment_otp,
        "smtp": smtp_configured(),
        "ipfs": is_up(),
        "lab_mode": bool(current.lab_mode),
        "p2p_transfer_enabled": bool(current.p2p_transfer_enabled),
    }
