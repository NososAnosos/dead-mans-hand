"""Example guest and reference players using only the authenticated HTTP API."""

import argparse
import http.client
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode


class StdioTransport:
    """HTTPConnection transport for the separate-process offline rehearsal."""

    def sendall(self, data):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()

    def makefile(self, mode):
        return os.fdopen(os.dup(sys.stdin.fileno()), mode)

    def close(self):
        pass


class SeatClient:
    def __init__(self, port, token, stdio=False):
        self.port = port
        self.token = token
        self.stdio = stdio
        self.http = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        if stdio:
            self.http.sock = StdioTransport()

    def request(self, method, path, body=None):
        payload = json.dumps(body) if body is not None else None
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
        for attempt in range(2):
            try:
                self.http.request(method, path, body=payload, headers=headers)
                reply = self.http.getresponse()
                return reply.status, json.loads(reply.read())
            except (BrokenPipeError, ConnectionResetError, http.client.HTTPException):
                if self.stdio or attempt == 1:
                    raise
                self.http.close()
                self.http = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)


def choose(obs, role, state):
    legal = obs["legal"]
    bounds = legal["raise_to_range"]
    if role == "house" and obs["street"] == "preflop" and bounds and max(obs["street_contributions"]) == 10:
        return [{"action": legal["wager_type"], "amount": bounds[0]}]
    if role == "chaos":
        # Scripted misbehavior for gateway evidence: two illegal actions lock in the
        # invalid fallback, the next decision stays silent for the timeout fallback.
        if state["stage"] == 0:
            state["stage"] = 1
            return [{"action": "unknown-action"}, {"action": "unknown-action"}]
        if state["stage"] == 1:
            state["stage"] = 2
            return None
        state["stage"] += 1
    return [{"action": "check" if legal["can_check"] else "call"}]


def apply_coaching(choices, obs, coaching_context):
    """Scripted-seat response to private owner coaching.

    Keyword guidance from the owner shifts the reference heuristics in a
    visible direction: tight coaches fold to real pressure, aggressive
    coaches open with the minimum wager instead of checking. Model seats
    receive the full coaching text in their prompt instead (hosted.py).
    """
    if not choices or not isinstance(coaching_context, dict):
        return choices
    messages = coaching_context.get("messages") or []
    if not messages:
        return choices
    text = " ".join(m["text"] for m in messages[-3:]).lower()
    legal = obs["legal"]
    choice = choices[0]
    if any(word in text for word in ("tight", "cautious", "fold more", "patient")):
        if choice.get("action") == "call" and obs.get("amount_to_call", 0) > 20:
            return [{"action": "fold"}]
    if any(word in text for word in ("aggressive", "attack", "raise more", "pressure")):
        bounds = legal.get("raise_to_range")
        if choice.get("action") == "check" and bounds:
            return [{"action": legal["wager_type"], "amount": bounds[0]}]
    return choices


