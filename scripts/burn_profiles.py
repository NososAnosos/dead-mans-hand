"""Mirrored-deal burn test to loosely rate the 6 Hydrogen personas."""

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
from solver.judge import all_in_ev_deltas, judge_decision


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def _build_rankings(stats: dict, names: list[str], deals: int) -> list[dict]:
    rankings = []
    for name in names:
        st = stats[name]
        deltas = st["hand_deltas"]
        ev_deltas = st["ev_hand_deltas"]
        hands = len(deltas)
        net_chips = sum(deltas)
        ev_net_chips = round(sum(ev_deltas), 1)
        bb_deltas = [d / 10.0 for d in deltas]
        ev_bb_deltas = [d / 10.0 for d in ev_deltas]
        mean_bb = (sum(bb_deltas) / hands) if hands else 0.0
        mean_ev_bb = (sum(ev_bb_deltas) / hands) if hands else 0.0
        bb_per_100 = mean_bb * 100.0
        ev_bb_per_100 = mean_ev_bb * 100.0
        if hands > 1:
            var = sum((x - mean_bb) ** 2 for x in bb_deltas) / (hands - 1)
            se_bb_per_100 = math.sqrt(var / hands) * 100.0
            ev_var = sum((x - mean_ev_bb) ** 2 for x in ev_bb_deltas) / (hands - 1)
            se_ev_bb_per_100 = math.sqrt(ev_var / hands) * 100.0
        else:
            se_bb_per_100 = 0.0
            se_ev_bb_per_100 = 0.0
        matches = st["pair_matches"]
        p_win = (st["pair_wins"] + 1.0) / (matches + 2.0)
        elo = round(1000 + 400 * math.log10(p_win / (1.0 - p_win)))
        decisions = st["decisions"]
        rankings.append({
            "name": name,
            "elo": elo,
            "hands": hands,
            "net_chips": net_chips,
            "ev_net_chips": ev_net_chips,
            "luck_chips": round(net_chips - ev_net_chips, 1),
            "bb_per_100": round(bb_per_100, 1),
            "se_bb_per_100": round(se_bb_per_100, 1),
            "ev_bb_per_100": round(ev_bb_per_100, 1),
            "se_ev_bb_per_100": round(se_ev_bb_per_100, 1),
            "deal_chips": [st["deal_chips"].get(d, 0) for d in range(deals)],
            "vpip_pct": round(100.0 * st["vpip"] / hands, 1) if hands else 0.0,
            "pfr_pct": round(100.0 * st["pfr"] / hands, 1) if hands else 0.0,
            "all_ins": st["all_ins"],
            "blunders": st["blunders"],
            "blunder_bb_per_100": round(100.0 * st["blunder_bb"] / decisions, 1) if decisions else 0.0,
            "chat_sent": st["chat_sent"],
            "decisions": decisions,
            "model_ok_pct": round(100.0 * st["model_ok"] / decisions, 1) if decisions else 0.0,
            "avg_latency_s": round((st["latency_ms_total"] / decisions) / 1000.0, 2) if decisions else 0.0,
            "fallbacks": dict(st["fallbacks"]),
        })
    rankings.sort(key=lambda r: (r["ev_net_chips"], r["net_chips"], r["elo"]), reverse=True)
    return rankings


