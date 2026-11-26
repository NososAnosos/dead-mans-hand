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
        self.token = token
        self.http = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        if stdio:
            self.http.sock = StdioTransport()

    def request(self, method, path, body=None):
        self.http.request(method, path, body=json.dumps(body) if body is not None else None,
                          headers={"Authorization": "Bearer " + self.token,
                                   "Content-Type": "application/json"})
        reply = self.http.getresponse()
        return reply.status, json.loads(reply.read())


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
            choice = model_choice(obs, args.model, args.model_port, instructions, report, chat_context=ctx)
            policy.report = report
            return [choice]

        driver = args.model
        prompt_text = instructions if instructions.strip() else "(No system prompt: raw base model control)"
    else:
        state = {"stage": 0}

        def policy(obs):
            return choose(obs, args.role, state)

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
