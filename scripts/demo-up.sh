#!/usr/bin/env bash
# Start the chain, deploy only if needed, migrate, seed, API, web.
# CHAIN=anvil (default: Anvil with persistent state, localhost:8545, chainId 31337)
# CHAIN=besu  (private 4-validator QBFT network via scripts/besu-up.sh, localhost:8546, chainId 2026)
# Each chain keeps its own deployments file and SQLite DB, so switching never mixes addresses.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.foundry/bin:$HOME/.local/bin:$PATH"

RUN="$ROOT/scripts/.run"
ANVIL_STATE="$RUN/anvil-state.json"

# Fail before starting the chain if Python tooling is missing.
if [[ -d "$ROOT/.venv" ]]; then
  PY="$ROOT/.venv/bin/python"
  ALEMBIC="$ROOT/.venv/bin/alembic"
  UVICORN="$ROOT/.venv/bin/uvicorn"
  if [[ ! -x "$PY" || ! -x "$ALEMBIC" || ! -x "$UVICORN" ]]; then
    echo "error: .venv exists but python, alembic, or uvicorn is missing." >&2
    echo "Hint: source .venv/bin/activate && pip install -r backend/requirements.txt" >&2
    exit 1
  fi
  echo "Using virtualenv $ROOT/.venv"
else
  PY="$(command -v python3 || true)"
  ALEMBIC="$(command -v alembic || true)"
  UVICORN="$(command -v uvicorn || true)"
  if [[ -z "$ALEMBIC" || ! -x "$ALEMBIC" ]]; then
    echo "error: alembic was not found." >&2
    echo "Hint: source .venv/bin/activate" >&2
    echo "  python3 -m venv .venv && source .venv/bin/activate && pip install -r backend/requirements.txt" >&2
    exit 1
  fi
  if [[ -z "$PY" || ! -x "$PY" || -z "$UVICORN" || ! -x "$UVICORN" ]]; then
    echo "error: python3 or uvicorn was not found." >&2
    echo "Hint: source .venv/bin/activate && pip install -r backend/requirements.txt" >&2
    exit 1
  fi
fi

mkdir -p "$ROOT/backend/data" "$RUN" "$ROOT/deployments"

if [[ ! -f "$ROOT/.env" ]]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  echo "Created .env from .env.example"
fi
set -a
# shellcheck disable=SC1091
source "$ROOT/.env"
set +a
# The demo runs on public Anvil keys and the lab JWT secret, which the backend only accepts in lab
# mode (README, "Giới hạn và mô hình lưu ký"). An explicit LAB_MODE=false in .env is kept.
export LAB_MODE="${LAB_MODE:-true}"
# Investors sign in their browser wallet; the backend keeps only admin/issuer/compliance keys.
# LAB_CUSTODIAL_SIGNING=true brings back server-side signing for the lab investor wallets (old
# shell demos that call the API with curl, live API tests). Default off.
export LAB_CUSTODIAL_SIGNING="${LAB_CUSTODIAL_SIGNING:-false}"

CHAIN="${CHAIN:-anvil}"
case "$CHAIN" in
  anvil)
    export ANVIL_RPC_URL="${ANVIL_RPC_URL:-http://127.0.0.1:${ANVIL_PORT:-8545}}"
    CHAIN_RPC="$ANVIL_RPC_URL"
    CHAIN_ID=31337
    DEPLOY_JSON="$ROOT/deployments/local.json"
    export DATABASE_URL="${DATABASE_URL:-sqlite:///$ROOT/backend/data/lab.db}"
    ;;
  besu)
    CHAIN_RPC="${BESU_RPC_URL:-http://127.0.0.1:${BESU_RPC_PORT:-8546}}"
    CHAIN_ID=2026
    DEPLOY_JSON="$ROOT/deployments/besu.json"
    export DATABASE_URL="sqlite:///$ROOT/backend/data/lab-besu.db"
    ;;
  *)
    echo "error: CHAIN must be anvil or besu (got '$CHAIN')." >&2
    exit 1
    ;;
