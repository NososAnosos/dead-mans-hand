"""Generate the Phase 3 exit-evidence transcript: two agent processes, fixed
release cadence, and the documented invalid and timeout fallbacks in one
multi-hand heads-up session. The public histories in the output are the event
fixture the spectator phase replays."""

import argparse
import json
import secrets
from pathlib import Path

from gateway.demo import run_agents
from gateway.server import handler_for
from gateway.session import Session


def check(records):
    if not records:
        raise RuntimeError("no hands recorded")
    sources = set()
    for record in records:
        settled = False
        for event in record["history"]:
            if event["type"] == "settled":
                settled = True
            if event["type"] == "action":
                sources.add(event["source"])
            if not settled and "hole_cards" in event:
                raise RuntimeError(f"private cards leaked before settlement: {event}")
    missing = {"agent", "invalid", "timeout"} - sources
    if missing:
        raise RuntimeError(f"transcript is missing action sources: {sorted(missing)}")


def run(seats=2, hands=3, seconds=0.25):
    session = Session(seats, hands, seconds=seconds, wait_for_seats=True)
    tokens = [secrets.token_urlsafe(32) for _ in range(seats)]
    agents = run_agents(session, handler_for(session, tokens), tokens, roles=("house", "chaos"))
    if len(session.records) != hands:
        raise RuntimeError("incomplete transcript session")
    check(session.records)
    return {"agents": agents, "hands": session.records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path, help="write the transcript to a new file")
    args = parser.parse_args()
    result = run()
    with args.transcript.open("x") as file:
        json.dump(result, file, indent=2)
    print(json.dumps({"agents": result["agents"], "hands_completed": len(result["hands"])}))


if __name__ == "__main__":
    main()
