"""Example guest and reference players using only the authenticated HTTP API."""

import argparse
import http.client
import json
import os
import sys
import time
from pathlib import Path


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


def play(client, policy):
    last = None
    accepted = rejected = 0
    while True:
        status, obs = client.request("GET", "/observation")
        if status == 202:
            time.sleep(0.05)
            continue
        if status != 200:
            raise RuntimeError(f"observation failed ({status})")
        if obs["session_done"]:
            return accepted, rejected
        key = (obs["hand_id"], obs["turn"])
        if obs["legal"] and key != last:
            for choice in policy(obs) or ():
                body = dict(schema="holdem.act/1", hand_id=key[0], turn=key[1], **choice)
                status, _ = client.request("POST", "/action", body)
                if status not in (200, 409, 422):
                    raise RuntimeError(f"action failed ({status})")
                accepted += status == 200
                rejected += status == 422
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
    args = parser.parse_args()
    if args.role == "blueprint" and not args.blueprint:
        parser.error("--role blueprint requires --blueprint PATH")
    if args.blueprint:
        from solver.agent import BlueprintPolicy
        from solver.blueprint import Blueprint

        policy = BlueprintPolicy(Blueprint.load(args.blueprint), args.distribution_log)
    elif args.model:
        from gateway.hosted import model_choice
        instructions = args.system_prompt
        if args.strategy_file:
            instructions += "\n" + args.strategy_file.read_text()

        def policy(obs):
            return [model_choice(obs, args.model, args.model_port, instructions)]
    else:
        state = {"stage": 0}

        def policy(obs):
            return choose(obs, args.role, state)
    if args.seat_file:
        seat = json.loads(args.seat_file.read_text())
        client = SeatClient(seat["port"], seat["token"])
    else:
        client = SeatClient(0, os.environ.pop("DMH_SEAT_TOKEN"), stdio=True)
    try:
        accepted, rejected = play(client, policy)
        print(json.dumps({"role": args.role, "accepted": accepted, "rejected": rejected}),
              file=sys.stderr if args.stdio else sys.stdout)
    finally:
        client.http.close()


if __name__ == "__main__":
    main()