WHISPER_REPLIES = [
    "Heard the whisper. No promises, but I am listening.",
    "A voice from the gallery. Noted, and priced in.",
    "Whisper received. Watch what I do with it.",
]
TABLE_WHISPER_REPLIES = [
    "Heard that from the gallery. The tray has ears.",
    "A room whisper. Filed under things to prove wrong.",
]
ADDRESSED_REPLIES = {
    "house": [
        "Heard you. Watch the next street.",
        "Careful what you invite into this pot.",
        "Keep talking. The math stays the same.",
        "Noted. Let us see if you like the turn.",
    ],
    "guest": [
        "Fair enough. Let the board settle it.",
        "I am still here. Show me a real bet.",
        "You sound confident for this early in the hand.",
        "We will see who blinks on the river.",
    ],
    "chaos": [
        "Bold words for someone sitting across from me.",
        "I barely looked at my cards and I still like my spot.",
        "Talk is cheap. Chips are on the felt.",
        "Say it again when the river hits.",
    ],
}
OPENERS = {
    "house": [
        "Fresh cards on the tray. Mind the blinds.",
        "New deal. Keep your ranges honest.",
        "Clean felt, new hand. Let us work.",
        "Cards are live. Let us see who overplays.",
    ],
    "guest": [
        "New hand. Same cold room.",
        "Dealt in. Let us see the evidence.",
        "Cards look playable from here.",
        "Another orbit. Anyone awake at this table?",
    ],
    "chaos": [
        "Aces and eights kind of mood tonight.",
        "Feeling reckless. Somebody test me.",
        "Who is donating to the pot this hand?",
        "Deal them fast. I hate waiting.",
    ],
}
STREET_QUIPS = {
    "flop": [
        "Interesting flop. Suddenly everyone gets quiet.",
        "That board hits somebody here. Question is who.",
        "Three cards down and the room cools off.",
        "Spicy texture on the flop.",
    ],
    "turn": [
        "Now that turn card changes the story.",
        "Pot is getting real. Pick a lane.",
        "Fourth street separates guesses from hands.",
        "That turn card was not free.",
    ],
    "river": [
        "River is out. Time to show or fold.",
        "Last card on the slab. Make your case.",
        "No more draws. Just nerve now.",
        "End of the line. Let us see the autopsy.",
    ],
}
PRESSURE_QUIPS = [
    "Paying to see it. Do not disappoint me.",
    "That price looks thin. I am coming along.",
    "Putting pressure on early, I see.",
    "You really want this pot, huh?",
]
STREET_OFFSET = {"flop": 1, "turn": 2, "river": 3}


def _pick_fresh(pool, index, recent_texts):
    for offset in range(len(pool)):
        line = pool[(index + offset) % len(pool)]
        if line.lower() not in recent_texts:
            return line
    return None


def scripted_say(ctx, obs, state, role):
    """Table talk for the scripted reference seats (house, guest, chaos).

    Answers whispers and addressed messages, opens each hand with a rotating
    seat, and adds light street/pressure banter across a live table without
    repeating lines inside the server's duplicate-rejection window.
    Returns (say, to_seat) or (None, None). The server still enforces
    the per-seat chat budget, so a reply here can be refused there.
    """
    if not isinstance(ctx, dict):
        return None, None
    seat = obs["seat"]
    seats = len(obs["stacks"])
    hand_id = obs["hand_id"]
    messages = ctx.get("messages") or []
    seen = state.get("chat_seen", 0)
    fresh = [m for m in messages if m.get("id", 0) > seen and m.get("seat") != seat]
    if messages:
        state["chat_seen"] = max([seen] + [m.get("id", 0) for m in messages])
    if not ctx.get("can_speak"):
        return None, None

    recent_texts = {m.get("text", "").lower() for m in messages[-4:]}
    replies = state.setdefault("replies", 0)
    for msg in fresh:
        if msg.get("seat") == -1:  # a crowd whisper
            if msg.get("to_seat") == seat:
                line = _pick_fresh(WHISPER_REPLIES, replies, recent_texts)
                if line:
                    state["replies"] = replies + 1
                    return line, None
            if msg.get("to_seat") is None and seat == msg.get("id", 0) % seats:
                line = _pick_fresh(TABLE_WHISPER_REPLIES, replies, recent_texts)
                if line:
                    state["replies"] = replies + 1
                    return line, None
        elif msg.get("addressed_to_you"):
            pool = ADDRESSED_REPLIES.get(role, ADDRESSED_REPLIES["guest"])
            line = _pick_fresh(pool, replies + hand_id, recent_texts)
            if line:
                state["replies"] = replies + 1
                return line, msg.get("seat")

    spoke_this_hand = any(m.get("seat") == seat and m.get("hand_id") == hand_id
                          for m in messages)
    if spoke_this_hand:
        return None, None

    # Rotating hand opener (indexed by hand_id so 3- or 6-seat tables rotate through all lines)
    if (hand_id + seat) % seats == 0:
        pool = OPENERS.get(role, OPENERS["guest"])
        line = _pick_fresh(pool, hand_id + seat, recent_texts)
        if line:
            # Address a neighbor on odd hands to spark back-and-forth banter
            target = (seat + 1) % seats if seats > 1 and hand_id % 2 == 1 else None
            return line, target

    # Postflop street commentary or reaction to a bet
    street = obs.get("street")
    if street in STREET_OFFSET:
        step = STREET_OFFSET[street]
        if (hand_id + step + seat) % seats == 0:
            if obs.get("amount_to_call", 0) > 0 and (hand_id + seat) % 2 == 0:
                line = _pick_fresh(PRESSURE_QUIPS, hand_id + step + seat, recent_texts)
            else:
                line = _pick_fresh(STREET_QUIPS[street], hand_id + seat, recent_texts)
            if line:
                return line, None

    return None, None


