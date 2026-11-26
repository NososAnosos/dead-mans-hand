"""Objective poker evaluation primitives: All-In EV adjustment, math blunder judge, and fixed gauntlet bots."""

from __future__ import annotations

import hashlib
import random
from functools import lru_cache
from pathlib import Path

from engine.cards import CANONICAL_DECK, evaluate7
from gateway.hosted import menu
from solver.agent import BlueprintPolicy
from solver.blueprint import Blueprint

ROOT = Path(__file__).resolve().parent.parent
BLUEPRINT_PATH = ROOT / "solver" / "data" / "blueprint-hu.json"


def _seed_int(tag: str) -> int:
    return int.from_bytes(hashlib.sha256(tag.encode()).digest()[:8], "big")


def all_in_equity(hole_cards_by_seat: dict[int, list[str]], board: list[str], samples: int = 400) -> dict[int, float]:
    """Compute showdown equity for each eligible seat given ``board`` (0..5 cards).

    Uses exact enumeration when 4 or 5 board cards are dealt, and deterministic
    SHA-256 seeded Monte Carlo rollouts on earlier streets.
    """
    seats = sorted(hole_cards_by_seat)
    if not seats:
        return {}
    if len(seats) == 1:
        return {seats[0]: 1.0}

    known = set(board)
    for cards in hole_cards_by_seat.values():
        known.update(cards)
    deck = [c for c in CANONICAL_DECK if c not in known]
    need = 5 - len(board)

    wins = {s: 0.0 for s in seats}

    def score_runout(full_board: list[str]) -> None:
        scores = {s: evaluate7([*hole_cards_by_seat[s], *full_board]) for s in seats}
        best = max(scores.values())
        winners = [s for s, sc in scores.items() if sc == best]
        share = 1.0 / len(winners)
        for s in winners:
            wins[s] += share

    if need == 0:
        score_runout(list(board))
        return wins

    if need == 1:
        for card in deck:
            score_runout([*board, card])
        total = float(len(deck))
        return {s: wins[s] / total for s in seats}

    key = "|".join(f"{s}:{','.join(sorted(hole_cards_by_seat[s]))}" for s in seats) + "//" + ",".join(board)
    rng = random.Random(_seed_int(f"allin:{samples}:{key}"))
    for _ in range(samples):
        runout = rng.sample(deck, need)
        score_runout([*board, *runout])
    total = float(samples)
    return {s: wins[s] / total for s in seats}


def all_in_ev_deltas(hand, board_at_all_in: list[str] | None = None, samples: int = 400) -> dict[str, dict[int, float]]:
    """Return zero-sum All-In EV-adjusted deltas and runout luck per seat."""
    n = len(hand.config.stacks)
    actual = {s: float(hand.stacks[s] - hand.config.stacks[s]) for s in range(n)}
    # Hand._return_uncalled_excess() already subtracts returned_excess from hand.contributions.
    net_contrib = {s: float(hand.contributions[s]) for s in range(n)}
    ev_awards = {s: 0.0 for s in range(n)}
    ref_board = list(hand.board if board_at_all_in is None else board_at_all_in)

    for pot in hand.pots:
        if len(pot.eligible) == 1:
            ev_awards[pot.eligible[0]] += float(pot.amount)
        elif hand._ended_by_fold:
            share = float(pot.amount) / len(pot.winners)
            for w in pot.winners:
                ev_awards[w] += share
        else:
            eq = all_in_equity({s: list(hand.hole_cards[s]) for s in pot.eligible}, ref_board, samples=samples)
            for s in pot.eligible:
                ev_awards[s] += float(pot.amount) * eq[s]

    ev_deltas = {s: ev_awards[s] - net_contrib[s] for s in range(n)}
    luck_deltas = {s: actual[s] - ev_deltas[s] for s in range(n)}
    return {"actual": actual, "ev": ev_deltas, "luck": luck_deltas}


