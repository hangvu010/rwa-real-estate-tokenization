from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), extra="ignore")

    app_name: str = "ttcs-rwa-api"
    database_url: str = f"sqlite:///{ROOT / 'backend' / 'data' / 'lab.db'}"
    jwt_secret: str = "lab-only-change-me"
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
    admin_private_key: str = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
    issuer_private_key: str = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
    compliance_private_key: str = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"
    investor_a_private_key: str = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
    investor_b_private_key: str = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"

    pinata_jwt: str = ""  # unused — week 2 uses a local Kubo node, not Pinata
    # Kubo HTTP API. Must stay on loopback; the service rejects any other host.
    ipfs_api_url: str = "http://127.0.0.1:5001"
    cors_origins: str = "http://127.0.0.1:3000,http://localhost:3000"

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
