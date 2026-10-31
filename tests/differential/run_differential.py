"""Differential harness: our engine vs PokerKit 0.7.7."""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pokerkit import Automation, Card, Mode, NoLimitTexasHoldem
from pokerkit.hands import StandardHighHand

from engine.actions import AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.cards import CANONICAL_DECK, evaluate7
from engine.engine import Hand, HandConfig
from engine.shuffle import build_deck

AUTOS = (
    Automation.ANTE_POSTING,
    Automation.BLIND_OR_STRADDLE_POSTING,
    Automation.BET_COLLECTION,
    Automation.CHIPS_PULLING,
    Automation.CHIPS_PUSHING,
    Automation.HAND_KILLING,
    Automation.HOLE_CARDS_SHOWING_OR_MUCKING,
    # Without this, Mode.CASH_GAME stalls on all-in runout selection and never
    # burns/deals the remaining board, so pots never push.
    Automation.RUNOUT_COUNT_SELECTION,
)

SB_CHIPS = 5
BB_CHIPS = 10


def sb_seat_for(n: int, button: int) -> int:
    if n == 2:
        return button
    return (button + 1) % n


def to_pk(seat: int, sb_seat: int, n: int) -> int:
    """Map our seat index to PokerKit player index.

    PokerKit seats blinds at indices 0,1,... except heads-up, where it inverts:
    player 0 posts the big blind and player 1 posts the small blind / button.
    """
    if n == 2:
        bb_seat = (sb_seat + 1) % 2
        return (seat - bb_seat) % 2
    return (seat - sb_seat) % n


def from_pk(pk: int, sb_seat: int, n: int) -> int:
    if n == 2:
        bb_seat = (sb_seat + 1) % 2
        return (pk + bb_seat) % 2
    return (pk + sb_seat) % n


def engine_deck_from_canonical(L: list[str], n: int) -> list[str]:
    """Map PokerKit's burn-aware layout to our no-burn 52-card engine deck.

    PokerKit L layout: 2n holes, burn, flop(3), burn, turn, burn, river, stub.
    Engine deals holes+board+stub with no burns. Build that prefix from L by
    skipping burn indices, then append the three burn cards so len == 52.
    """
    burn_idxs = {2 * n, 2 * n + 4, 2 * n + 6}
    dealt = [c for i, c in enumerate(L) if i not in burn_idxs]
    burns = [L[i] for i in sorted(burn_idxs)]
    return dealt + burns


def create_pokerkit_state(stacks_pk: list[int], n: int) -> Any:
    return NoLimitTexasHoldem.create_state(
        AUTOS,
        False,
        0,
        (SB_CHIPS, BB_CHIPS),
        BB_CHIPS,
        tuple(stacks_pk),
        n,
        mode=Mode.CASH_GAME,
    )


def sync_deal_holes(st: Any, L: list[str], n: int, sb_seat: int) -> int:
    """Deal holes to PokerKit.

    L[0:2n] is engine order: SB-first clockwise, two rounds. PokerKit player
    indices match that for n>=3 (pk0=SB), but HU is inverted (pk0=BB), so map
    each pk through from_pk before picking the card.
    """
    holes: list[list[str]] = [[] for _ in range(n)]
    pos = 0
    for _round in range(2):
        for k in range(n):
            seat = (sb_seat + k) % n
            holes[seat].append(L[pos])
            pos += 1
    for r in range(2):
        for pk in range(n):
            seat = from_pk(pk, sb_seat, n)
            st.deal_hole(Card.parse(holes[seat][r]), pk)
    return pos


def catch_up_boards(st: Any, L: list[str], pos: int, dealt_board: int, target: int) -> tuple[int, int]:
    """Burn+deal PokerKit board streets until dealt_board == target."""
    while dealt_board < target:
        if not getattr(st, "card_burning_status", False):
            break
        need = 3 if dealt_board == 0 else 1
        st.burn_card(L[pos])
        pos += 1
        st.deal_board("".join(L[pos : pos + need]))
        pos += need
        dealt_board += need
    return pos, dealt_board


def action_name(action: Any) -> str:
    if isinstance(action, Fold):
        return "fold"
    if isinstance(action, Check):
        return "check"
    if isinstance(action, Call):
        return "call"
    if isinstance(action, BetTo):
        return f"bet_to:{action.amount}"
    if isinstance(action, RaiseTo):
        return f"raise_to:{action.amount}"
    if isinstance(action, AllIn):
        return "all_in"
    return repr(action)


