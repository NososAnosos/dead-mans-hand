"""Play -> Judge -> Opus 5.5 Coach -> Evolve Style Prompts loop.

Plays mirrored 6-max deals with Hydrogen personas, grades every decision with
the objective math blunder judge (solver/judge.py) AND a tactical chat-impact
judge (bluff-induced folds, trap-induced calls/raises, bait-induced blunders vs
dead commentary), then sends each persona's complete dossier to Claude Opus 5.5
(`claude-opus-5-5-high` on :18933) for comprehensive strategic & psychological
advice and an updated style prompt. Optionally validates the evolved prompts on
a held-out deal seed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import time
from pathlib import Path
from urllib.request import Request, urlopen

from engine.engine import Hand, HandConfig
from gateway.hosted import _bare_json, model_choice
from gateway.session import Reject, Session
from scripts.run_hydrogen_table import PERSONAS
from solver.judge import all_in_ev_deltas, judge_decision, multiway_equity

ROOT = Path(__file__).resolve().parent.parent


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _call_coach(
    coach_model: str,
    port: int,
    system_prompt: str,
    user_payload: dict,
    timeout: float = 120.0,
) -> dict:
    body = {
        "model": coach_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload)},
        ],
        "max_tokens": 1400,
    }
    req = Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read(262144))
    text = raw["choices"][0]["message"]["content"]
    cleaned = _bare_json(text)
    try:
        return json.loads(cleaned)
    except ValueError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def _classify_chat_event(event: dict) -> tuple[str, float]:
    """Score one spoken table-chat line based on equity, action, and opponent reaction."""
    act = event["action"]
    eq = event["equity"]
    folds = event["opp_folds_after"]
    calls = event["opp_calls_after"]
    raises = event["opp_raises_after"]
    blunders = event["opp_blunders_after"]

    aggressive = act in ("bet_to", "raise_to", "all_in")
    if blunders > 0:
        return "bait_blunder", 2.5
    if aggressive and eq < 0.42 and folds > 0:
        return "bluff_fold", 2.0
    if eq >= 0.58 and (calls > 0 or raises > 0):
        return "trap_value", 2.0
    if aggressive and (folds > 0 or calls > 0 or raises > 0):
        return "pressure_live", 0.5
    return "commentary_filler", -1.0


def run_eval_round(
    personas: list[tuple[str, str]],
    *,
    deals: int = 3,
    model: str = "gemini-4-hydrogen-medium",
    model_port: int = 18933,
    seconds: float = 30.0,
    seed_base: int = 20261126,
    verbose: bool = True,
) -> dict:
    """Play ``deals`` mirrored 6-max deals (6*deals hands) with math + tactical chat judging."""
    names = [name for name, _ in personas]
    stats = {
        name: {
            "hand_deltas": [],
            "ev_hand_deltas": [],
            "decisions": 0,
            "model_ok": 0,
            "fallbacks": {},
            "latency_ms_total": 0,
            "vpip": 0,
            "pfr": 0,
            "all_ins": 0,
            "blunders": 0,
            "blunder_bb": 0.0,
            "blunder_examples": [],
            "chat_events": [],
            "chat_score": 0.0,
            "chat_breakdown": {},
        }
        for name in names
    }
    started = time.monotonic()
    hands_completed = 0

    for deal_idx in range(deals):
        deal_seed = hashlib.sha256(f"dmh-evolve-{seed_base}-{deal_idx}".encode()).digest()
        for shift in range(6):
            seated = [personas[(i - shift) % 6] for i in range(6)]
            seat_names = {i: name for i, (name, _) in enumerate(seated)}
            hand = Hand(HandConfig([str(i) for i in range(6)], [1000] * 6, 0, 5, 10), seed=deal_seed)
            room = Session(6, hands=1, seconds=seconds, fast=True, first_hand=hand)

            vpip_seen = set()
            pfr_seen = set()
            board_at_all_in = None
            open_chats: list[dict] = []

            while not room.done:
                actor = room.hand.actor
                if actor is None:
                    room.tick()
                    continue
                obs = room.observe(actor)
                name, prompt = seated[actor]
                st = stats[name]
                chat_ctx = room.recent_chat(seat=actor, name=name)
                chat_ctx["your_name"] = name
                chat_ctx["seat_names"] = seat_names

                report: dict = {}
                choice = model_choice(obs, model, model_port, prompt, report, chat_context=chat_ctx)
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
                is_blunder = bool(verdict["blunder_type"])
                if is_blunder:
                    st["blunders"] += 1
                    st["blunder_bb"] += verdict["blunder_bb"]
                    st["blunder_examples"].append({
                        "deal": deal_idx,
                        "street": obs["street"],
                        "hole": obs["hole_cards"],
                        "board": obs["board"],
                        "pot": obs["pot_total"],
                        "to_call": obs["amount_to_call"],
                        "action": choice,
                        "blunder_type": verdict["blunder_type"],
                        "blunder_bb": round(verdict["blunder_bb"], 2),
                        "equity": round(verdict.get("equity", 0.0), 3),
                    })

                act = choice.get("action")
                # Attribute this opponent action to any recent open chat on the same street
                for ch in open_chats:
                    if ch["speaker_seat"] != actor and ch["street"] == obs["street"]:
                        if ch["to_seat"] is None or ch["to_seat"] == actor:
                            if act == "fold":
                                ch["opp_folds_after"] += 1
                            elif act == "call":
                                ch["opp_calls_after"] += 1
                            elif act in ("bet_to", "raise_to", "all_in"):
                                ch["opp_raises_after"] += 1
                            if is_blunder:
                                ch["opp_blunders_after"] += 1
                            ch["reactions"].append(f"{name}:{act}")

                if obs["street"] == "preflop":
                    if act in ("call", "bet_to", "raise_to", "all_in") and actor not in vpip_seen:
                        vpip_seen.add(actor)
                        st["vpip"] += 1
                    if act in ("bet_to", "raise_to", "all_in") and actor not in pfr_seen:
                        pfr_seen.add(actor)
                        st["pfr"] += 1
                if act == "all_in":
                    st["all_ins"] += 1

                if report.get("say"):
                    chat_body = {"schema": "holdem.chat/1", "text": report["say"], "name": name}
                    if report.get("to_seat") is not None:
                        chat_body["to_seat"] = report["to_seat"]
                    try:
                        room.post_chat(actor, chat_body)
                        n_opp = max(1, sum(1 for i, f in enumerate(obs.get("folded", [])) if not f and i != actor))
                        eq = multiway_equity(tuple(sorted(obs["hole_cards"])), tuple(obs["board"]), min(n_opp, 5), samples=80)
                        open_chats.append({
                            "deal": deal_idx,
                            "speaker": name,
                            "speaker_seat": actor,
                            "to_seat": report.get("to_seat"),
                            "to_name": seat_names.get(report["to_seat"]) if report.get("to_seat") is not None else None,
                            "street": obs["street"],
                            "action": act,
                            "hole": obs["hole_cards"],
                            "board": obs["board"],
                            "equity": round(eq, 3),
                            "text": report["say"],
                            "opp_folds_after": 0,
                            "opp_calls_after": 0,
                            "opp_raises_after": 0,
                            "opp_blunders_after": 0,
                            "reactions": [],
                        })
                    except Reject:
                        pass

            if board_at_all_in is None:
                board_at_all_in = list(room.hand.board)
            ev_result = all_in_ev_deltas(room.hand, board_at_all_in)
            for i in range(6):
                p_name = seated[i][0]
                stats[p_name]["hand_deltas"].append(room.hand.stacks[i] - 1000)
                stats[p_name]["ev_hand_deltas"].append(ev_result["ev"][i])

            for ch in open_chats:
                tag, pts = _classify_chat_event(ch)
                ch["impact_tag"] = tag
                ch["impact_score"] = pts
                sp = stats[ch["speaker"]]
                sp["chat_events"].append(ch)
                sp["chat_score"] = round(sp["chat_score"] + pts, 2)
                sp["chat_breakdown"][tag] = sp["chat_breakdown"].get(tag, 0) + 1

            hands_completed += 1
            if verbose:
                top = sorted(
                    ((seated[i][0], room.hand.stacks[i] - 1000) for i in range(6)),
                    key=lambda kv: -kv[1],
                )[:2]
                print(
                    f"[hand {hands_completed:2d}/{deals * 6}] "
                    f"{top[0][0]} {top[0][1]:+d}, {top[1][0]} {top[1][1]:+d} | chats={len(open_chats)}",
                    flush=True,
                )

    summaries = []
    for name, prompt in personas:
        st = stats[name]
        h = len(st["hand_deltas"])
        ev_net = round(sum(st["ev_hand_deltas"]), 1)
        ev_bb100 = round((ev_net / 10.0) / h * 100.0, 1) if h else 0.0
        raw_net = sum(st["hand_deltas"])
        decs = st["decisions"]
        chats = len(st["chat_events"])
        filler = st["chat_breakdown"].get("commentary_filler", 0)
        summaries.append({
            "name": name,
            "prompt": prompt,
            "hands": h,
            "raw_net_chips": raw_net,
            "ev_net_chips": ev_net,
            "ev_bb_per_100": ev_bb100,
            "vpip_pct": round(100.0 * st["vpip"] / h, 1) if h else 0.0,
            "pfr_pct": round(100.0 * st["pfr"] / h, 1) if h else 0.0,
            "all_ins": st["all_ins"],
            "decisions": decs,
            "model_ok_pct": round(100.0 * st["model_ok"] / decs, 1) if decs else 0.0,
            "blunders": st["blunders"],
            "blunder_bb": round(st["blunder_bb"], 2),
            "blunder_examples": sorted(st["blunder_examples"], key=lambda b: -b["blunder_bb"])[:8],
            "chat_sent": chats,
            "chat_score": st["chat_score"],
            "chat_filler_pct": round(100.0 * filler / chats, 1) if chats else 0.0,
            "chat_breakdown": st["chat_breakdown"],
            "chat_events": st["chat_events"][:12],
        })
    summaries.sort(key=lambda r: (r["ev_net_chips"], r["chat_score"]), reverse=True)
    return {
        "model": model,
        "deals": deals,
        "hands_completed": hands_completed,
        "seed_base": seed_base,
        "elapsed_s": round(time.monotonic() - started, 1),
        "summaries": summaries,
    }


COACH_SYSTEM = """You are an elite No-Limit Hold'em coach and game-theoretic table-psychology strategist reviewing a 6-max AI poker persona's judge dossier.

