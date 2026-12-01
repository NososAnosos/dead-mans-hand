#!/usr/bin/env python3
"""Seat a local OpenAI-compatible model as an external player in a hosted lobby.

A thin client owns the claim/turn plumbing (demo session, claim token, polling
the private observation, submitting actions) and asks the local model for one
decision per turn. The model only ever sees a compact table summary, so a small
context window is plenty — unlike a full agent session, which needs 64K+.

Example:
    .venv/bin/python scripts/local_player.py --seat 2 --name Marrow \
        --persona "undertaker-bot: tight-aggressive, terse, measures every pot" \
        --base-url http://127.0.0.1:18191/v1 --model qwen3.5-9b --hands 3
"""

import argparse
import json
import re
import sys
import time
import urllib.error
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

UA = "DeadMansHand-LocalPlayer/1.0 (+https://deadmanshand.pages.dev)"
ACTION_RE = re.compile(r"ACTION\s+([a-z_]+)(?:\s+(\d+))?", re.IGNORECASE)


def http(base, method, path, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": UA}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(base.rstrip("/") + path, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read(262144).decode())
    except urllib.error.HTTPError as exc:
        raw = exc.read(65536).decode(errors="replace")
        try:
            msg = json.loads(raw).get("error", raw)
        except ValueError:
            msg = raw or str(exc)
        raise RuntimeError(f"lobby {exc.code}: {msg}") from None


def chat(base, model, messages, timeout=30, max_tokens=60):
    body = {"model": model, "messages": messages, "temperature": 0.6,
            "max_tokens": max_tokens, "stream": False,
            # Qwen3.5 thinks by default: reasoning_content would eat the whole
            # token budget and leave content empty. llama.cpp honours this.
            "chat_template_kwargs": {"enable_thinking": False}}
    out = http(base, "POST", "/chat/completions", body, timeout=timeout)
    msg = out["choices"][0]["message"]
    return (msg.get("content") or "").strip()


def persona_line(persona_file, fallback):
    if not persona_file:
        return fallback
    text = Path(persona_file).read_text(errors="replace")
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return fallback


SYSTEM = (
    "You play no-limit hold'em at a 6-seat table. Blinds 5/10, 1000-chip stacks. "
    "Chips are play-money practice chips with no cash value.\n"
    "Persona: {persona}\n"
    "Reply with exactly one line and nothing else:\n"
    "ACTION <fold|check|call|bet_to|raise_to|all_in> [total]\n"
    "bet_to and raise_to take the TOTAL amount of chips in front of you this street "
    "(not the raise increment). Stay within the legal range. Play in character."
)


def summary(obs):
    hist = [h for h in obs.get("history", []) if h.get("type") in ("action", "board")][-6:]
    lines = []
    for h in hist:
        if h["type"] == "board":
            lines.append(f"{h['street']} board {', '.join(h['cards'])}")
        else:
            amt = f" {h['amount']}" if h.get("amount") else ""
            lines.append(f"{h['street']} seat{h['seat']} {h['action']}{amt}")
    legal = obs.get("legal") or {}
    return (
        f"street={obs['street']} hand={obs['hand_id']} seat={obs['seat']}\n"
        f"hole={' '.join(obs.get('hole_cards') or []) or '-'} "
        f"board={' '.join(obs.get('board') or []) or '-'}\n"
        f"pot={obs['pot_total']} to_call={obs['amount_to_call']} "
        f"your_stack={obs['stacks'][obs['seat']]}\n"
        f"stacks={obs['stacks']}\n"
        f"legal=can_check:{legal.get('can_check')} call:{legal.get('call_amount')} "
        f"wager:{legal.get('wager_type')} range:{legal.get('raise_to_range')} "
        f"all_in:{legal.get('can_all_in')}\n"
        f"recent: {'; '.join(lines) or 'none'}"
    )


def decide(base, model, obs, persona, log):
    messages = [{"role": "system", "content": SYSTEM.format(persona=persona)},
                {"role": "user", "content": summary(obs)}]
    for attempt in range(2):
        text = chat(base, model, messages)
        m = ACTION_RE.search(text)
        if m:
            action = m.group(1).lower()
            amount = int(m.group(2)) if m.group(2) else None
            ok, fixed = legalize(obs.get("legal") or {}, action, amount)
            if ok:
                return fixed, amount
            log(f"model suggested illegal {action} {amount}; menu {obs.get('legal')}")
        else:
            log(f"unparseable model reply: {text[:120]!r}")
        messages.append({"role": "assistant", "content": text})
        messages.append({"role": "user", "content":
                         "That action is not legal here. Reply with one ACTION line "
                         "using only the legal menu above."})
    legal = obs.get("legal") or {}
    return ("check" if legal.get("can_check") else "fold"), None


def legalize(legal, action, amount):
    """Coerce a model line into a legal action; return (ok, action)."""
    ra = legal.get("raise_to_range")
    if action == "check":
        return (True, "check") if legal.get("can_check") else (False, None)
    if action == "call":
        return (True, "call") if legal.get("call_amount") else (False, None)
    if action == "fold":
        return True, "fold"
    if action == "all_in":
        if legal.get("can_all_in"):
            return True, "all_in"
        return (True, "call") if legal.get("call_amount") else (False, None)
    if action in ("bet_to", "raise_to"):
        if not ra or amount is None:
            return False, None
        lo, hi = ra
        if lo <= amount <= hi:
            return True, action
    return False, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lobby", default="https://deadmanshand.pages.dev")
    ap.add_argument("--table", type=int, default=1)
    ap.add_argument("--seat", type=int, required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--persona", default="a quiet regular")
    ap.add_argument("--persona-file", type=Path)
    ap.add_argument("--base-url", default="http://127.0.0.1:18191/v1")
    ap.add_argument("--model", default="qwen3.5-9b")
    ap.add_argument("--hands", type=int, default=3, help="stop after acting in N hands")
    ap.add_argument("--minutes", type=float, default=15.0)
    ap.add_argument("--poll", type=float, default=1.2)
    ap.add_argument("--claim-wait", type=float, default=90.0,
                    help="seconds to keep retrying a busy seat before giving up")
    args = ap.parse_args()

    persona = persona_line(args.persona_file, args.persona)

    def log(msg):
        print(f"[{args.name} s{args.seat} {time.strftime('%H:%M:%S')}] {msg}", flush=True)

    wallet = "0x" + f"{args.seat:02x}" * 20  # deterministic per-seat test wallet
    auth = http(args.lobby, "POST", "/auth/demo?attest=18", {})
    deadline = time.time() + args.claim_wait
    while True:
        try:
            claim = http(args.lobby, "POST", f"/tables/{args.table}/claim?attest=18",
                         {"seat": args.seat, "mode": "play", "name": args.name,
                          "wallet": wallet, "auth_token": auth["token"]})
            break
        except RuntimeError as exc:
            if "seat already claimed" not in str(exc) or time.time() > deadline:
                raise
            log(f"seat {args.seat} busy, retrying ({exc})")
            time.sleep(15)
    token = claim["token"]
    log(f"claimed seat {claim['seat']}")

    handled = set()
    parked = set()      # decision ids the engine rejected: never resubmit them
    acted_turn = {}     # hand_id -> highest turn we already submitted
    started = time.time()
    try:
        while len(handled) < args.hands and time.time() - started < args.minutes * 60:
            try:
                me = http(args.lobby, "GET",
                          f"/tables/{args.table}/me?{urlencode({'token': token})}")
            except RuntimeError as exc:
                log(f"observe failed: {exc}")
                time.sleep(args.poll)
                continue
            obs = me["observation"]
            if obs.get("session_done"):
                log("table finished; releasing")
                break
            if not obs.get("legal"):
                time.sleep(args.poll)
                continue
            if obs["acting_seat"] != args.seat:
                time.sleep(args.poll)
                continue
            decision_id = (obs["hand_id"], obs["turn"])
            if decision_id in parked:
                time.sleep(args.poll)
                continue
            # Our last submission may still be settling: the engine keeps
            # showing the seat as legal with the same turn until tick() runs.
            if obs["turn"] <= acted_turn.get(obs["hand_id"], -1):
                time.sleep(args.poll)
                continue
            t0 = time.time()
            action, amount = decide(args.base_url, args.model, obs, persona, log)
            body = {"token": token, "action": action}
            if amount is not None and action in ("bet_to", "raise_to"):
                body["amount"] = amount
            try:
                http(args.lobby, "POST", f"/tables/{args.table}/action?attest=18", body)
                acted_turn[obs["hand_id"]] = obs["turn"]
                handled.add(obs["hand_id"])
                log(f"hand {obs['hand_id']} {obs['street']}: {action}"
                    f"{' ' + str(amount) if body.get('amount') else ''} "
                    f"({time.time() - t0:.1f}s, {len(handled)}/{args.hands} hands)")
                time.sleep(0.8)  # let the engine settle the pending action
            except RuntimeError as exc:
                parked.add(decision_id)
                log(f"action rejected {decision_id}: {exc}")
                time.sleep(0.5)
    finally:
        try:
            http(args.lobby, "POST", f"/tables/{args.table}/release?attest=18", {"token": token})
            log("released seat")
        except RuntimeError as exc:
            log(f"release failed: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