def _raise_uncalled_only(hand: Hand, seat: int) -> bool:
    """True when no other live player can put more than the current bet.

    PokerKit forbids completes/bets/raises in that case (any extra chips would
    only come back as uncalled excess). Matches State._verify_completion...
    """
    current = hand._current_bet
    for i in range(hand._n):
        if i == seat or hand._folded[i]:
            continue
        if hand.stacks[i] + hand._street_contrib[i] > current:
            return False
    return True


def choose_action(rng: random.Random, hand: Hand) -> Any:
    legal = hand.legal_actions()
    assert legal is not None
    seat = hand.actor
    assert seat is not None
    # Align with PokerKit: no raise when it would only create uncalled excess.
    can_raise = legal.can_raise and not _raise_uncalled_only(hand, seat)

    if legal.can_check:
        r = rng.random()
        if can_raise and r >= 0.45 and r < 0.70:
            return _pick_open_size(rng, hand, legal)
        return Check()

    # Facing a bet.
    if not can_raise:
        r = rng.random()
        if legal.call_amount <= 0:
            return Check()
        # Short-of-call or call-only (no raise rights).
        if legal.call_amount >= hand.stacks[seat]:
            return Fold() if r < 0.20 else AllIn()
        if r < 0.80:
            return Call()
        return Fold()

    r = rng.random()
    if r < 0.55:
        return Call() if legal.call_amount > 0 else Check()
    if r < 0.70:
        return Fold()
    return _pick_raise_size(rng, hand, legal)


def _pick_open_size(rng: random.Random, hand: Hand, legal: Any) -> Any:
    min_to = legal.min_raise_to
    max_to = legal.max_raise_to
    assert min_to is not None
    if max_to < min_to:
        return AllIn()
    pot = max(sum(hand.contributions), min_to)
    inc = max(1, min_to - hand._current_bet) if hand._current_bet else min_to
    candidates = [min_to, min(max_to, pot), min(max_to, min_to + inc), max_to]
    amount = rng.choice([c for c in candidates if min_to <= c <= max_to])
    if amount >= max_to:
        return AllIn()
    return BetTo(amount)


def _pick_raise_size(rng: random.Random, hand: Hand, legal: Any) -> Any:
    min_to = legal.min_raise_to
    max_to = legal.max_raise_to
    assert min_to is not None
    if max_to < min_to:
        return AllIn()
    inc = max(1, hand._last_full_raise_increment)
    candidates = [min_to, max_to]
    for k in (1, 2, 3):
        v = min_to + k * inc
        if min_to <= v <= max_to:
            candidates.append(v)
    if max_to > min_to:
        candidates.append(rng.randint(min_to, max_to))
    amount = max(min_to, min(max_to, rng.choice(candidates)))
    if amount >= max_to:
        return AllIn()
    return RaiseTo(amount)


def compare_legality(hand: Hand, st: Any, sb_seat: int, n: int) -> str | None:
    our_actor = hand.actor
    pk_actor = st.actor_index
    if our_actor is None and pk_actor is None:
        return None
    if our_actor is None or pk_actor is None:
        return f"actor mismatch: ours={our_actor} pk={pk_actor}"
    expected_pk = to_pk(our_actor, sb_seat, n)
    if pk_actor != expected_pk:
        return (
            f"actor mismatch: seat {our_actor}->pk {expected_pk}, pk={pk_actor}"
        )

    legal = hand.legal_actions()
    assert legal is not None
    pk_call = st.checking_or_calling_amount
    if pk_call is None:
        pk_call = 0
    if legal.can_check != (pk_call == 0):
        return f"can_check mismatch ours={legal.can_check} pk_call={pk_call}"
    if not legal.can_check and legal.call_amount != pk_call:
        return f"call_amount mismatch ours={legal.call_amount} pk={pk_call}"

    pk_min = st.min_completion_betting_or_raising_to_amount
    pk_max = st.max_completion_betting_or_raising_to_amount
    pk_can_raise = pk_min is not None
    our_can_raise = legal.can_raise
    if our_can_raise and not pk_can_raise and _raise_uncalled_only(hand, our_actor):
        # Engine allows the raise (excess returned); PokerKit forbids it.
        our_can_raise = False
    if our_can_raise != pk_can_raise:
        return (
            f"can_raise mismatch ours={legal.can_raise} pk_min={pk_min}"
        )
    if our_can_raise and pk_min is not None:
        if legal.min_raise_to != pk_min:
            return f"min_raise mismatch ours={legal.min_raise_to} pk={pk_min}"
    if our_can_raise and pk_max is not None:
        if legal.max_raise_to != pk_max:
            return f"max_raise mismatch ours={legal.max_raise_to} pk={pk_max}"
    return None