esac
# The backend reads these (env beats .env), see backend/app/core/config.py.
export LAB_CHAIN="$CHAIN" CHAIN_ID CHAIN_RPC_URL="$CHAIN_RPC" DEPLOYMENTS_PATH="$DEPLOY_JSON"
# Foundry treats an exported CHAIN as --chain (cast/forge would sign for the wrong chain id),
# so keep CHAIN as a plain shell variable from here on.
export -n CHAIN
ANVIL_RPC="$CHAIN_RPC"

# API and web are shared by both chains: refuse to mix a running stack with another chain.
if [[ -f "$RUN/chain" && "$(cat "$RUN/chain")" != "$CHAIN" ]] \
  && [[ -f "$RUN/api.pid" ]] && kill -0 "$(cat "$RUN/api.pid")" 2>/dev/null; then
  echo "error: the lab is running on CHAIN=$(cat "$RUN/chain"). Stop it first:" >&2
  echo "  make demo-down CHAIN=$(cat "$RUN/chain")   (or: CHAIN=$(cat "$RUN/chain") bash scripts/demo-down.sh)" >&2
  exit 1
fi
echo "$CHAIN" >"$RUN/chain"
echo "==> CHAIN=$CHAIN  RPC $CHAIN_RPC  chainId $CHAIN_ID  deployments ${DEPLOY_JSON#$ROOT/}"

rpc_up() {
  curl -sf -m 2 -X POST -H 'content-type: application/json' \
    --data '{"jsonrpc":"2.0","method":"eth_chainId","params":[],"id":1}' \
    "$ANVIL_RPC" >/dev/null 2>&1
}

# PIDs of Anvil processes started with our state file (cmdline, not pgrep -f,
# so this script does not match itself).
anvil_state_pids() {
  local cmdf cmd pid
  for cmdf in /proc/[0-9]*/cmdline; do
    [[ -r "$cmdf" ]] || continue
    cmd="$(tr '\0' ' ' < "$cmdf" 2>/dev/null || true)"
    [[ "$cmd" == *anvil* && "$cmd" == *"$ANVIL_STATE"* ]] || continue
    pid="${cmdf#/proc/}"
    pid="${pid%/cmdline}"
    [[ "$pid" == "$$" ]] && continue
    echo "$pid"
  done
}

if [[ "$CHAIN" == besu ]]; then
  bash "$ROOT/scripts/besu-up.sh"