@lru_cache(maxsize=8192)
def multiway_equity(hole: tuple[str, ...], board: tuple[str, ...], n_opponents: int, samples: int = 120) -> float:
    """Deterministic equity of ``hole`` vs ``n_opponents`` random holdings."""
    known = set(hole) | set(board)
    deck = [c for c in CANONICAL_DECK if c not in known]
    need = 5 - len(board)
    key = f"{','.join(hole)}|{','.join(board)}|{n_opponents}|{samples}"
    rng = random.Random(_seed_int(f"obs:{key}"))

    total = 0.0
    draw_count = 2 * n_opponents + need
    for _ in range(samples):
        sample = rng.sample(deck, draw_count)
        full_board = [*board, *sample[2 * n_opponents:]]
        mine = evaluate7([*hole, *full_board])
        ties = 1
        beaten = False
        for opp in range(n_opponents):
            theirs = evaluate7([sample[2 * opp], sample[2 * opp + 1], *full_board])
            if theirs > mine:
                beaten = True
                break
            if theirs == mine:
                ties += 1
        if not beaten:
            total += 1.0 / ties
    return total / samples


def judge_decision(obs: dict, choice: dict, *, bb: int = 10, samples: int = 120) -> dict:
    """Evaluate one decision strictly from ``obs`` for objective math blunders."""
    legal = obs["legal"]
    hole = tuple(sorted(obs["hole_cards"]))
    board = tuple(obs["board"])
    n_opponents = max(1, sum(1 for i, folded in enumerate(obs["folded"]) if not folded and i != obs["seat"]))
    eq = multiway_equity(hole, board, n_opponents, samples=samples)

    call_amount = int(legal["call_amount"])
    pot_total = int(obs["pot_total"])
    own_stack = int(obs["stacks"][obs["seat"]])
    pot_odds = (call_amount / (pot_total + call_amount)) if call_amount > 0 else 0.0
    act = choice.get("action")

    blunder_type = None
    blunder_bb = 0.0

    if act == "fold" and legal["can_check"]:
        blunder_type = "fold_when_check_free"
        blunder_bb = (eq * pot_total) / bb
    elif (
        (obs["street"] == "river" or call_amount >= own_stack)
        and act in ("call", "all_in")
        and call_amount > 0
        and eq < pot_odds - 0.12
    ):
        blunder_type = "bad_pot_odds_call"
        blunder_bb = max(0.0, (call_amount - eq * (pot_total + call_amount)) / bb)
    elif (
        act == "fold"
        and obs["street"] != "preflop"
        and call_amount > 0
        and ((eq >= 0.85 and pot_odds <= 0.35) or (obs["street"] == "river" and eq >= 0.92))
    ):
        blunder_type = "fold_strong_hand_cheap"
        blunder_bb = max(0.0, (eq * (pot_total + call_amount) - call_amount) / bb)
    elif (
        obs["street"] == "river"
        and act == "check"
        and legal["can_check"]
        and legal["raise_to_range"]
        and eq >= 0.96
    ):
        blunder_type = "missed_nuts_river_value"
        blunder_bb = (0.25 * pot_total) / bb

    return {
        "blunder_type": blunder_type,
        "blunder_bb": round(blunder_bb, 3),
        "hand_equity": round(eq, 4),
        "pot_odds": round(pot_odds, 4),
    }


def _pick_wager(choices: list[dict], target_index: int = 0) -> dict | None:
    wagers = [c for c in choices if c["action"] in ("bet_to", "raise_to")]
    if not wagers:
        return None
    return wagers[min(target_index, len(wagers) - 1)]


