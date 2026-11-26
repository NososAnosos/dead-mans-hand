#!/usr/bin/env bash
# Phase 2 exit rehearsal on Base Sepolia (84532). Testnet only.
# Uses this repo's .venv (web3, solc) and imports the kbird envelope manager
# from the sibling kbird-wallet checkout. The repo comes first on the path.
set -eu
cd "$(dirname "$0")"
wallet_repo="${KBIRD_WALLET_DIR:-$HOME/Projects/crypto/kbird-wallet}"
PYTHONPATH="$PWD:$wallet_repo" exec .venv/bin/python -m scripts.live_rehearsal "$@"