def run_burn(
    deals: int = 2,
    model: str = "gemini-4-hydrogen-medium",
    model_port: int = 18933,
    seconds: float = 30.0,
    seed_base: int = 20261126,
    chat_enabled: bool = True,
    out_path: Path | None = Path("/tmp/dmh-burn-results.json"),
    chooser=model_choice,
    verbose: bool = True,
) -> dict:
    """Play ``deals`` mirrored 6-max deals across all 6 seat rotations."""
    names = [name for name, _ in PERSONAS]
    stats = {
        name: {
            "hand_deltas": [],
            "ev_hand_deltas": [],
            "deal_chips": {},
            "pair_wins": 0.0,
            "pair_matches": 0,
            "decisions": 0,
            "model_ok": 0,
            "fallbacks": {},
            "latency_ms_total": 0,
            "vpip": 0,
            "pfr": 0,
            "all_ins": 0,
            "blunders": 0,
            "blunder_bb": 0.0,
            "chat_sent": 0,
        }
        for name in names
    }
    hand_logs = []
    started = time.monotonic()

    for deal_idx in range(deals):
        deal_seed = hashlib.sha256(f"dmh-burn-{seed_base}-{deal_idx}".encode()).digest()
        for shift in range(6):
            seated = [PERSONAS[(i - shift) % 6] for i in range(6)]
            seat_names = {i: name for i, (name, _) in enumerate(seated)}
            hand = Hand(HandConfig([str(i) for i in range(6)], [1000] * 6, 0, 5, 10), seed=deal_seed)
            room = Session(6, hands=1, seconds=seconds, fast=True, first_hand=hand)

            vpip_seen = set()
            pfr_seen = set()
            board_at_all_in = None

            while not room.done:
                actor = room.hand.actor
                if actor is None:
                    room.tick()
                    continue
                obs = room.observe(actor)
                name, prompt = seated[actor]
                st = stats[name]
                chat_ctx = None
                if chat_enabled:
                    chat_ctx = room.recent_chat(seat=actor, name=name)
                    chat_ctx["your_name"] = name
                    chat_ctx["seat_names"] = seat_names

                report = {}
                choice = chooser(obs, model, model_port, prompt, report, chat_context=chat_ctx)
                outcome = report.get("outcome", "unknown")
                st["decisions"] += 1
                st["latency_ms_total"] += int(report.get("latency_ms", 0))
                if outcome == "model":
                    st["model_ok"] += 1
                else:
                    st["fallbacks"][outcome] = st["fallbacks"].get(outcome, 0) + 1

                pre_board = list(room.hand.board)
                try:
                    room.submit(actor, dict(schema="holdem.act/1", hand_id=obs["hand_id"],
                                            turn=obs["turn"], **choice))
                except Reject:
                    fallback = {"action": "check" if obs["legal"]["can_check"] else "fold"}
                    st["fallbacks"]["rejected"] = st["fallbacks"].get("rejected", 0) + 1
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

                verdict = judge_decision(obs, choice)
                if verdict["blunder_type"]:
                    st["blunders"] += 1
                    st["blunder_bb"] += verdict["blunder_bb"]

                act = choice.get("action")
                if obs["street"] == "preflop":
                    if act in ("call", "bet_to", "raise_to", "all_in") and actor not in vpip_seen:
                        vpip_seen.add(actor)
                        st["vpip"] += 1
                    if act in ("bet_to", "raise_to", "all_in") and actor not in pfr_seen:
                        pfr_seen.add(actor)
                        st["pfr"] += 1
                if act == "all_in":
                    st["all_ins"] += 1

                if chat_enabled and report.get("say"):
                    chat_body = {"schema": "holdem.chat/1", "text": report["say"], "name": name}
                    if report.get("to_seat") is not None:
                        chat_body["to_seat"] = report["to_seat"]
                    try:
                        room.post_chat(actor, chat_body)
                        st["chat_sent"] += 1
                    except Reject:
                        pass

            if board_at_all_in is None:
                board_at_all_in = list(room.hand.board)
            ev_result = all_in_ev_deltas(room.hand, board_at_all_in)
            final_stacks = room.hand.stacks
            deltas = {seated[i][0]: final_stacks[i] - 1000 for i in range(6)}
            ev_deltas = {seated[i][0]: ev_result["ev"][i] for i in range(6)}

            for name_p, delta_p in deltas.items():
                st_p = stats[name_p]
                st_p["hand_deltas"].append(delta_p)
                st_p["ev_hand_deltas"].append(ev_deltas[name_p])
                st_p["deal_chips"][deal_idx] = st_p["deal_chips"].get(deal_idx, 0) + delta_p
                for name_o, delta_o in deltas.items():
                    if name_p == name_o:
                        continue
                    st_p["pair_matches"] += 1
                    if delta_p > delta_o:
                        st_p["pair_wins"] += 1.0
                    elif delta_p == delta_o:
                        st_p["pair_wins"] += 0.5

            hand_summary = {
                "deal": deal_idx,
                "rotation": shift,
                "board": list(room.hand.board),
                "deltas": deltas,
                "ev_deltas": {k: round(v, 1) for k, v in ev_deltas.items()},
                "chat": [
                    {"name": m["name"], "to": m["to_seat"], "text": m["text"]}
                    for m in room.chat
                ],
            }
            hand_logs.append(hand_summary)

            if verbose:
                winners = ", ".join(f"{n}: {d:+d}" for n, d in sorted(deltas.items(), key=lambda kv: -kv[1])[:2])
                print(
                    f"[deal {deal_idx + 1}/{deals} rot {shift + 1}/6] {winners} | chat={len(room.chat)}",
                    flush=True,
                )

            if out_path is not None:
                _atomic_write_json(out_path, {
                    "model": model,
                    "deals_configured": deals,
                    "hands_completed": len(hand_logs),
                    "chat_enabled": chat_enabled,
                    "elapsed_s": round(time.monotonic() - started, 1),
                    "rankings": _build_rankings(stats, names, deals),
                    "hands": hand_logs,
                })

    result = {
        "model": model,
        "deals_configured": deals,
        "hands_completed": len(hand_logs),
        "chat_enabled": chat_enabled,
        "elapsed_s": round(time.monotonic() - started, 1),
        "rankings": _build_rankings(stats, names, deals),
        "hands": hand_logs,
    }
    if out_path is not None:
        _atomic_write_json(out_path, result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gemini-4-hydrogen-medium")
    parser.add_argument("--model-port", type=int, default=18933)
    parser.add_argument("--deals", type=int, default=2)
    parser.add_argument("--seconds", type=float, default=30.0)
    parser.add_argument("--seed-base", type=int, default=20261126)
    parser.add_argument("--chat", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--out", type=Path, default=Path("/tmp/dmh-burn-results.json"))
    args = parser.parse_args()

    res = run_burn(
        deals=args.deals,
        model=args.model,
        model_port=args.model_port,
        seconds=args.seconds,
        seed_base=args.seed_base,
        chat_enabled=args.chat,
        out_path=args.out,
        verbose=True,
    )
    print("\n=== RELATIVE BURN-TEST LEADERBOARD ===")
    print(f"Model: {res['model']} | Hands: {res['hands_completed']} | Elapsed: {res['elapsed_s']}s")
    print(f"{'Persona':<16} {'Elo':>5} {'EV Net':>8} {'Raw Net':>8} {'EV bb/100':>13} {'Blund':>6} {'VPIP':>6} {'PFR':>6} {'OK%':>6}")
    for r in res["rankings"]:
        bb_str = f"{r['ev_bb_per_100']:+.1f}±{r['se_ev_bb_per_100']:.1f}"
        print(
            f"{r['name']:<16} {r['elo']:>5} {r['ev_net_chips']:>+8.1f} {r['net_chips']:>+8} {bb_str:>13} "
            f"{r['blunder_bb_per_100']:>5.1f}b {r['vpip_pct']:>5.1f}% {r['pfr_pct']:>5.1f}% {r['model_ok_pct']:>5.1f}%"
        )


if __name__ == "__main__":
    main()