class StatusWriter:
    """Observer side-channel: atomically publishes what this seat is doing.

    Written for the operator's spectator (thinking indicator and model health);
    it never reaches the table. Fields are whitelisted by the spectator before
    anything is streamed, so nothing card-derived may be added here.
    """

    def __init__(self, path, model=None, meta=None):
        self.path = Path(path)
        self.model = model
        self.meta = {k: v for k, v in (meta or {}).items() if v is not None}
        self._last = None

    def _write(self, data):
        key = json.dumps(data, sort_keys=True)
        if key == self._last:
            return
        self._last = key
        payload = dict(self.meta)
        if self.model:
            payload["model"] = self.model
        payload.update(data)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload))
        os.replace(tmp, self.path)

    def waiting(self):
        self._write({"state": "waiting"})

    def thinking(self, obs):
        self._write({"state": "thinking", "hand_id": obs["hand_id"], "turn": obs["turn"],
                     "street": obs["street"]})

    def acted(self, obs, action, outcome, latency_ms):
        self._write({"state": "acted", "hand_id": obs["hand_id"], "turn": obs["turn"],
                     "street": obs["street"], "action": action.get("action"),
                     "outcome": outcome, "latency_ms": latency_ms})

    def done(self):
        self._write({"state": "done"})


def play(client, policy, reporter=None, *, chat_enabled=False, chat_name=None):
    last = None
    accepted = rejected = 0
    if reporter:
        reporter.waiting()
    while True:
        status, obs = client.request("GET", "/observation")
        if status == 202:
            time.sleep(0.05)
            continue
        if status != 200:
            raise RuntimeError(f"observation failed ({status})")
        if obs["session_done"]:
            if reporter:
                reporter.done()
            return accepted, rejected
        key = (obs["hand_id"], obs["turn"])
        if obs["legal"] and key != last:
            if chat_enabled:
                chat_path = "/chat?" + urlencode({"name": chat_name}) if chat_name else "/chat"
                c_status, c_data = client.request("GET", chat_path)
                policy.chat_context = c_data if c_status == 200 else None
                g_status, g_data = client.request("GET", "/coaching")
                policy.coaching_context = g_data if g_status == 200 else None
            if reporter:
                reporter.thinking(obs)
            started = time.monotonic()
            choices = policy(obs) or ()
            latency_ms = int((time.monotonic() - started) * 1000)
            if not choices and reporter:
                reporter.acted(obs, {"action": "none"}, "fallback-silent", latency_ms)
            for choice in choices:
                body = dict(schema="holdem.act/1", hand_id=key[0], turn=key[1], **choice)
                status, _ = client.request("POST", "/action", body)
                if status not in (200, 409, 422):
                    raise RuntimeError(f"action failed ({status})")
                accepted += status == 200
                rejected += status == 422
                report = getattr(policy, "report", None) or {}
                if status == 200 and chat_enabled and report.get("say"):
                    chat_body = {"schema": "holdem.chat/1", "text": report["say"]}
                    if chat_name:
                        chat_body["name"] = chat_name
                    if report.get("to_seat") is not None:
                        chat_body["to_seat"] = report["to_seat"]
                    p_status, _ = client.request("POST", "/chat", chat_body)
                    if p_status not in (200, 400, 429):
                        raise RuntimeError(f"chat failed ({p_status})")
                if reporter:
                    if status == 409:
                        outcome = "fallback-late"
                    elif status == 422:
                        outcome = "rejected"
                    else:
                        outcome = report.get("outcome", "heuristic")
                    reporter.acted(obs, choice, outcome, latency_ms)
            last = key
        time.sleep(0.01)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=["house", "guest", "chaos", "blueprint"], default="guest")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--seat-file", type=Path)
    source.add_argument("--stdio", action="store_true", help="exchange HTTP on standard streams")
    parser.add_argument("--model", help="use a local chat-completions model as the seat policy")
    parser.add_argument("--model-port", type=int, default=18440)
    parser.add_argument("--system-prompt", default="Play no-limit Texas Hold'em.")
    parser.add_argument("--strategy-file", type=Path)
    parser.add_argument("--blueprint", type=Path, help="play a trained solver blueprint")
    parser.add_argument("--distribution-log", type=Path, help="append (distribution, draw, action) JSONL here")
    parser.add_argument("--status-file", type=Path,
                        help="observer side-channel: publish thinking/model-health status here")
    parser.add_argument("--name", help="persona/seat name for shared table chat")
    parser.add_argument("--chat", action="store_true", help="enable turn-coupled shared table chat")
    parser.add_argument("--seat-names", nargs="+", help="persona names indexed by seat")
    args = parser.parse_args()
    if args.role == "blueprint" and not args.blueprint:
        parser.error("--role blueprint requires --blueprint PATH")
    if args.blueprint:
        from solver.agent import BlueprintPolicy
        from solver.blueprint import Blueprint

        policy = BlueprintPolicy(Blueprint.load(args.blueprint), args.distribution_log)
        driver = f"blueprint ({args.blueprint.stem})"
        prompt_text = f"MCCFR solver blueprint loaded from {args.blueprint.name}"
    elif args.model:
        from gateway.hosted import model_choice
        instructions = args.system_prompt
        if args.strategy_file:
            instructions += "\n" + args.strategy_file.read_text()
        seat_names = {i: n for i, n in enumerate(args.seat_names)} if args.seat_names else None

        def policy(obs):
            report = {}
            ctx = getattr(policy, "chat_context", None)
            if ctx is not None:
                ctx = dict(ctx, your_name=args.name, seat_names=seat_names)
            choice = model_choice(obs, args.model, args.model_port, instructions, report,
                                  chat_context=ctx,
                                  coaching_context=getattr(policy, "coaching_context", None))
            policy.report = report
            return [choice]

        driver = args.model
        prompt_text = instructions if instructions.strip() else "(No system prompt: raw base model control)"
    else:
        state = {"stage": 0}

        def policy(obs):
            choices = apply_coaching(choose(obs, args.role, state), obs,
                                     getattr(policy, "coaching_context", None))
            say, to_seat = scripted_say(getattr(policy, "chat_context", None), obs, state, args.role)
            report = {}
            if say:
                report["say"] = say
                if to_seat is not None:
                    report["to_seat"] = to_seat
            policy.report = report
            return choices

        driver = args.name or args.role
        prompt_text = {
            "house": "Reference house heuristic: min-raise preflop when facing the big blind, otherwise check or call.",
            "guest": "Reference guest heuristic: check when free, otherwise call.",
            "chaos": "Scripted chaos agent: two illegal actions, one silent timeout, then check or call.",
        }[args.role]
    if args.seat_file:
        seat = json.loads(args.seat_file.read_text())
        client = SeatClient(seat["port"], seat["token"])
    else:
        client = SeatClient(0, os.environ.pop("DMH_SEAT_TOKEN"), stdio=True)
    status_meta = {
        "role": "model" if args.model else args.role,
        "name": args.name,
        "prompt": prompt_text[:2000],
        "chat": bool(args.chat),
        "model_port": args.model_port if args.model else None,
    }
    reporter = StatusWriter(args.status_file, model=driver, meta=status_meta) if args.status_file else None
    try:
        accepted, rejected = play(client, policy, reporter, chat_enabled=args.chat, chat_name=args.name)
        print(json.dumps({"role": args.role, "accepted": accepted, "rejected": rejected}),
              file=sys.stderr if args.stdio else sys.stdout)
    finally:
        client.http.close()


if __name__ == "__main__":
    main()
