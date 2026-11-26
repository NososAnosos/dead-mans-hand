#!/usr/bin/env bash
# Read-only spectator page and feed. With no arguments it replays the committed
# house+guest fixture on http://127.0.0.1:8479/. See docs/SPECTATOR.md.
#   ./run-spectator.sh --loop
#   ./run-spectator.sh --replay docs/fixtures/phase-3-hu-transcript.json
#   ./run-spectator.sh --live "$(mktemp -d)/seats" --agents house guest
set -euo pipefail
cd "$(dirname "$0")"
exec .venv/bin/python -m gateway.spectator "$@"
