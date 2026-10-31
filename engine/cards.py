"""Card model and 7-card high-hand evaluator."""

from __future__ import annotations

from itertools import combinations
from typing import Iterable, Sequence

RANKS = "23456789TJQKA"
SUITS = "shdc"
RANK_VALUE = {r: i for i, r in enumerate(RANKS, start=2)}

# Suit-major: s, h, d, c; ranks ascending within suit.
CANONICAL_DECK: list[str] = [f"{r}{s}" for s in SUITS for r in RANKS]

# Hand categories (higher is stronger).
CAT_HIGH = 0
CAT_PAIR = 1
CAT_TWO_PAIR = 2
CAT_TRIPS = 3
CAT_STRAIGHT = 4
CAT_FLUSH = 5
CAT_FULL_HOUSE = 6
CAT_QUADS = 7
CAT_STRAIGHT_FLUSH = 8


def _parse(card: str) -> tuple[int, str]:
    if len(card) != 2 or card[0] not in RANK_VALUE or card[1] not in SUITS:
        raise ValueError(f"invalid card: {card!r}")
    return RANK_VALUE[card[0]], card[1]


def _straight_high(ranks: Sequence[int]) -> int | None:
    """Return high card of a 5-card straight, or None. Wheel high is 5."""
    uniq = sorted(set(ranks))
    if len(uniq) != 5:
        return None
    if uniq == [2, 3, 4, 5, 14]:
        return 5
    if uniq[-1] - uniq[0] == 4:
        return uniq[-1]
    return None


def evaluate5(cards5: Sequence[str]) -> tuple:
    """Comparable key for exactly five cards. Larger is stronger."""
    parsed = [_parse(c) for c in cards5]
    ranks = [r for r, _ in parsed]
    suits = [s for _, s in parsed]
    rank_counts: dict[int, int] = {}
    for r in ranks:
        rank_counts[r] = rank_counts.get(r, 0) + 1
    by_count = sorted(
        rank_counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True
    )
    counts = [c for _, c in by_count]
    ordered = [r for r, _ in by_count]
    is_flush = len(set(suits)) == 1
    straight_hi = _straight_high(ranks)

    if is_flush and straight_hi is not None:
        return (CAT_STRAIGHT_FLUSH, straight_hi)
    if counts == [4, 1]:
        return (CAT_QUADS, ordered[0], ordered[1])
    if counts == [3, 2]:
        return (CAT_FULL_HOUSE, ordered[0], ordered[1])
    if is_flush:
        return (CAT_FLUSH, *sorted(ranks, reverse=True))
    if straight_hi is not None:
        return (CAT_STRAIGHT, straight_hi)
    if counts == [3, 1, 1]:
        kickers = sorted(ordered[1:], reverse=True)
        return (CAT_TRIPS, ordered[0], *kickers)
    if counts == [2, 2, 1]:
        pairs = sorted(ordered[:2], reverse=True)
        return (CAT_TWO_PAIR, pairs[0], pairs[1], ordered[2])
    if counts == [2, 1, 1, 1]:
        kickers = sorted(ordered[1:], reverse=True)
        return (CAT_PAIR, ordered[0], *kickers)
    return (CAT_HIGH, *sorted(ranks, reverse=True))


def evaluate7(cards7: Sequence[str]) -> tuple:
    """Best-of-7 comparable key. Larger is stronger."""
    if len(cards7) != 7:
        raise ValueError(f"evaluate7 expects 7 cards, got {len(cards7)}")
    best: tuple | None = None
    for five in combinations(cards7, 5):
        key = evaluate5(five)
        if best is None or key > best:
            best = key
    assert best is not None
    return best


def best_five(cards7: Sequence[str]) -> list[str]:
    """Return one 5-card combination that realizes evaluate7."""
    if len(cards7) != 7:
        raise ValueError(f"best_five expects 7 cards, got {len(cards7)}")
    best_key: tuple | None = None
    best_cards: list[str] | None = None
    for five in combinations(cards7, 5):
        key = evaluate5(five)
        if best_key is None or key > best_key:
            best_key = key
            best_cards = list(five)
    assert best_cards is not None
    return best_cards


def validate_cards(cards: Iterable[str]) -> None:
    seen: set[str] = set()
    for c in cards:
        _parse(c)
        if c in seen:
            raise ValueError(f"duplicate card: {c}")
        seen.add(c)
