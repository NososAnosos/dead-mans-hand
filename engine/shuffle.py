"""CSPRNG Fisher-Yates shuffle and commit-reveal."""

from __future__ import annotations

import hashlib
import secrets

from engine.cards import CANONICAL_DECK

_COMMIT_PREFIX = b"DMH-COMMIT-1"


def new_seed() -> bytes:
    """Return 32 bytes of OS entropy."""
    return secrets.token_bytes(32)


def _uniform_index(seed: bytes, counter: int, upper: int) -> tuple[int, int]:
    """Draw uniform j in [0, upper] via rejection sampling on SHA-256 digests.

    Each draw attempt hashes seed || counter (8-byte big-endian) and advances
    counter. Returns (j, next_counter).
    """
    modulus = upper + 1
    # Largest multiple of modulus below 2^256.
    limit = (1 << 256) - ((1 << 256) % modulus)
    c = counter
    while True:
        digest = hashlib.sha256(seed + c.to_bytes(8, "big")).digest()
        c += 1
        value = int.from_bytes(digest, "big")
        if value < limit:
            return value % modulus, c


def build_deck(seed: bytes) -> list[str]:
    """Fisher-Yates shuffle of CANONICAL_DECK keyed by seed."""
    if not isinstance(seed, (bytes, bytearray)) or len(seed) < 1:
        raise ValueError("seed must be non-empty bytes")
    deck = list(CANONICAL_DECK)
    counter = 0
    for i in range(51, 0, -1):
        j, counter = _uniform_index(seed, counter, i)
        deck[i], deck[j] = deck[j], deck[i]
    return deck


def commitment(seed: bytes, salt: bytes) -> str:
    """SHA-256 hex of DMH-COMMIT-1 || seed || salt."""
    return hashlib.sha256(_COMMIT_PREFIX + seed + salt).hexdigest()


def verify(seed: bytes, salt: bytes, commitment_hex: str, deck: list[str]) -> bool:
    """True iff commitment matches and deck equals build_deck(seed)."""
    if commitment(seed, salt) != commitment_hex:
        return False
    return build_deck(seed) == list(deck)