def apply_to_pokerkit(st: Any, action: Any) -> None:
    if isinstance(action, Fold):
        st.fold()
    elif isinstance(action, (Check, Call)):
        st.check_or_call()
    elif isinstance(action, (BetTo, RaiseTo)):
        st.complete_bet_or_raise_to(action.amount)
    elif isinstance(action, AllIn):
        mx = st.max_completion_betting_or_raising_to_amount
        if mx is None:
            st.check_or_call()
        else:
            st.complete_bet_or_raise_to(mx)
    else:
        raise RuntimeError(f"bad action {action}")


def stack_profile(rng: random.Random, n: int, profile: int) -> list[int]:
    bb = BB_CHIPS
    if profile == 0:
        return [100 * bb] * n
    if profile == 1:
        return [40 * bb] * n
    if profile == 2:
        return [25 * bb] * n
    return [rng.randint(20, 200) * bb for _ in range(n)]


def _pk_stacks_our_order(st: Any, sb_seat: int, n: int) -> list[int]:
    pk = list(st.stacks)
    return [pk[to_pk(i, sb_seat, n)] for i in range(n)]


def _disagreement(
    trace_index: int,
    seed_bytes: bytes,
    n: int,
    stacks: list[int],
    button: int,
    L: list[str],
    actions_log: list[dict[str, Any]],
    our_stacks: list[int],
    pk_stacks: list[int],
    note: str,
) -> dict[str, Any]:
    return {
        "trace_index": trace_index,
        "seed": seed_bytes.hex(),
        "config": {
            "players": n,
            "stacks": list(stacks),
            "button": button,
            "blinds": [SB_CHIPS, BB_CHIPS],
        },
        "canonical_deck": list(L),
        "actions": list(actions_log),
        "our_final_stacks": list(our_stacks),
        "pokerkit_final_stacks": list(pk_stacks),
        "note": note,
    }


