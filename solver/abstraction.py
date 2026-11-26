"""Card and bet-size abstraction for the Hold'em blueprint.

Preflop hands collapse to the 169 canonical classes (``AKs``, ``QQ``,
``72o``). Postflop hands collapse to equity buckets: win probability against
one uniformly random holding on the current board, in equal-width bins.
Flop and turn equities are sampled with a generator seeded from the
(hole, board) pair, so a given situation always lands in the same bucket.

The bet menu is the restricted tree the blueprint may express: fold,
check/call, a pot-sized bet or raise clamped to the legal range, and all-in.
"""

import hashlib
import random
from functools import lru_cache

from engine.cards import RANK_VALUE, evaluate7

BUCKETS = 8
ROLLOUTS = 60


def preflop_key(hole) -> str:
    (r1, s1), (r2, s2) = ((c[0], c[1]) for c in hole)
    if RANK_VALUE[r1] < RANK_VALUE[r2]:
        r1, r2, s1, s2 = r2, r1, s2, s1
    if r1 == r2:
        return f"{r1}{r2}"
    return f"{r1}{r2}{'s' if s1 == s2 else 'o'}"


@lru_cache(maxsize=None)
def _equity(hole: tuple, board: tuple) -> float:
    known = set(hole) | set(board)
    deck = [f"{r}{s}" for s in "shdc" for r in "23456789TJQKA" if f"{r}{s}" not in known]
    # Stable across processes: Python's hash() is salted per process.
    seed = int.from_bytes(hashlib.sha256(
        ("|".join(hole) + "/" + "|".join(board)).encode()).digest()[:8], "big")
    rng = random.Random(seed)
    wins = ties = 0
    for _ in range(ROLLOUTS):
        sample = rng.sample(deck, 2 + 5 - len(board))
        full_board = [*board, *sample[2:]]
        mine = evaluate7([*hole, *full_board])
        theirs = evaluate7([sample[0], sample[1], *full_board])
        if mine > theirs:
            wins += 1
        elif mine == theirs:
            ties += 1
    return (wins + ties / 2) / ROLLOUTS


def bucket(hole, board, buckets: int = BUCKETS) -> str:
    """The infoset card key: canonical class preflop, equity bin postflop."""
    if not board:
        return preflop_key(sorted(hole, reverse=True))
    equity = _equity(tuple(sorted(hole)), tuple(board))
    return f"eq{min(int(equity * buckets), buckets - 1)}"


def menu(can_check, call_amount, raise_to_range, wager_type, can_all_in, pot, current_bet):
    """Abstract actions as (label, payload) pairs, pruned to legality.

    Payloads use the gateway's absolute-total wager convention; the trainer
    maps the same labels onto engine actions.
    """
    actions = []
    if call_amount > 0:
        actions.append(("f", {"action": "fold"}))
    actions.append(("c", {"action": "check" if can_check else "call"}))
    if raise_to_range:
        lo, hi = raise_to_range
        target = min(max(current_bet + max(pot, 1), lo), hi)
        if not can_all_in or target < hi:
            actions.append(("p", {"action": wager_type, "amount": target}))
    if can_all_in:
        actions.append(("a", {"action": "all_in"}))
    return actions
