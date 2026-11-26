"""Operator entry points for the Base Sepolia (84532) testnet deployment. Run with -m from the repo root."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_ENV = REPO / ".env"


def fail(message: str, code: int = 1) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(code)
