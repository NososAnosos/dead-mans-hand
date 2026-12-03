"""Auth session store for Dead Man's Hand.

Two doors:
  - Wallet door: a verified SIWE signature (via gateway/siwe.py) binds a
    session to the signer's checksummed address.
  - Demo door: a no-signature session bound to the demo wallet address loaded
    from the project .env file.

Sessions are keyed by a secrets-module token and held in process memory.
A process restart clears all sessions; this is a known limit for this slice.

Do NOT confuse this module with gateway/session.py, which is the table
session (hands, clock, blinds).  This module is auth only.
"""

import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from gateway.siwe import verify_message

# ---------------------------------------------------------------------------
# Session lifetime constants
# ---------------------------------------------------------------------------

DEMO_SESSION_MINUTES: int = 240   # 4 hours
WALLET_SESSION_MINUTES: int = 1440  # 24 hours

_DEMO_TTL = DEMO_SESSION_MINUTES * 60
_WALLET_TTL = WALLET_SESSION_MINUTES * 60

# ---------------------------------------------------------------------------
# .env loading (follows the pattern in escrow/chain.py)
# ---------------------------------------------------------------------------

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def _load_demo_address() -> str:
    """Read DMH_DEMO_ADDRESS from the project .env file.

    Returns the checksummed address string, or raises KeyError if the file
    is missing or the key is absent.
    """
    path = _ENV_PATH
    if not path.exists():
        raise KeyError(f"{path} not found; DMH_DEMO_ADDRESS is not set")
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").strip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    addr = values.get("DMH_DEMO_ADDRESS", "")
    if not addr:
        raise KeyError("DMH_DEMO_ADDRESS is not set in .env")
    return addr


# ---------------------------------------------------------------------------
# Session dataclass
# ---------------------------------------------------------------------------

@dataclass
class AuthSession:
    token: str = field(repr=False)
    address: str           # checksummed Ethereum address
    is_demo: bool
    expires_at: float      # Unix timestamp

    def is_expired(self) -> bool:
        return time.time() >= self.expires_at


# ---------------------------------------------------------------------------
# In-memory store
# ---------------------------------------------------------------------------

_store: dict[str, AuthSession] = {}

# Handoff codes: a short, single-use ticket an agent can hand its operator so
# the operator opens the page already signed in as the agent's wallet. A code
# only ever mints a session for the wallet that asked for it, so it cannot be
# used to take over anyone else's seat.
_handoffs: dict[str, dict] = {}
_HANDOFF_TTL = 600.0          # ten minutes to follow the link
_HANDOFF_MAX = 200            # keep the store bounded


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def create_wallet_session(message: str, signature: str) -> AuthSession:
    """Verify a SIWE message+signature and return a new 24-hour session.

    Raises gateway.siwe.SiweError on any verification failure.
    """
    address = verify_message(message, signature)
    token = secrets.token_urlsafe(32)
    session = AuthSession(
        token=token,
        address=address,
        is_demo=False,
        expires_at=time.time() + _WALLET_TTL,
    )
    _store[token] = session
    return session


def create_demo_session() -> AuthSession:
    """Return a new 4-hour demo session bound to the demo wallet address."""
    address = _load_demo_address()
    token = secrets.token_urlsafe(32)
    session = AuthSession(
        token=token,
        address=address,
        is_demo=True,
        expires_at=time.time() + _DEMO_TTL,
    )
    _store[token] = session
    return session


def get_session(token: str) -> AuthSession | None:
    """Return the session for *token*, or None if unknown or expired.

    Expired sessions are removed from the store on lookup.
    """
    session = _store.get(token)
    if session is None:
        return None
    if session.is_expired():
        del _store[token]
        return None
    return session


def create_handoff(address: str) -> tuple[str, float]:
    """Mint a single-use code that opens the page signed in as *address*.

    Returns (code, seconds_until_expiry). The code is not a credential for the
    agent's own seat token: it only grants a page session for the same wallet,
    which is exactly what the wallet holder already has.
    """
    now = time.time()
    for code in [c for c, h in _handoffs.items() if h["expires_at"] <= now]:
        _handoffs.pop(code, None)
    while len(_handoffs) >= _HANDOFF_MAX:
        _handoffs.pop(next(iter(_handoffs)))
    code = secrets.token_urlsafe(24)
    _handoffs[code] = {"address": address, "expires_at": now + _HANDOFF_TTL, "used": False}
    return code, _HANDOFF_TTL


def redeem_handoff(code: str) -> AuthSession | None:
    """Exchange a handoff code for a 24-hour session bound to its wallet."""
    entry = _handoffs.get(code) if isinstance(code, str) else None
    if entry is None or entry["used"] or entry["expires_at"] <= time.time():
        return None
    entry["used"] = True
    token = secrets.token_urlsafe(32)
    session = AuthSession(token=token, address=entry["address"], is_demo=False,
                          expires_at=time.time() + _WALLET_TTL)
    _store[token] = session
    return session


def _clear_all() -> None:
    """Remove all sessions and handoffs.  For test isolation only."""
    _store.clear()
    _handoffs.clear()
