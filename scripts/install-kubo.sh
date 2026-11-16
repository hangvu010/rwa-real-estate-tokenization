#!/usr/bin/env bash
# Install a local Kubo (go-ipfs) binary for the lab. No Docker, no public pinning service.
# The binary is stored in scripts/.run/bin (gitignored). `make demo-up` starts the daemon.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VER="${KUBO_VERSION:-v0.32.1}"
DEST="$ROOT/scripts/.run/bin"
mkdir -p "$DEST"

if [[ -x "$DEST/ipfs" ]]; then
  echo "Kubo already installed: $("$DEST/ipfs" version)"
  echo "Repo and daemon are managed by make demo-up (scripts/.run/ipfs, 127.0.0.1:5001)."
  exit 0
fi

os="$(uname -s | tr '[:upper:]' '[:lower:]')"
arch="$(uname -m)"
case "$arch" in
  x86_64) arch="amd64" ;;
  aarch64 | arm64) arch="arm64" ;;
  *)
    echo "error: unsupported architecture $arch" >&2
    exit 1
    ;;
esac
case "$os" in
  linux | darwin) ;;
  *)
    echo "error: unsupported OS $os. On Windows, run this inside WSL." >&2
    exit 1
    ;;
esac

archive="kubo_${VER}_${os}-${arch}.tar.gz"
url="https://github.com/ipfs/kubo/releases/download/${VER}/${archive}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
echo "Downloading $url"
curl -fL --retry 3 -o "$tmp/kubo.tgz" "$url"
tar -xzf "$tmp/kubo.tgz" -C "$tmp"
install -m 755 "$tmp/kubo/ipfs" "$DEST/ipfs"
echo "Installed $("$DEST/ipfs" version) to $DEST/ipfs"
echo "Next: make demo-up"
