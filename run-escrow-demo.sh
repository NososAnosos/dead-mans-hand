#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
wallet_repo="${KBIRD_WALLET_DIR:-$HOME/Projects/crypto/kbird-wallet}"
PYTHONPATH="$wallet_repo" exec "$wallet_repo/.venv/bin/python" -m escrow.rehearsal "$@"