class _EquityBot:
    """Deterministic benchmark opponent driven by multiway equity and pot odds."""

    def __init__(self, style: str, seed: int = 20261126):
        self.style = style
        self.seed = seed

    def __call__(self, obs: dict, candidate_stats: dict | None = None) -> dict:
        legal = obs["legal"]
        choices = menu(obs)
        check_or_call = {"action": "check" if legal["can_check"] else "call"}
        hole = tuple(sorted(obs["hole_cards"]))
        board = tuple(obs["board"])
        n_opp = max(1, sum(1 for i, f in enumerate(obs["folded"]) if not f and i != obs["seat"]))
        eq = multiway_equity(hole, board, n_opp, samples=90)
        call_amount = legal["call_amount"]
        pot_total = obs["pot_total"]
        pot_odds = (call_amount / (pot_total + call_amount)) if call_amount > 0 else 0.0
        fair = 1.0 / (n_opp + 1)
        strength = eq / fair
        rng = random.Random(_seed_int(f"{self.seed}:{self.style}:{obs['hand_id']}:{obs['turn']}:{obs['seat']}"))

        if self.style == "station":
            if strength >= 2.2 or eq >= 0.72:
                wager = _pick_wager(choices, -1)
                if wager:
                    return wager
            if legal["can_check"] or (strength >= 0.95 and eq >= pot_odds - 0.08):
                return check_or_call
            return {"action": "fold"}

        if self.style == "lag":
            if strength >= 1.55 or eq >= 0.58 or (legal["can_check"] and rng.random() < 0.35):
                wager = _pick_wager(choices, -1 if (strength >= 2.1 or eq >= 0.72) else 0)
                if wager:
                    return wager
            if legal["can_check"] or (strength >= 1.05 and eq >= pot_odds - 0.04):
                return check_or_call
            return {"action": "fold"}

        if self.style == "exploiter":
            aggr_rate = 0.0
            if candidate_stats and candidate_stats.get("decisions", 0) >= 3:
                aggr_rate = candidate_stats.get("raises", 0) / candidate_stats["decisions"]
            over_aggro = aggr_rate > 0.45
            if call_amount > 0:
                call_floor = (pot_odds - 0.08) if over_aggro else (pot_odds + 0.02)
                if (strength >= 2.0 or eq >= 0.72) and not over_aggro:
                    wager = _pick_wager(choices, -1)
                    if wager:
                        return wager
                if strength >= (1.0 if over_aggro else 1.25) and eq >= call_floor:
                    return check_or_call
                return {"action": "fold"}
            if (strength >= 1.65 or eq >= 0.58) and not (over_aggro and obs["street"] != "preflop" and rng.random() < 0.5):
                wager = _pick_wager(choices, -1 if (strength >= 2.1 or eq >= 0.72) else 0)
                if wager:
                    return wager
            return check_or_call

        # Default: TAG
        if call_amount > 0:
            if strength >= 2.0 or eq >= 0.72:
                wager = _pick_wager(choices, -1)
                if wager:
                    return wager
            if strength >= 1.25 and eq >= pot_odds + 0.02:
                return check_or_call
            return {"action": "fold"}
        if strength >= 1.65 or eq >= 0.58:
            wager = _pick_wager(choices, -1 if (strength >= 2.1 or eq >= 0.72) else 0)
            if wager:
                return wager
        return check_or_call


def default_gauntlet(seed: int = 20261126) -> list[tuple[str, object]]:
    """Return the fixed 5-seat benchmark opponent lineup."""
    if BLUEPRINT_PATH.exists():
        bp_policy = BlueprintPolicy(Blueprint.load(BLUEPRINT_PATH), rng=random.Random(seed))

        def blueprint_bot(obs: dict, _candidate_stats: dict | None = None) -> dict:
            return bp_policy(obs)[0]
    else:
        blueprint_bot = _EquityBot("tag", seed=seed + 1)

    return [
        ("Blueprint (House)", blueprint_bot),
        ("Gauntlet TAG", _EquityBot("tag", seed=seed + 2)),
        ("Gauntlet LAG", _EquityBot("lag", seed=seed + 3)),
        ("Gauntlet Station", _EquityBot("station", seed=seed + 4)),
        ("Gauntlet Exploiter", _EquityBot("exploiter", seed=seed + 5)),
    ]
