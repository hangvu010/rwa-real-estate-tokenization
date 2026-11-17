import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import admin, assets, auth, forced, kyc, market, rules, sales, usdc
from app.core.config import get_settings
from app.services.chain import ChainError
from app.services.ipfs import IpfsError, IpfsUnavailable, is_up

settings = get_settings()

app = FastAPI(title=settings.app_name, version="0.2.0")
log = logging.getLogger("rwa.api")


@app.middleware("http")
async def unhandled_as_json(request: Request, call_next):
    """Any unexpected error becomes JSON 500. Registered before CORSMiddleware, so
    CORS stays the outer layer and the browser can read the error (otherwise the
    UI only sees a network failure)."""
    try:
        return await call_next(request)
    except Exception as exc:  # noqa: BLE001
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": f"Lỗi máy chủ: {exc}"})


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
app.include_router(assets.router)
app.include_router(usdc.router)
app.include_router(sales.router)
app.include_router(market.router)
app.include_router(admin.router)
app.include_router(rules.router)
app.include_router(forced.router)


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