else
echo "==> Starting Anvil on 127.0.0.1:${ANVIL_PORT:-8545}"
echo "    state file: $ANVIL_STATE (dump on SIGTERM, interval 15s)"
if rpc_up; then
  mapfile -t existing < <(anvil_state_pids)
  if [[ ${#existing[@]} -eq 0 ]]; then
    echo "error: $ANVIL_RPC is already up, but not Anvil with --state $ANVIL_STATE." >&2
    echo "Run make demo-down, then make demo-up, so chain state is saved and reloaded." >&2
    exit 1
  fi
  echo "Anvil already running (${existing[*]})"
  printf '%s\n' "${existing[0]}" >"$RUN/anvil.pid"
else
  if [[ ! -s "$ANVIL_STATE" && -f "$ROOT/backend/data/lab.db" && -f "$DEPLOY_JSON" ]]; then
    echo "warning: lab.db and deployments/local.json exist but the Anvil state file does not." >&2
    echo "warning: contracts will be redeployed; old asset/KYC rows may 500. Use make demo-reset for a clean lab." >&2
  fi
  anvil --host 127.0.0.1 --port "${ANVIL_PORT:-8545}" --chain-id 31337 \
    --mnemonic "test test test test test test test test test test test junk" \
    --state "$ANVIL_STATE" \
    --state-interval 15 \
    >"$RUN/anvil.log" 2>&1 &
  echo $! >"$RUN/anvil.pid"
  ready=0
  for _ in $(seq 1 50); do
    if rpc_up; then
      ready=1
      break
    fi
    sleep 0.2
  done
  if [[ "$ready" != 1 ]]; then
    echo "error: Anvil did not become ready. See $RUN/anvil.log" >&2
    tail -n 40 "$RUN/anvil.log" >&2 || true
    exit 1
  fi
fi
fi

# A freshly restarted Besu node can answer eth_blockNumber before eth_call works:
# retry a few times (only slows down a real failure).
cast_retry() {
  local i
  for i in 1 2 3 4 5 6 7 8; do
    cast "$@" >/dev/null 2>&1 && return 0
    [[ "$CHAIN" == anvil ]] && return 1
    sleep 2
  done
  return 1
}

# 0 = bytecode present, 1 = empty, 2 = cast failed.
contract_has_code() {
  local addr="$1" code
  if ! code="$(cast code "$addr" --rpc-url "$ANVIL_RPC" 2>/dev/null)"; then
    echo "error: cast code failed for $addr" >&2
    return 2
  fi
  code="${code//[[:space:]]/}"
  if [[ -n "$code" && "$code" != "0x" && "$code" != "0x0" ]]; then
    return 0
  fi
  return 1
}

json_addr() {
  "$PY" -c 'import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    raise SystemExit(2)
val = data.get(sys.argv[2]) or ""
if not isinstance(val, str):
    val = ""
print(val)' "$1" "$2"
}

need_deploy=1
registry=""
factory=""
if [[ -f "$DEPLOY_JSON" ]]; then
  if registry="$(json_addr "$DEPLOY_JSON" IdentityRegistry)" \
    && factory="$(json_addr "$DEPLOY_JSON" AssetFactory)"; then
    :
  else
    echo "==> ${DEPLOY_JSON#$ROOT/} is not readable; deploying fresh"
    registry=""
    factory=""
  fi
  if [[ -n "$registry" && -n "$factory" ]]; then
    reg_rc=0
    fac_rc=0
    contract_has_code "$registry" || reg_rc=$?
    contract_has_code "$factory" || fac_rc=$?
    if [[ "$reg_rc" -eq 2 || "$fac_rc" -eq 2 ]]; then
      exit 1
    fi
    if [[ "$reg_rc" -eq 0 && "$fac_rc" -eq 0 ]]; then
      need_deploy=0
      echo "==> SKIP deploy: IdentityRegistry and AssetFactory already have code"
      echo "    IdentityRegistry $registry"
      echo "    AssetFactory    $factory"
      market="$(json_addr "$DEPLOY_JSON" Marketplace || true)"
      sale="$(json_addr "$DEPLOY_JSON" PrimarySale || true)"
      week2_ok=1
      # MAX_FEE_BPS only exists on the escrow Marketplace (fee + escrow); older chains need a redeploy.
      if [[ -z "${market:-}" ]] || ! cast_retry call "$market" "MAX_FEE_BPS()(uint16)" --rpc-url "$ANVIL_RPC"; then
        week2_ok=0
      fi
      if [[ -z "${sale:-}" ]] || ! cast_retry call "$sale" "sales(address)(address,uint256,address,uint256,bool)" 0x0000000000000000000000000000000000000000 --rpc-url "$ANVIL_RPC"; then
        week2_ok=0
      fi
      if [[ "$week2_ok" != 1 ]]; then
        echo "error: chain state has an older Marketplace (no escrow/fee) or an old PrimarySale." >&2
        echo "The escrow Marketplace changed its ABI. Wipe and redeploy:" >&2
        echo "  make demo-reset && make demo-up" >&2
        exit 1
      fi
    else
      echo "==> RUN deploy: ${DEPLOY_JSON#$ROOT/} addresses have no code on chain"
    fi
  elif [[ -f "$DEPLOY_JSON" && -z "$registry" ]]; then
    echo "==> RUN deploy: ${DEPLOY_JSON#$ROOT/} is missing contract addresses"
  fi
else
  echo "==> RUN deploy: ${DEPLOY_JSON#$ROOT/} does not exist"
fi

if [[ "$need_deploy" == 1 ]]; then
  echo "==> forge build + deploy"
  cd "$ROOT/contracts"
  forge build
  extra=()
  # Besu mines every ~2 s: send the deploy txs one by one and wait for each receipt.
  [[ "$CHAIN" == besu ]] && extra+=(--slow)
  DEPLOY_OUT="$DEPLOY_JSON" DEPLOY_RPC_URL="$CHAIN_RPC" forge script script/Deploy.s.sol:Deploy \
    --rpc-url "$ANVIL_RPC" \
    --broadcast \
    --non-interactive \
    "${extra[@]}" \
    -vv
  cd "$ROOT"
fi

# EIP-712 document signing (added after week 2): a lab deployed earlier keeps all its contracts
# and data; only DocumentRegistry is added next to the existing IdentityRegistry.
docreg="$(json_addr "$DEPLOY_JSON" DocumentRegistry || true)"
docreg_rc=1
if [[ -n "$docreg" ]]; then
  contract_has_code "$docreg" && docreg_rc=0 || docreg_rc=$?
  [[ "$docreg_rc" -eq 2 ]] && exit 1
fi
if [[ "$docreg_rc" -ne 0 ]]; then
  echo "==> deploy DocumentRegistry (EIP-712 document signatures)"
  registry="$(json_addr "$DEPLOY_JSON" IdentityRegistry)"
  cd "$ROOT/contracts"
  forge build
  extra=()
  [[ "$CHAIN" == besu ]] && extra+=(--slow)
  docreg_out="$ROOT/deployments/.docreg-$CHAIN.txt"
  IDENTITY_REGISTRY="$registry" DOCREG_OUT="$docreg_out" \
    forge script script/DeployDocumentRegistry.s.sol:DeployDocumentRegistry \
    --rpc-url "$ANVIL_RPC" --broadcast --non-interactive "${extra[@]}" -vv
  cd "$ROOT"
  "$PY" -c 'import json, sys
path, addr_file = sys.argv[1], sys.argv[2]
data = json.load(open(path))
data["DocumentRegistry"] = open(addr_file).read().strip()
json.dump(data, open(path, "w"), indent=2)
open(path, "a").write("\n")
print("    DocumentRegistry", data["DocumentRegistry"])' "$DEPLOY_JSON" "$docreg_out"
  rm -f "$docreg_out"
else
  echo "==> SKIP DocumentRegistry: $docreg has code"
fi


# AML RiskAnchor (added after EIP-712): a lab deployed earlier keeps all its contracts
# and data; only RiskAnchor is added next to the existing IdentityRegistry.
risk="$(json_addr "$DEPLOY_JSON" RiskAnchor || true)"
risk_rc=1
if [[ -n "$risk" ]]; then
  contract_has_code "$risk" && risk_rc=0 || risk_rc=$?
  [[ "$risk_rc" -eq 2 ]] && exit 1
fi
if [[ "$risk_rc" -ne 0 ]]; then
  echo "==> deploy RiskAnchor (AML decision anchoring)"
  registry="$(json_addr "$DEPLOY_JSON" IdentityRegistry)"
  cd "$ROOT/contracts"
  forge build
  extra=()
  [[ "$CHAIN" == besu ]] && extra+=(--slow)
  risk_out="$ROOT/deployments/.riskanchor-$CHAIN.txt"
  IDENTITY_REGISTRY="$registry" RISKANCHOR_OUT="$risk_out" \
    forge script script/DeployRiskAnchor.s.sol:DeployRiskAnchor \
    --rpc-url "$ANVIL_RPC" --broadcast --non-interactive "${extra[@]}" -vv
  cd "$ROOT"
  "$PY" -c 'import json, sys
path, addr_file = sys.argv[1], sys.argv[2]
data = json.load(open(path))
data["RiskAnchor"] = open(addr_file).read().strip()
json.dump(data, open(path, "w"), indent=2)
open(path, "a").write("\n")
print("    RiskAnchor", data["RiskAnchor"])' "$DEPLOY_JSON" "$risk_out"
  rm -f "$risk_out"
else
  echo "==> SKIP RiskAnchor: $risk has code"
fi

# Merkle dividends (added after OCR): a lab deployed earlier keeps all its contracts and data;
# only DividendDistributor is added next to the existing MockUSDC and IdentityRegistry.
divd="$(json_addr "$DEPLOY_JSON" DividendDistributor || true)"
divd_rc=1
if [[ -n "$divd" ]]; then
  contract_has_code "$divd" && divd_rc=0 || divd_rc=$?
  [[ "$divd_rc" -eq 2 ]] && exit 1
fi
if [[ "$divd_rc" -ne 0 ]]; then
  echo "==> deploy DividendDistributor (Merkle dividend claims)"
  registry="$(json_addr "$DEPLOY_JSON" IdentityRegistry)"
  usdc_addr="$(json_addr "$DEPLOY_JSON" MockUSDC)"
  cd "$ROOT/contracts"
  forge build
  extra=()
  [[ "$CHAIN" == besu ]] && extra+=(--slow)
  divd_out="$ROOT/deployments/.dividends-$CHAIN.txt"
  IDENTITY_REGISTRY="$registry" MOCK_USDC="$usdc_addr" DIVIDENDS_OUT="$divd_out" \
    forge script script/DeployDividendDistributor.s.sol:DeployDividendDistributor \
    --rpc-url "$ANVIL_RPC" --broadcast --non-interactive "${extra[@]}" -vv
  cd "$ROOT"
  "$PY" -c 'import json, sys
path, addr_file = sys.argv[1], sys.argv[2]
data = json.load(open(path))
data["DividendDistributor"] = open(addr_file).read().strip()
json.dump(data, open(path, "w"), indent=2)
open(path, "a").write("\n")
print("    DividendDistributor", data["DividendDistributor"])' "$DEPLOY_JSON" "$divd_out"
  rm -f "$divd_out"
else
  echo "==> SKIP DividendDistributor: $divd has code"
fi

# Holder governance + admin multisig/timelock (added after Merkle dividends): a lab deployed earlier
# keeps its contracts and data. If its AssetFactory predates vote checkpoints, a new factory is
# deployed (the old one stays as AssetFactoryLegacy; its assets keep working but cannot vote).
govf="$(json_addr "$DEPLOY_JSON" AssetGovernanceFactory || true)"
govf_rc=1
if [[ -n "$govf" ]]; then
  contract_has_code "$govf" && govf_rc=0 || govf_rc=$?
  [[ "$govf_rc" -eq 2 ]] && exit 1
fi
if [[ "$govf_rc" -ne 0 ]]; then
  echo "==> deploy governance (AssetGovernanceFactory, AdminMultisig 2-of-3, AdminTimelock)"
  registry="$(json_addr "$DEPLOY_JSON" IdentityRegistry)"
  factory="$(json_addr "$DEPLOY_JSON" AssetFactory)"
  offering_factory="$(json_addr "$DEPLOY_JSON" OfferingAssetFactory || true)"
  cd "$ROOT/contracts"
  forge build
  extra=()
  [[ "$CHAIN" == besu ]] && extra+=(--slow)
  gov_out="$ROOT/deployments/.governance-$CHAIN.json"
  market="$(json_addr "$DEPLOY_JSON" Marketplace || true)"
  env_args=(IDENTITY_REGISTRY="$registry" ASSET_FACTORY="$factory" GOVERNANCE_OUT="$gov_out")
  [[ -n "$offering_factory" ]] && env_args+=(OFFERING_ASSET_FACTORY="$offering_factory")
  [[ -n "$market" ]] && env_args+=(MARKETPLACE="$market")
  env "${env_args[@]}" forge script script/DeployGovernance.s.sol:DeployGovernance \
    --rpc-url "$ANVIL_RPC" --broadcast --non-interactive "${extra[@]}" -vv
  cd "$ROOT"
  "$PY" -c 'import json, sys
path, frag = sys.argv[1], sys.argv[2]
data = json.load(open(path))
new = json.load(open(frag))
data.update(new)
json.dump(data, open(path, "w"), indent=2)
open(path, "a").write("\n")
for k, v in new.items():
    print("   ", k, v)' "$DEPLOY_JSON" "$gov_out"
  rm -f "$gov_out"
else
  echo "==> SKIP governance: $govf has code"
fi

# P1-02: second AssetGovernanceFactory bound to OfferingAssetFactory (dossier / offering tokens).
# Runs when the main governance suite already exists but OfferingAssetGovernanceFactory is missing.
offering_govf="$(json_addr "$DEPLOY_JSON" OfferingAssetGovernanceFactory || true)"
offering_govf_rc=1
if [[ -n "$offering_govf" ]]; then
  contract_has_code "$offering_govf" && offering_govf_rc=0 || offering_govf_rc=$?
  [[ "$offering_govf_rc" -eq 2 ]] && exit 1
fi
offering_factory="$(json_addr "$DEPLOY_JSON" OfferingAssetFactory || true)"
if [[ "$offering_govf_rc" -ne 0 && -n "$offering_factory" ]]; then
  echo "==> deploy OfferingAssetGovernanceFactory (governance for OfferingAssetFactory tokens)"
  cd "$ROOT/contracts"
  forge build
  extra=()
  [[ "$CHAIN" == besu ]] && extra+=(--slow)
  gov_out="$ROOT/deployments/.offering-governance-$CHAIN.json"
  market="$(json_addr "$DEPLOY_JSON" Marketplace || true)"
  env_args=(
    OFFERING_ASSET_FACTORY="$offering_factory"
    GOVERNOR_DEPLOYER="$(json_addr "$DEPLOY_JSON" GovernorDeployer)"
    TIMELOCK_DEPLOYER="$(json_addr "$DEPLOY_JSON" TimelockDeployer)"
    ADMIN_MULTISIG="$(json_addr "$DEPLOY_JSON" AdminMultisig)"
    GOVERNANCE_OUT="$gov_out"
  )
  [[ -n "$market" ]] && env_args+=(MARKETPLACE="$market")
  env "${env_args[@]}" forge script script/DeployGovernance.s.sol:DeployOfferingGovernance \
    --rpc-url "$ANVIL_RPC" --broadcast --non-interactive "${extra[@]}" -vv
  cd "$ROOT"
  "$PY" -c 'import json, sys
path, frag = sys.argv[1], sys.argv[2]
data = json.load(open(path))
new = json.load(open(frag))
data.update(new)
json.dump(data, open(path, "w"), indent=2)
open(path, "a").write("\n")
for k, v in new.items():
    print("   ", k, v)' "$DEPLOY_JSON" "$gov_out"
  rm -f "$gov_out"
elif [[ -z "$offering_factory" ]]; then
  echo "==> SKIP OfferingAssetGovernanceFactory: no OfferingAssetFactory in $DEPLOY_JSON"
else
  echo "==> SKIP OfferingAssetGovernanceFactory: $offering_govf has code"
fi

# Appraiser oracle (added after governance): a lab deployed earlier keeps its contracts and data;
# only ValuationOracle is added (admin = admin wallet until the handover, guardian = AdminMultisig).
valo="$(json_addr "$DEPLOY_JSON" ValuationOracle || true)"
valo_rc=1
if [[ -n "$valo" ]]; then
  contract_has_code "$valo" && valo_rc=0 || valo_rc=$?
  [[ "$valo_rc" -eq 2 ]] && exit 1
fi
if [[ "$valo_rc" -ne 0 ]]; then
  echo "==> deploy ValuationOracle (appraiser EIP-712 oracle)"
  cd "$ROOT/contracts"
  forge build
  extra=()
  [[ "$CHAIN" == besu ]] && extra+=(--slow)
  valo_out="$ROOT/deployments/.valuation-$CHAIN.txt"
  ADMIN_MULTISIG="$(json_addr "$DEPLOY_JSON" AdminMultisig || true)" VALUATION_OUT="$valo_out" \
    forge script script/DeployValuationOracle.s.sol:DeployValuationOracle \
    --rpc-url "$ANVIL_RPC" --broadcast --non-interactive "${extra[@]}" -vv
  cd "$ROOT"
  "$PY" -c 'import json, sys
path, addr_file = sys.argv[1], sys.argv[2]
data = json.load(open(path))
data["ValuationOracle"] = open(addr_file).read().strip()
json.dump(data, open(path, "w"), indent=2)
open(path, "a").write("\n")
print("    ValuationOracle", data["ValuationOracle"])' "$DEPLOY_JSON" "$valo_out"
  rm -f "$valo_out"
else
  echo "==> SKIP ValuationOracle: $valo has code"
fi

# P3-01/P3-02: RedemptionVault (buyback / liquidation) + whitelist in legacy and ONCHAINID registries.
rvault="$(json_addr "$DEPLOY_JSON" RedemptionVault || true)"
rvault_rc=1
if [[ -n "$rvault" ]]; then
  contract_has_code "$rvault" && rvault_rc=0 || rvault_rc=$?
  [[ "$rvault_rc" -eq 2 ]] && exit 1
fi
if [[ "$rvault_rc" -ne 0 ]]; then
  echo "==> deploy RedemptionVault (buyback & liquidation vault)"
  usdc_addr="$(json_addr "$DEPLOY_JSON" MockUSDC)"
  registry="$(json_addr "$DEPLOY_JSON" IdentityRegistry || true)"
  claim_reg="$(json_addr "$DEPLOY_JSON" ClaimIdentityRegistry || true)"
  id_factory="$(json_addr "$DEPLOY_JSON" IdentityFactory || true)"
  claim_issuer="$(json_addr "$DEPLOY_JSON" ClaimIssuer || true)"
  cd "$ROOT/contracts"
  forge build
  extra=()
  [[ "$CHAIN" == besu ]] && extra+=(--slow)
  rvault_out="$ROOT/deployments/.redemption-vault-$CHAIN.txt"
  env_args=(MOCK_USDC="$usdc_addr" REDEMPTION_VAULT_OUT="$rvault_out")
  [[ -n "$registry" ]] && env_args+=(IDENTITY_REGISTRY="$registry")
  [[ -n "$claim_reg" ]] && env_args+=(CLAIM_IDENTITY_REGISTRY="$claim_reg")
  [[ -n "$id_factory" ]] && env_args+=(IDENTITY_FACTORY="$id_factory")
  [[ -n "$claim_issuer" ]] && env_args+=(CLAIM_ISSUER="$claim_issuer")
  env "${env_args[@]}" forge script script/DeployRedemptionVault.s.sol:DeployRedemptionVault \
    --rpc-url "$CHAIN_RPC" --broadcast --non-interactive "${extra[@]}" -vv
  cd "$ROOT"
  "$PY" -c 'import json, sys
path, addr_file = sys.argv[1], sys.argv[2]
data = json.load(open(path))
data["RedemptionVault"] = open(addr_file).read().strip()
json.dump(data, open(path, "w"), indent=2)
open(path, "a").write("\n")
print("    RedemptionVault", data["RedemptionVault"])' "$DEPLOY_JSON" "$rvault_out"
  rm -f "$rvault_out"
else
  echo "==> SKIP RedemptionVault: $rvault has code"
fi

IPFS_API="${IPFS_API_URL:-http://127.0.0.1:5001}"
IPFS_BIN=""
if [[ -x "$RUN/bin/ipfs" ]]; then
  IPFS_BIN="$RUN/bin/ipfs"
elif command -v ipfs >/dev/null 2>&1; then
  IPFS_BIN="$(command -v ipfs)"
fi
if [[ -z "$IPFS_BIN" ]]; then
  echo "error: ipfs (Kubo) was not found." >&2
  echo "Week 2 keeps property documents on a local node (127.0.0.1 only, no Pinata)." >&2
  echo "Install once, then re-run make demo-up:" >&2
  echo "  bash scripts/install-kubo.sh" >&2
  exit 1
fi
export IPFS_PATH="$RUN/ipfs"
if [[ ! -f "$IPFS_PATH/config" ]]; then
  echo "==> ipfs init --profile server (repo $IPFS_PATH)"
  "$IPFS_BIN" init --profile server
  "$IPFS_BIN" config Addresses.API /ip4/127.0.0.1/tcp/5001
  "$IPFS_BIN" config Addresses.Gateway /ip4/127.0.0.1/tcp/8080
  "$IPFS_BIN" config --json Addresses.Swarm '[]'
  "$IPFS_BIN" bootstrap rm --all || true
fi

ipfs_up() {
  curl -sf -m 2 -X POST "${IPFS_API}/api/v0/id" >/dev/null 2>&1
}

echo "==> Starting local IPFS (Kubo offline, API ${IPFS_API})"
if ipfs_up; then
  echo "IPFS already running"
else
  "$IPFS_BIN" daemon --offline >"$RUN/ipfs.log" 2>&1 &
  echo $! >"$RUN/ipfs.pid"
  ipfs_ready=0
  for _ in $(seq 1 50); do
    if ipfs_up; then
      ipfs_ready=1
      break
    fi
    sleep 0.2
  done
  if [[ "$ipfs_ready" != 1 ]]; then
    echo "error: IPFS daemon did not become ready. See $RUN/ipfs.log" >&2
    tail -n 40 "$RUN/ipfs.log" >&2 || true
    exit 1
  fi
fi

echo "==> alembic + seed"
cd "$ROOT/backend"
mkdir -p data
export PYTHONPATH="$ROOT/backend"
"$ALEMBIC" upgrade head
"$PY" seed.py
cd "$ROOT"

echo "==> uvicorn"
if [[ -f "$RUN/api.pid" ]] && kill -0 "$(cat "$RUN/api.pid")" 2>/dev/null; then
  echo "API already running"
else
  (
    cd "$ROOT/backend"
    export PYTHONPATH="$ROOT/backend"
    exec "$UVICORN" app.main:app --host 127.0.0.1 --port "${API_PORT:-8000}"
  ) >"$RUN/api.log" 2>&1 &
  echo $! >"$RUN/api.pid"
fi

echo "==> next.js"
if [[ -f "$RUN/web.pid" ]] && kill -0 "$(cat "$RUN/web.pid")" 2>/dev/null; then
  echo "Frontend already running"
else
  if [[ "${DEMO_WEB_PROD:-0}" == 1 ]]; then
    (
      cd "$ROOT/frontend"
      export NEXT_PUBLIC_API_URL="${NEXT_PUBLIC_API_URL:-http://127.0.0.1:${API_PORT:-8000}}"
      export NEXT_PUBLIC_ANVIL_RPC="$CHAIN_RPC"
      ./node_modules/.bin/next build >"$RUN/web-build.log" 2>&1
    )
  fi
  (
    cd "$ROOT/frontend"
    export NEXT_PUBLIC_API_URL="${NEXT_PUBLIC_API_URL:-http://127.0.0.1:${API_PORT:-8000}}"
    export NEXT_PUBLIC_ANVIL_RPC="$CHAIN_RPC"
    if [[ "${DEMO_WEB_PROD:-0}" == 1 ]]; then
      exec ./node_modules/.bin/next start --hostname 127.0.0.1 --port "${WEB_PORT:-3000}"
    fi
    exec npm run dev -- --hostname 127.0.0.1 --port "${WEB_PORT:-3000}"
  ) >"$RUN/web.log" 2>&1 &
  echo $! >"$RUN/web.pid"
fi

# Compile the main pages now, so the first login in the browser does not wait
# on (or get interrupted by) `next dev` compiling /dashboard.
if [[ "${DEMO_WEB_PROD:-0}" == 1 ]]; then
  for _ in $(seq 1 30); do
    curl -fs -o /dev/null "http://127.0.0.1:${WEB_PORT:-3000}/login" && break
    sleep 1
  done
else
  echo "==> warming up pages"
  for _ in $(seq 1 60); do
    curl -fs -o /dev/null "http://127.0.0.1:${WEB_PORT:-3000}/login" && break
    sleep 1
  done
  for page in /register /dashboard /dashboard/roles /dashboard/rules /dashboard/freeze /dashboard/forced /dashboard/aml /dashboard/sale /dashboard/market /dashboard/transfer /dashboard/governance /dashboard/valuation /dashboard/dividends /dashboard/trading /dashboard/offerings /dashboard/offerings/1 /dashboard/assets/1 /dashboard/dossiers/new /dashboard/dossiers/1 /dashboard/operations /dashboard/corporate-actions /dashboard/disclosures /dashboard/tickets /dashboard/auditor; do
    curl -fs -o /dev/null --max-time 120 "http://127.0.0.1:${WEB_PORT:-3000}$page" || true
  done
fi

echo
echo "Lab is up:"
echo "  Chain  $CHAIN ($CHAIN_RPC, chainId $CHAIN_ID)"
if [[ "$CHAIN" == anvil ]]; then echo "  State  $ANVIL_STATE"; else echo "  Data   Besu volumes (make besu-down keeps them, make besu-reset wipes)"; fi
echo "  IPFS   $IPFS_API   (repo $IPFS_PATH)"
echo "  API    http://127.0.0.1:${API_PORT:-8000}/health"
echo "  Web    http://127.0.0.1:${WEB_PORT:-3000}/login"
echo "  Smoke  make smoke"
echo "  Stop   make demo-down   (SIGTERM so Anvil writes state)"
echo "  Reset  make demo-reset"
