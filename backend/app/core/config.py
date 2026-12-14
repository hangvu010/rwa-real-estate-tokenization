from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


# Public test keys (Foundry/Anvil mnemonic "test test ... junk", accounts 0-14). Anyone can sign with
# them, so they are accepted only in lab mode.
LAB_JWT_SECRET = "lab-only-change-me"
LAB_DEFAULTS: dict[str, str] = {
    "jwt_secret": LAB_JWT_SECRET,
    "admin_private_key": "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80",
    "issuer_private_key": "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d",
    "compliance_private_key": "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a",
    "investor_a_private_key": "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6",
    "investor_b_private_key": "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a",
    "extra_lab_keys": (
        "0x8b3a350cf5c34c9194ca85829a2df0ec3153be0318b5e2d3348e872092edffba,"
        "0x92db14e403b83dfe3df233f83dfa3a0d7096f21ca9b0d6d6b8d88b2b4ec1564e,"
        "0x4bbbf85ce3377467afe5d46f804f221813b2bb87f24d81f60f1fcdbf7cbf4356,"
        "0xdbda1821b80551c9d65939329250298aa3472ba22feea921c0cf5d620ea67b97,"
        "0x2a871d0798f97d79848a013d4936a73bf4cc922c825d33c1cf7073dff6d409c6"
    ),
    "board_private_keys": (
        "0xf214f2b2cd398c806f84e317254e0f0b801d0643303237d97a22a48e01628897,"
        "0x701b615bbdfb9de65240bc28bd21bbc0d996645a3dd57e7b12bc2bdf6f192c82"
    ),
    "appraiser_private_keys": (
        "0xa267530f49f8280200edf313ee7af6b827f2a8bce2897751d06a843f644967b1,"
        "0x47c99abed3324a2707c28affff1267e45918ec8c3f20b8aa892e8b065d2942dd,"
        "0xc526ee95bf44d8fc405a158bb884d9d1238d99f0612e9f33d006bb0789009aaa"
    ),
}
ANVIL_PUBLIC_KEYS: list[str] = [
    k.strip().lower()
    for n in ("admin_private_key", "issuer_private_key", "compliance_private_key", "investor_a_private_key",
              "investor_b_private_key", "extra_lab_keys", "board_private_keys", "appraiser_private_keys")
    for k in LAB_DEFAULTS[n].split(",")
    if k.strip()
]
REQUIRED_OUTSIDE_LAB = ("jwt_secret", "pii_enc_key", "admin_private_key", "issuer_private_key", "compliance_private_key")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), extra="ignore")

    app_name: str = "ttcs-rwa-api"
    database_url: str = f"sqlite:///{ROOT / 'backend' / 'data' / 'lab.db'}"
    # LAB_MODE=true: the public Anvil keys, the lab JWT secret and "lab" passwords are allowed so the
    # demo runs out of the box (scripts/demo-up.sh sets it). Without it the backend refuses to start
    # unless JWT_SECRET, PII_ENC_KEY and the operator keys come from .env and none is a public key.
    lab_mode: bool = False
    # Investors sign in their own browser wallet (MetaMask-style); the backend holds only the admin,
    # issuer and compliance keys. LAB_CUSTODIAL_SIGNING=true (lab mode only) lets the backend still
    # sign for the public lab investor wallets, for the scripted demos and live API tests.
    lab_custodial_signing: bool = False
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 12
    # Chain: CHAIN=anvil (localhost:8545, chainId 31337) | besu (QBFT, localhost:8546, chainId 2026).
    # scripts/demo-up.sh exports LAB_CHAIN, CHAIN_RPC_URL, CHAIN_ID, DEPLOYMENTS_PATH and DATABASE_URL
    # per chain; nothing in the business code is chain specific. (LAB_CHAIN, not CHAIN: Foundry
    # reads an exported CHAIN as its --chain flag.)
    chain: str = Field(default="anvil", validation_alias=AliasChoices("LAB_CHAIN", "CHAIN"))
    anvil_rpc_url: str = "http://127.0.0.1:8545"
    chain_rpc_url: str = ""  # optional alias; if set, overrides anvil_rpc_url
    # Expected chain id. Empty = take it from the RPC. If set, signing refuses a different chain.
    chain_id: int | None = None

    deployments_path: str = str(ROOT / "deployments" / "local.json")
    abi_dir: str = str(ROOT / "contracts" / "abi")

    # Anvil default mnemonic keys (accounts 0–4) — lab only
    admin_private_key: str = ""
    issuer_private_key: str = ""
    compliance_private_key: str = ""
    investor_a_private_key: str = ""
    investor_b_private_key: str = ""

    # Anvil mnemonic accounts #5..#9 (same keys prefunded in besu/genesis.json). A self-registered
    # investor gets the first free one. Lab only: the server signs for these wallets too.
    extra_lab_keys: str = ""

    # Admin multisig board signers (public test mnemonic, index 10 and 11). They never send a
    # transaction: in the lab the server signs their EIP-712 confirmation as if on their own device,
    # and the admin wallet relays it (AdminMultisig.confirmBySig). Lab only.
    board_private_keys: str = ""

    # Licensed appraisers for the ValuationOracle (public test mnemonic index 12, 13, 14). Like the
    # board signers they never send a transaction: in the lab the server signs their EIP-712
    # Appraisal as if on their own device and anyone relays it. #1 and #2 are registered at deploy,
    # #3 is not (the demo adds it). Lab only: real appraisers sign in their own wallet and POST the
    # signature (POST /valuation/appraisals).
    appraiser_private_keys: str = ""
    # The model prices in VND; the chain settles in mUSDC (6 decimals). Lab conversion rate only,
    # not a live exchange rate: change it in .env (VALUATION_VND_PER_USDC).
    valuation_vnd_per_usdc: int = 26_000

    # P0 workflow: an offering must be announced at least this many days before it opens (NQ05,
    # mirrors OfferingEscrow.noticePeriod). None = 15 days, or 0 in lab mode (the lab chain is
    # deployed with OFFERING_NOTICE_SECONDS=0), so backend and chain agree.
    offering_notice_days: int | None = None

    # Besu network panel (GET /system/network): RPC of each lab node, validator1..validator5 in order.
    # scripts/besu-up.sh opens these on localhost (Docker and native). Only read when LAB_CHAIN=besu.
    besu_node_rpc_urls: str = (
        "http://127.0.0.1:8546,http://127.0.0.1:8547,http://127.0.0.1:8548,"
        "http://127.0.0.1:8549,http://127.0.0.1:8550"
    )
    # Primary sale price per token vs the latest fresh appraisal: off = no check, warn = answer with a
    # warning, block = refuse beyond the band. Without a fresh appraisal the sale only gets a warning.
    valuation_sale_gate: str = "block"
    valuation_sale_band: float = 0.20
    # Marketplace (secondary) listings: warning only beyond this band (free market between holders).
    valuation_market_band: float = 0.30

    # OrderSettlement (P2-02 secondary order book DvP)
    order_settlement_address: str = ""
    order_settlement_operator_key: str = ""

    # P2-04: off-market P2P AssetToken transfers (POST /assets/{id}/transfer). Default off — use the
    # order book / Marketplace instead; when on, still goes through AssetToken._update compliance.
    p2p_transfer_enabled: bool = False

    # P3-04: first Compliance response SLA for complaint tickets (hours).
    ticket_sla_hours: int = 48

    # AES-256-GCM key for CCCD numbers: 32 bytes as 64 hex chars or base64. Empty = derived from
    # JWT_SECRET (HKDF-SHA256), fine for the lab, never for production.
    pii_enc_key: str = ""

    # Payment OTP (2FA before a purchase is signed): auto = only accounts with an email,
    # always = every buyer (accounts without email get a lab-mode code), off = never.
    payment_otp: str = "auto"
    otp_ttl_seconds: int = 300
    otp_max_attempts: int = 5
    # SMTP for OTP and receipts. All empty = lab mode: the code / receipt is written to the
    # backend log and the email_logs table, and the OTP is returned to the UI (lab_show_otp).
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    lab_show_otp: bool | None = None  # None = on in lab mode, off otherwise
    # EIP-712 legal document signing (DocumentRegistry): a primary sale opens only when the
    # current .docx deed has Issuer + Compliance signatures, and a buy needs the investor's
    # PurchaseAck. false = no gate (signatures still work), e.g. for an old lab.
    doc_signing_gate: bool = True

    # AML anomaly detection. Thresholds are lab defaults; Compliance can still dismiss a flag.
    aml_price_dev: float = 0.30  # |price - valuationPerToken| / valuation
    aml_structuring_usdc: int = 10_000  # whole mUSDC units (not raw)
    aml_structuring_ratio: float = 0.90
    aml_velocity_1h: int = 5
    aml_new_wallet_hours: int = 24
    aml_new_wallet_burst: int = 4
    aml_foreign_edge_bps: int = 9000  # flag when foreign share >= 90% of cap
    aml_wash_window_seconds: int = 6 * 3600
    aml_wash_amount_tol: float = 0.15

    # Kubo HTTP API. Must stay on loopback; the service rejects any other host.
    ipfs_api_url: str = "http://127.0.0.1:5001"
    cors_origins: str = "http://127.0.0.1:3000,http://localhost:3000"

    @model_validator(mode="after")
    def check_secrets(self) -> "Settings":
        if self.lab_mode:
            for attr, value in LAB_DEFAULTS.items():
                if not getattr(self, attr):
                    setattr(self, attr, value)
            if self.lab_show_otp is None:
                self.lab_show_otp = True
            if self.offering_notice_days is None:
                self.offering_notice_days = 0
            if not self.order_settlement_operator_key:
                self.order_settlement_operator_key = self.issuer_private_key
            return self
        if self.offering_notice_days is None:
            self.offering_notice_days = 15
        if self.lab_show_otp is None:
            self.lab_show_otp = False
        if self.lab_custodial_signing:
            raise ValueError("LAB_CUSTODIAL_SIGNING=true is only allowed together with LAB_MODE=true")
        problems = [f"{a.upper()} is not set" for a in REQUIRED_OUTSIDE_LAB if not getattr(self, a).strip()]
        if self.jwt_secret and (self.jwt_secret == LAB_JWT_SECRET or len(self.jwt_secret) < 32):
            problems.append("JWT_SECRET must be a random value of at least 32 characters")
        for attr in ("admin_private_key", "issuer_private_key", "compliance_private_key", "investor_a_private_key",
                     "investor_b_private_key", "extra_lab_keys", "board_private_keys", "appraiser_private_keys",
                     "order_settlement_operator_key"):
            keys = [k.strip().lower() for k in getattr(self, attr).split(",") if k.strip()]
            if any(k in ANVIL_PUBLIC_KEYS for k in keys):
                problems.append(f"{attr.upper()} is a public Anvil test key")
        if problems:
            raise ValueError(
                "Refusing to start outside lab mode: " + "; ".join(problems)
                + ". Put real secrets in .env, or set LAB_MODE=true for the local demo only."
            )
        return self

    @model_validator(mode="after")
    def resolve_paths(self) -> "Settings":
        for attr in ("deployments_path", "abi_dir"):
            p = Path(getattr(self, attr))
            if not p.is_absolute():
                setattr(self, attr, str((ROOT / p).resolve()))

        db = self.database_url
        if db.startswith("sqlite:///"):
            rest = db[len("sqlite:///") :]
            # Absolute filesystem path already: sqlite:////abs/... (4 slashes → rest starts with /)
            if not rest.startswith("/"):
                setattr(self, "database_url", f"sqlite:///{(ROOT / rest).resolve()}")
        if self.chain_rpc_url:
            setattr(self, "anvil_rpc_url", self.chain_rpc_url)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
