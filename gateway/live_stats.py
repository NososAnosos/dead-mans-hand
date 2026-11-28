"""Live per-address stats store for lobby hands.

Keyed by checksummed Ethereum address.  Each entry records:
  hands_played, hands_won, net_chips, last_played (Unix timestamp).

Demo sessions record only under the single shared aggregate entry for the
demo wallet address (DMH_DEMO_ADDRESS from the project .env).  A demo hand
never creates a per-player entry.

Persistence: spectator/live-stats.json, following the ratings.json pattern.
The spectator static-route table in gateway/spectator.py must include
  "/live-stats.json": ("spectator/live-stats.json", "application/json")
(added in this slice).

Thread safety: a module-level RLock guards all mutations and disk writes.
"""

import json
import os
import time
from pathlib import Path
from threading import RLock

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RETENTION_DAYS: int = 90
_RETENTION_SECONDS: float = RETENTION_DAYS * 86_400.0

ROOT = Path(__file__).resolve().parent.parent
STATS_FILE = ROOT / "spectator" / "live-stats.json"

# ---------------------------------------------------------------------------
# .env loading (follows the pattern in gateway/auth_session.py)
# ---------------------------------------------------------------------------

_ENV_PATH = ROOT / ".env"


def _load_demo_address() -> str:
    """Read DMH_DEMO_ADDRESS from the project .env.

    Returns the address string, or "" if the file or key is absent.
    """
    path = _ENV_PATH
    if not path.exists():
        return ""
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
        if key.strip() == "DMH_DEMO_ADDRESS" and value:
            return value
    return ""


# Loaded once at import time; fallback to empty string in test environments
# that have no .env file.
_DEMO_ADDRESS: str = _load_demo_address()

# ---------------------------------------------------------------------------
# In-memory store
# ---------------------------------------------------------------------------

_lock = RLock()

# address -> {"hands_played": int, "hands_won": int, "net_chips": int,
#              "last_played": float, "is_demo_aggregate": bool}
_entries: dict[str, dict] = {}

_SCHEMA = "dmh.live-stats/1"


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def _load() -> None:
    """Load entries from disk into the in-memory store (called once at import).

    Silently starts empty if the file is absent or unreadable.
    """
    global _entries
    if not STATS_FILE.exists():
        return
    try:
        raw = json.loads(STATS_FILE.read_text(encoding="utf-8"))
        loaded: dict[str, dict] = {}
        for entry in raw.get("entries", []):
            addr = entry.get("address", "")
            if not addr:
                continue
            loaded[addr] = {
                "hands_played": int(entry.get("hands_played", 0)),
                "hands_won": int(entry.get("hands_won", 0)),
                "net_chips": int(entry.get("net_chips", 0)),
                "last_played": float(entry.get("last_played", 0.0)),
                "is_demo_aggregate": bool(entry.get("is_demo_aggregate", False)),
            }
        _entries = loaded
    except (OSError, ValueError, KeyError):
        _entries = {}


def _save() -> None:
    """Write the in-memory store to disk atomically.

    Called with _lock held.  Any OSError is swallowed so a disk failure
    never crashes a live lobby.
    """
    try:
        STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": _SCHEMA,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "entries": [
                {
                    "address": addr,
                    "hands_played": e["hands_played"],
                    "hands_won": e["hands_won"],
                    "net_chips": e["net_chips"],
                    "last_played": e["last_played"],
                    "is_demo_aggregate": e["is_demo_aggregate"],
                }
                for addr, e in _entries.items()
            ],
        }
        tmp = STATS_FILE.with_name(STATS_FILE.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, STATS_FILE)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def record_hand(address: str, is_demo: bool, chips_delta: int, won: bool) -> None:
    """Record one completed hand for *address*.

    If *is_demo* is True the result is merged into the shared aggregate
    entry for the demo wallet address instead.  A demo hand never creates
    a per-player entry.

    *chips_delta* is the signed chip change for this hand (integer).
    *won*         is True if this address won at least one pot.
    """
    target = _DEMO_ADDRESS if is_demo else address

    with _lock:
        if target not in _entries:
            _entries[target] = {
                "hands_played": 0,
                "hands_won": 0,
                "net_chips": 0,
                "last_played": 0.0,
                "is_demo_aggregate": is_demo,
            }
        e = _entries[target]
        e["hands_played"] += 1
        if won:
            e["hands_won"] += 1
        e["net_chips"] += int(chips_delta)
        e["last_played"] = time.time()
        _save()


def prune_stats() -> int:
    """Remove entries whose last_played is older than RETENTION_DAYS days.

    Returns the number of entries removed.
    """
    cutoff = time.time() - _RETENTION_SECONDS
    with _lock:
        stale = [addr for addr, e in _entries.items() if e["last_played"] < cutoff]
        for addr in stale:
            del _entries[addr]
        if stale:
            _save()
    return len(stale)


def delete_address_stats(address: str) -> bool:
    """Remove the stats entry for *address*.

    Returns True if an entry existed and was removed, False if not found.
    The caller (admin/owner endpoint, a later slice) is responsible for
    any authorization check before calling this function.
    """
    with _lock:
        if address not in _entries:
            return False
        del _entries[address]
        _save()
    return True


def get_stats() -> dict:
    """Return a copy of the full stats payload (for tests and diagnostics)."""
    with _lock:
        return {
            "schema": _SCHEMA,
            "entries": [
                {
                    "address": addr,
                    "hands_played": e["hands_played"],
                    "hands_won": e["hands_won"],
                    "net_chips": e["net_chips"],
                    "last_played": e["last_played"],
                    "is_demo_aggregate": e["is_demo_aggregate"],
                }
                for addr, e in _entries.items()
            ],
        }


def _clear_for_test() -> None:
    """Reset the in-memory store.  For test isolation only."""
    with _lock:
        _entries.clear()


# Load persisted entries at import time.
_load()
