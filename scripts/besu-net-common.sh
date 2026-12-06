# shellcheck shell=bash
# Shared output and lab helpers for the Besu network demos. Sourced, not executed.
# shellcheck source=besu-lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/besu-lib.sh"
export PATH="$HOME/.foundry/bin:$HOME/.local/bin:$PATH"
export -n CHAIN 2>/dev/null || true   # Foundry reads an exported CHAIN as --chain

DEPLOY_JSON="${DEPLOYMENTS_PATH:-$ROOT/deployments/besu.json}"

ts() { date +%H:%M:%S; }
say() { printf '[%s] %s\n' "$(ts)" "$*"; }
section() { printf '\n[%s] ===== %s =====\n' "$(ts)" "$*"; }
die() { printf '[%s] LỖI: %s\n' "$(ts)" "$*" >&2; exit 1; }
now() { date +%s.%N; }
elapsed() { python3 -c 'import sys; print(f"{float(sys.argv[2]) - float(sys.argv[1]):.1f}")' "$1" "$(now)"; }

# validators_at BLOCK_TAG -> one lowercase address per line
validators_at() {
  local out tag="$1"
  [[ "$tag" =~ ^[0-9]+$ ]] && tag="$(printf '0x%x' "$tag")"   # RPC wants hex block numbers
  out="$(rpc_at "$BESU_RPC_URL" qbft_getValidatorsByBlockNumber "[\"$tag\"]")" || return 1
  python3 -c 'import json,sys; [print(a.lower()) for a in json.loads(sys.argv[1])["result"]]' "$out"
}

# bft_numbers N -> "f quorum" for QBFT with N validators: f = floor((N-1)/3), quorum = ceil(2N/3)
bft_numbers() { python3 -c 'import sys; n=int(sys.argv[1]); print((n-1)//3, -(-2*n//3))' "$1"; }

node_name_of() {
  local addr="${1,,}" i
  for i in 1 2 3 4 5; do
    [[ -f "$BESU_DIR/nodes/validator$i/address" && "$(node_address "$i")" == "$addr" ]] && { echo "validator$i"; return; }
  done
  echo "?"
}

print_validators() {
  local tag="$1" n f q a
  mapfile -t vals < <(validators_at "$tag")
  n="${#vals[@]}"; read -r f q < <(bft_numbers "$n")
  say "Validator tại khối $tag: n=$n  →  chịu được f=$f node lỗi, quorum (số chữ ký cần cho 1 khối) = $q"
  for a in "${vals[@]}"; do printf '           - %s  %s\n' "$a" "$(node_name_of "$a")"; done
}

# nodes_line -> "v1=#123 v2=#123 v3=tắt ..." for the nodes 1..$1
nodes_line() {
  local upto="${1:-4}" i h out=""
  for i in $(seq 1 "$upto"); do
    if h="$(node_block "$i" 2>/dev/null)"; then out+="v$i=#$h  "; else out+="v$i=tắt  "; fi
  done
  echo "$out"
}

# wait_until SECONDS CMD... -> 0 as soon as CMD succeeds, 1 after the timeout
wait_until() {
  local limit="$1"; shift
  local end=$(( $(date +%s) + limit ))
  while (( $(date +%s) < end )); do "$@" && return 0; sleep 1; done
  return 1
}

deploy_addr() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$DEPLOY_JSON" "$1"; }