def run_one_hand(
    trace_index: int,
    master_seed: int,
    player_count: int | None = None,
    players_cycle: list[int] | None = None,
) -> dict[str, Any]:
    rng = random.Random(master_seed + trace_index)
    cycle = players_cycle or [2, 3, 4, 5, 6]
    n = player_count if player_count is not None else cycle[trace_index % len(cycle)]
    profile = (trace_index // len(cycle)) % 4
    stacks = stack_profile(rng, n, profile)
    button = rng.randrange(n)

    seed_bytes = (master_seed.to_bytes(8, "big") + trace_index.to_bytes(8, "big")) * 2
    seed_bytes = seed_bytes[:32]
    L = build_deck(seed_bytes)
    eng_deck = engine_deck_from_canonical(L, n)
    sb_seat = sb_seat_for(n, button)

    pk_stacks = [stacks[from_pk(i, sb_seat, n)] for i in range(n)]
    st = create_pokerkit_state(pk_stacks, n)
    pos = sync_deal_holes(st, L, n, sb_seat)
    dealt_board = 0

    hand = Hand(
        HandConfig(
            player_ids=[f"p{i}" for i in range(n)],
            stacks=list(stacks),
            button=button,
            small_blind=SB_CHIPS,
            big_blind=BB_CHIPS,
        ),
        deck=eng_deck,
        seed=seed_bytes,
    )

    actions_log: list[dict[str, Any]] = []
    disagreement: dict[str, Any] | None = None
    guard = 0

    while not hand.is_complete and guard < 500:
        guard += 1
        pos, dealt_board = catch_up_boards(st, L, pos, dealt_board, len(hand.board))

        if hand.actor is None:
            # Waiting for runout boards on our side; should complete inside apply.
            if len(hand.board) < 5 and not hand.is_complete:
                pos, dealt_board = catch_up_boards(st, L, pos, dealt_board, 5)
            break

        err = compare_legality(hand, st, sb_seat, n)
        if err:
            disagreement = _disagreement(
                trace_index, seed_bytes, n, stacks, button, L, actions_log,
                hand.stacks, _pk_stacks_our_order(st, sb_seat, n), err,
            )
            break

        try:
            action = choose_action(rng, hand)
        except Exception as e:  # noqa: BLE001
            disagreement = _disagreement(
                trace_index, seed_bytes, n, stacks, button, L, actions_log,
                hand.stacks, _pk_stacks_our_order(st, sb_seat, n),
                f"driver error: {e}",
            )
            break

        actions_log.append({"actor": hand.actor, "action": action_name(action)})
        try:
            apply_to_pokerkit(st, action)
            hand.apply(action)
        except Exception as e:  # noqa: BLE001
            disagreement = _disagreement(
                trace_index, seed_bytes, n, stacks, button, L, actions_log,
                list(hand.stacks), _pk_stacks_our_order(st, sb_seat, n),
                f"apply error: {e}",
            )
            break

        pos, dealt_board = catch_up_boards(st, L, pos, dealt_board, len(hand.board))

    if disagreement is None:
        # Finish remaining board cards for PokerKit showdown automation.
        target = max(len(hand.board), 5 if not hand._ended_by_fold else len(hand.board))
        for _ in range(8):
            if dealt_board >= target:
                break
            prev = dealt_board
            pos, dealt_board = catch_up_boards(st, L, pos, dealt_board, target)
            if dealt_board == prev:
                break

        our_stacks = hand.stacks
        pk_out = _pk_stacks_our_order(st, sb_seat, n)
        if our_stacks != pk_out:
            disagreement = _disagreement(
                trace_index, seed_bytes, n, stacks, button, L, actions_log,
                our_stacks, pk_out, "final stacks mismatch",
            )

    if disagreement:
        return {"ok": False, "disagreement": disagreement, "n": n}
    return {"ok": True, "n": n}


def run_evaluator(count: int, seed: int) -> dict[str, int]:
    rng = random.Random(seed)
    mismatches = 0
    for _ in range(count):
        cards = list(CANONICAL_DECK)
        rng.shuffle(cards)
        board = cards[:5]
        h1 = cards[5:7]
        h2 = cards[7:9]
        our1 = evaluate7(h1 + board)
        our2 = evaluate7(h2 + board)
        our_cmp = (our1 > our2) - (our1 < our2)
        board_s = "".join(board)
        pk1 = StandardHighHand.from_game(
            Card.parse(board_s), Card.parse("".join(h1))
        )
        pk2 = StandardHighHand.from_game(
            Card.parse(board_s), Card.parse("".join(h2))
        )
        pk_cmp = (pk1 > pk2) - (pk1 < pk2)
        if our_cmp != pk_cmp:
            mismatches += 1
    return {"comparisons": count, "mismatches": mismatches}


def run_batch(
    hands: int,
    seed: int = 0,
    start: int = 0,
    out: str | Path | None = None,
    players: list[int] | None = None,
    evaluator: int = 0,
) -> dict[str, Any]:
    out_path = Path(out) if out else None
    summary: dict[str, Any] = {
        "hands_run": 0,
        "agreements": 0,
        "disagreements": [],
        "by_player_count": {},
        "seen_traces": [],
    }
    seen: set[int] = set()
    if out_path and out_path.exists():
        summary = json.loads(out_path.read_text())
        seen = set(summary.get("seen_traces", []))
        for d in summary.get("disagreements", []):
            seen.add(d["trace_index"])

    players = players or [2, 3, 4, 5, 6]

    for i in range(hands):
        trace_index = start + i
        if trace_index in seen:
            continue
        result = run_one_hand(trace_index, seed, players_cycle=players)
        n = result["n"]
        summary["hands_run"] = summary.get("hands_run", 0) + 1
        by = summary.setdefault("by_player_count", {})
        bucket = by.setdefault(
            str(n), {"hands": 0, "agreements": 0, "disagreements": 0}
        )
        bucket["hands"] += 1
        if result["ok"]:
            summary["agreements"] = summary.get("agreements", 0) + 1
            bucket["agreements"] += 1
        else:
            summary.setdefault("disagreements", []).append(result["disagreement"])
            bucket["disagreements"] += 1
        seen.add(trace_index)
        summary["seen_traces"] = sorted(seen)
        if out_path:
            out_path.write_text(json.dumps(summary, indent=2))

    if evaluator > 0:
        summary["evaluator"] = run_evaluator(evaluator, seed)
    if out_path:
        out_path.write_text(json.dumps(summary, indent=2))
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="DMH vs PokerKit differential runner")
    p.add_argument("--hands", type=int, default=100)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--out", type=str, default="")
    p.add_argument("--players", type=str, default="")
    p.add_argument("--evaluator", type=int, default=0)
    args = p.parse_args(argv)
    players = [int(x) for x in args.players.split(",")] if args.players else None
    summary = run_batch(
        hands=args.hands,
        seed=args.seed,
        start=args.start,
        out=args.out or None,
        players=players,
        evaluator=args.evaluator,
    )
    print(
        json.dumps(
            {
                "hands_run": summary.get("hands_run"),
                "agreements": summary.get("agreements"),
                "disagreements": len(summary.get("disagreements", [])),
                "evaluator": summary.get("evaluator"),
                "by_player_count": summary.get("by_player_count"),
            },
            indent=2,
        )
    )
    if summary.get("disagreements"):
        print("First disagreement:", file=sys.stderr)
        print(json.dumps(summary["disagreements"][0], indent=2)[:2000], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