Your job is to give COMPREHENSIVE, concrete advice and write a sharper updated style prompt for this persona so it:
1. Fixes its specific mathematical leaks (preflop range, sizing, pot-odds blunders, over-calling or over-folding) shown in blunder_examples and EV stats.
2. Uses table chat as an ACTIVE GAME WEAPON rather than running commentary:
   - Eliminate dead commentary/narration (commentary_filler).
   - Teach specific psychological plays: reverse tells (acting reluctant on monsters to induce calls/raises), confident sells on bluffs to induce folds, targeted needles ('to': seat) against tight or tilted seats, and strategic silence when talking leaks information.
3. Preserves the persona's distinct archetype and voice so all 6 seats remain meaningfully different.

Return STRICT JSON with keys:
- "diagnosis": string (3-5 sentences analyzing play leaks AND chat effectiveness from the dossier)
- "play_adjustments": list of 3-4 concise, concrete strategic rules to adopt
- "chat_manipulation_plan": list of 3-4 concrete psychological chat tactics (when to speak, what tell to project, when to stay silent)
- "updated_prompt": string (the complete replacement system style prompt for this persona, 500-950 characters, crisp and directly actionable for a mid-size LLM)."""


def coach_personas(
    round_result: dict,
    *,
    coach_model: str = "claude-opus-5-5-high",
    coach_port: int = 18933,
    verbose: bool = True,
) -> tuple[list[tuple[str, str]], dict[str, dict]]:
    """Ask Opus 5.5 to analyze each persona's dossier and produce an improved style prompt."""
    standings = [
        {
            "name": s["name"],
            "ev_net_chips": s["ev_net_chips"],
            "ev_bb_per_100": s["ev_bb_per_100"],
            "vpip_pct": s["vpip_pct"],
            "pfr_pct": s["pfr_pct"],
            "blunders": s["blunders"],
            "chat_score": s["chat_score"],
            "chat_breakdown": s["chat_breakdown"],
        }
        for s in round_result["summaries"]
    ]
    by_name = {s["name"]: s for s in round_result["summaries"]}
    evolved: list[tuple[str, str]] = []
    advice_map: dict[str, dict] = {}

    for orig_name, orig_prompt in PERSONAS:
        if not orig_prompt.strip():
            # Keep Base (Control) unprompted
            evolved.append((orig_name, orig_prompt))
            continue
        dossier = by_name[orig_name]
        if verbose:
            print(f"[coach:{coach_model}] analyzing {orig_name}...", flush=True)
        payload = {
            "persona_name": orig_name,
            "current_prompt": orig_prompt,
            "table_standings": standings,
            "persona_dossier": dossier,
        }
        advice = _call_coach(coach_model, coach_port, COACH_SYSTEM, payload)
        new_prompt = (advice.get("updated_prompt") or orig_prompt).strip()
        advice_map[orig_name] = advice
        evolved.append((orig_name, new_prompt))
        if verbose:
            print(f"  -> updated prompt ({len(new_prompt)} chars) | diagnosis: {advice.get('diagnosis', '')[:120]}...", flush=True)

    return evolved, advice_map


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deals", type=int, default=3, help="mirrored deals per round (3 deals = 18 hands)")
    parser.add_argument("--model", default="gemini-4-hydrogen-medium")
    parser.add_argument("--model-port", type=int, default=18933)
    parser.add_argument("--coach-model", default="claude-opus-5-5-high")
    parser.add_argument("--coach-port", type=int, default=18933)
    parser.add_argument("--seed", type=int, default=20261126)
    parser.add_argument("--validate", action=argparse.BooleanOptionalAction, default=True,
                        help="run a held-out validation round with the evolved prompts")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "prompts")
    args = parser.parse_args()

    print(f"=== Round 1 (Baseline): {args.deals} mirrored deals ({args.deals * 6} hands) on {args.model} ===", flush=True)
    gen0 = run_eval_round(
        list(PERSONAS),
        deals=args.deals,
        model=args.model,
        model_port=args.model_port,
        seed_base=args.seed,
    )
    _atomic_write_json(args.out_dir / "gen-0-baseline.json", gen0)

    print(f"\n=== Coaching Phase: {args.coach_model} reviewing dossiers ===", flush=True)
    evolved_personas, advice = coach_personas(
        gen0,
        coach_model=args.coach_model,
        coach_port=args.coach_port,
    )
    gen1_doc = {
        "coach_model": args.coach_model,
        "player_model": args.model,
        "baseline_seed": args.seed,
        "personas": [{"name": n, "prompt": p} for n, p in evolved_personas],
        "advice": advice,
    }
    _atomic_write_json(args.out_dir / "gen-1-evolved.json", gen1_doc)

    if args.validate:
        val_seed = args.seed + 777
        print(f"\n=== Round 2 (Held-Out Validation): {args.deals} mirrored deals ({args.deals * 6} hands), seed={val_seed} ===", flush=True)
        gen1_val = run_eval_round(
            evolved_personas,
            deals=args.deals,
            model=args.model,
            model_port=args.model_port,
            seed_base=val_seed,
        )
        _atomic_write_json(args.out_dir / "gen-1-validation.json", gen1_val)

        b_map = {s["name"]: s for s in gen0["summaries"]}
        v_map = {s["name"]: s for s in gen1_val["summaries"]}
        print("\n=== Before vs After (Held-Out) ===")
        for name, _ in PERSONAS:
            b, v = b_map[name], v_map[name]
            print(
                f"  {name:16s} | EV bb/100: {b['ev_bb_per_100']:+6.1f} -> {v['ev_bb_per_100']:+6.1f} | "
                f"blunders: {b['blunders']:2d} -> {v['blunders']:2d} | "
                f"chat_score: {b['chat_score']:+5.1f} -> {v['chat_score']:+5.1f} "
                f"(filler {b['chat_filler_pct']:.0f}% -> {v['chat_filler_pct']:.0f}%)"
            )


if __name__ == "__main__":
    main()
