"""Objective multi-deal gauntlet judge: evaluates profiles against fixed benchmark bots."""

import argparse
import hashlib
import json
import math
import os
import time
from pathlib import Path

from engine.engine import Hand, HandConfig
from gateway.hosted import model_choice
from gateway.session import Reject, Session
from scripts.run_hydrogen_table import PERSONAS
from solver.judge import all_in_ev_deltas, default_gauntlet, judge_decision


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def run_gauntlet(
    profiles: list[tuple[str, str]] | None = None,
    *,
    deals: int = 2,
    model: str = "gemini-4-hydrogen-medium",
    model_port: int = 18933,
    seconds: float = 30.0,
    seed_base: int = 20261126,
    chat_enabled: bool = False,
    out_path: Path | None = Path("/tmp/dmh-judge-results.json"),
    chooser=model_choice,
    verbose: bool = True,
) -> dict:
    """Evaluate each candidate profile over ``deals`` mirrored rotations vs 5 fixed bots."""
    candidates = list(profiles) if profiles is not None else list(PERSONAS)
    started = time.monotonic()
    entries = []

    for name, prompt in candidates:
        gauntlet = default_gauntlet(seed=seed_base)
        exploiter_idx = next(i for i, (label, _) in enumerate(gauntlet) if "Exploiter" in label)
        raw_deltas: list[float] = []
        ev_deltas: list[float] = []
        deal_ev_chips: dict[int, float] = {}
        exploiter_ev_deltas: list[float] = []
        blunder_breakdown: dict[str, int] = {}
        blunder_count = 0
        blunder_bb = 0.0
        decisions = 0
        model_ok = 0
        fallbacks: dict[str, int] = {}
        latency_ms_total = 0
        cand_tracker = {"decisions": 0, "raises": 0, "all_ins": 0}

        for deal_idx in range(deals):
            deal_seed = hashlib.sha256(f"dmh-gauntlet-{seed_base}-{deal_idx}".encode()).digest()
            for shift in range(6):
                cand_seat = shift
                seated: list[tuple[str, object]] = []
                bot_cursor = 0
                exploiter_seat = None
                for s in range(6):
                    if s == cand_seat:
                        seated.append((name, None))
                    else:
                        label, bot = gauntlet[bot_cursor]
                        if bot_cursor == exploiter_idx:
                            exploiter_seat = s
                        seated.append((label, bot))
                        bot_cursor += 1
                seat_names = {i: lbl for i, (lbl, _) in enumerate(seated)}

                hand = Hand(HandConfig([str(i) for i in range(6)], [1000] * 6, 0, 5, 10), seed=deal_seed)
                room = Session(6, hands=1, seconds=seconds, fast=True, first_hand=hand)
                board_at_all_in = None

                while not room.done:
                    actor = room.hand.actor
                    if actor is None:
                        room.tick()
                        continue
                    obs = room.observe(actor)
                    if actor == cand_seat:
                        chat_ctx = None
                        if chat_enabled:
                            chat_ctx = room.recent_chat(seat=actor, name=name)
                            chat_ctx["your_name"] = name
                            chat_ctx["seat_names"] = seat_names
                        report = {}
                        choice = chooser(obs, model, model_port, prompt, report, chat_context=chat_ctx)
                        decisions += 1
                        cand_tracker["decisions"] += 1
                        latency_ms_total += int(report.get("latency_ms", 0))
                        outcome = report.get("outcome", "unknown")
                        if outcome == "model":
                            model_ok += 1
                        else:
                            fallbacks[outcome] = fallbacks.get(outcome, 0) + 1
                    else:
                        _, bot = seated[actor]
                        choice = bot(obs, cand_tracker)

                    pre_board = list(room.hand.board)
                    try:
                        room.submit(actor, dict(schema="holdem.act/1", hand_id=obs["hand_id"],
                                                turn=obs["turn"], **choice))
                    except Reject:
                        fallback = {"action": "check" if obs["legal"]["can_check"] else "fold"}
                        if actor == cand_seat:
                            fallbacks["rejected"] = fallbacks.get("rejected", 0) + 1
                        choice = fallback
                        room.submit(actor, dict(schema="holdem.act/1", hand_id=obs["hand_id"],
                                                turn=obs["turn"], **fallback))

                    if board_at_all_in is None:
                        if room.hand.is_complete:
                            if not room.hand._ended_by_fold and len(pre_board) < len(room.hand.board):
                                board_at_all_in = pre_board
                        else:
                            live_non_allin = sum(
                                1 for f, s in zip(room.hand.folded, room.hand.stacks) if not f and s > 0
                            )
                            unfolded = sum(1 for f in room.hand.folded if not f)
                            if unfolded >= 2 and live_non_allin <= 1:
                                board_at_all_in = list(room.hand.board)

                    if actor == cand_seat:
                        act = choice.get("action")
                        if act in ("bet_to", "raise_to", "all_in"):
                            cand_tracker["raises"] += 1
                        if act == "all_in":
                            cand_tracker["all_ins"] += 1
                        verdict = judge_decision(obs, choice)
                        if verdict["blunder_type"]:
                            btype = verdict["blunder_type"]
                            blunder_count += 1
                            blunder_bb += verdict["blunder_bb"]
                            blunder_breakdown[btype] = blunder_breakdown.get(btype, 0) + 1
                        if chat_enabled and report.get("say"):
                            chat_body = {"schema": "holdem.chat/1", "text": report["say"], "name": name}
                            if report.get("to_seat") is not None:
                                chat_body["to_seat"] = report["to_seat"]
                            try:
                                room.post_chat(actor, chat_body)
                            except Reject:
                                pass

                if board_at_all_in is None:
                    board_at_all_in = list(room.hand.board)
                ev_res = all_in_ev_deltas(room.hand, board_at_all_in)
                raw_d = ev_res["actual"][cand_seat]
                ev_d = ev_res["ev"][cand_seat]
                raw_deltas.append(raw_d)
                ev_deltas.append(ev_d)
                deal_ev_chips[deal_idx] = deal_ev_chips.get(deal_idx, 0.0) + ev_d
                assert exploiter_seat is not None
                exploiter_ev_deltas.append(ev_res["ev"][exploiter_seat])

                if verbose:
                    print(
                        f"[{name}] deal {deal_idx + 1}/{deals} rot {shift + 1}/6 | "
                        f"raw={raw_d:+.0f} ev={ev_d:+.1f} | blunders={blunder_count}",
                        flush=True,
                    )

        hands = len(ev_deltas)
        raw_bb_100 = (sum(raw_deltas) / 10.0) / hands * 100.0 if hands else 0.0
        ev_bb_list = [d / 10.0 for d in ev_deltas]
        mean_ev_bb = (sum(ev_bb_list) / hands) if hands else 0.0
        ev_bb_100 = mean_ev_bb * 100.0
        if hands > 1:
            ev_var = sum((x - mean_ev_bb) ** 2 for x in ev_bb_list) / (hands - 1)
            se_ev_bb_100 = math.sqrt(ev_var / hands) * 100.0
        else:
            se_ev_bb_100 = 0.0
        exp_bb_100 = (sum(exploiter_ev_deltas) / 10.0) / hands * 100.0 if hands else 0.0
        blunder_bb_100 = (blunder_bb / decisions) * 100.0 if decisions else 0.0
        judge_rating = round(1000 + 0.5 * ev_bb_100 - 2.0 * blunder_bb_100)
        deal_ev_bb = [round((deal_ev_chips.get(d, 0.0) / 10.0) / 6.0 * 100.0, 1) for d in range(deals)]

        entries.append({
            "name": name,
            "judge_rating": judge_rating,
            "hands": hands,
            "raw_bb_per_100": round(raw_bb_100, 1),
            "ev_bb_per_100": round(ev_bb_100, 1),
            "se_ev_bb_per_100": round(se_ev_bb_100, 1),
            "luck_bb_per_100": round(raw_bb_100 - ev_bb_100, 1),
            "blunder_bb_per_100": round(blunder_bb_100, 1),
            "blunder_count": blunder_count,
            "blunder_breakdown": blunder_breakdown,
            "exploiter_delta_bb_per_100": round(exp_bb_100, 1),
            "deal_ev_bb": deal_ev_bb,
            "decisions": decisions,
            "model_ok_pct": round(100.0 * model_ok / decisions, 1) if decisions else 0.0,
            "avg_latency_s": round((latency_ms_total / decisions) / 1000.0, 2) if decisions else 0.0,
            "fallbacks": fallbacks,
        })

    entries.sort(key=lambda e: (e["judge_rating"], e["ev_bb_per_100"]), reverse=True)
    result = {
        "schema": "dmh.judge-prototype/1",
        "note": "Empirical fixed-gauntlet prototype rating; not a Phase 6 Nash certificate.",
        "model": model,
        "deals": deals,
        "elapsed_s": round(time.monotonic() - started, 1),
        "entries": entries,
    }
    if out_path is not None:
        _atomic_write_json(out_path, result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", nargs="+", help="subset of persona names to evaluate")
    parser.add_argument("--deals", type=int, default=2)
    parser.add_argument("--model", default="gemini-4-hydrogen-medium")
    parser.add_argument("--model-port", type=int, default=18933)
    parser.add_argument("--seconds", type=float, default=30.0)
    parser.add_argument("--seed-base", type=int, default=20261126)
    parser.add_argument("--chat", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--out", type=Path, default=Path("/tmp/dmh-judge-results.json"))
    args = parser.parse_args()

    selected = PERSONAS
    if args.profiles:
        wanted = set(args.profiles)
        selected = [p for p in PERSONAS if p[0] in wanted]
        if not selected:
            parser.error(f"no matching profiles in {[p[0] for p in PERSONAS]}")

    res = run_gauntlet(
        selected,
        deals=args.deals,
        model=args.model,
        model_port=args.model_port,
        seconds=args.seconds,
        seed_base=args.seed_base,
        chat_enabled=args.chat,
        out_path=args.out,
        verbose=True,
    )
    print("\n=== OBJECTIVE GAUNTLET JUDGE SCORECARD ===")
    print(f"Model: {res['model']} | Deals/profile: {res['deals']} ({res['deals'] * 6} hands) | Elapsed: {res['elapsed_s']}s")
    print(
        f"{'Profile':<16} {'Score':>6} {'EV bb/100':>14} {'Raw':>8} {'Luck':>7} "
        f"{'Blunder':>9} {'ExpTax':>8} {'Deals EV':>18} {'OK%':>6}"
    )
    for e in res["entries"]:
        ev_str = f"{e['ev_bb_per_100']:+.1f}±{e['se_ev_bb_per_100']:.1f}"
        deals_str = "/".join(f"{v:+.0f}" for v in e["deal_ev_bb"])
        print(
            f"{e['name']:<16} {e['judge_rating']:>6} {ev_str:>14} {e['raw_bb_per_100']:>+7.1f} "
            f"{e['luck_bb_per_100']:>+7.1f} {e['blunder_bb_per_100']:>7.1f}b "
            f"{e['exploiter_delta_bb_per_100']:>+7.1f} {deals_str:>18} {e['model_ok_pct']:>5.1f}%"
        )


if __name__ == "__main__":
    main()
