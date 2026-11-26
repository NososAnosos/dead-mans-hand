"""Generate Phase 3 exit-evidence transcripts: two agent processes playing one
multi-hand heads-up session at the fixed release cadence. With the default
house+chaos roles the session also exercises the documented invalid and timeout
fallbacks; house+guest records a clean two-process session. The public
histories in the output are the event fixture the spectator phase replays, and
the session block records the cadence mode the evidence came from."""

import argparse
import base64
import itertools
import json
import secrets
from pathlib import Path

from gateway.demo import run_agents
from gateway.server import handler_for
from gateway.session import Session

ROLES = ("house", "guest", "chaos")
FALLBACK_SOURCES = frozenset({"agent", "invalid", "timeout"})


def _secret_forms(seed, salt):
    """Text encodings a leaked seed or salt could take inside JSON."""
    hexes, b64 = set(), set()
    for raw in (seed, salt):
        hexes.add(raw.hex())
        b64.add(base64.b64encode(raw).decode().rstrip("="))
        b64.add(base64.urlsafe_b64encode(raw).decode().rstrip("="))
    return hexes, b64


def _leaks_secret(text, forms):
    hexes, b64 = forms
    lowered = text.lower()
    return any(h in lowered for h in hexes) or any(b in text for b in b64)


def check(records, *, required_sources=FALLBACK_SOURCES, session=None, reveals=None,
          observations=None):
    """Reject transcripts that break the evidence policy.

    `session` is the metadata block; when given it must say fast is false.
    `reveals` lists each hand's post-settlement (seed, salt) from Hand.reveal(),
    in record order; no pre-settlement event may contain either value.
    `observations` maps hand_id to the serialized observations served before
    that hand settled; none may contain the hand's seed or salt either.
    """
    if not records:
        raise RuntimeError("no hands recorded")
    if session is not None and session.get("fast") is not False:
        raise RuntimeError("transcript must come from a fixed-cadence session (fast is not false)")
    if reveals is not None and len(reveals) != len(records):
        raise RuntimeError("expected one seed/salt reveal per recorded hand")
    sources = set()
    for index, record in enumerate(records):
        forms = _secret_forms(*reveals[index]) if reveals is not None else None
        settled = False
        for event in record["history"]:
            if event["type"] == "settled":
                settled = True
            if event["type"] == "action":
                sources.add(event["source"])
            if not settled and "hole_cards" in event:
                raise RuntimeError(f"private cards leaked before settlement: {event}")
            if not settled and forms and _leaks_secret(json.dumps(event), forms):
                raise RuntimeError(f"seed or salt leaked before settlement: {event}")
        if forms and observations is not None:
            for text in observations.get(record["hand_id"], ()):
                if _leaks_secret(text, forms):
                    raise RuntimeError(f"seed or salt leaked in a hand {record['hand_id']} observation")
    missing = set(required_sources) - sources
    if missing:
        raise RuntimeError(f"transcript is missing action sources: {sorted(missing)}")


class _EvidenceSession(Session):
    """Records post-settlement reveals and pre-settlement observations for check().

    Overrides only observe pass-through and settlement bookkeeping; release,
    projection and submission behavior are the unchanged Session's.
    """

    def __init__(self, *args, **kwargs):
        self.reveals = []
        self.observed = {}
        super().__init__(*args, **kwargs)

    def _finish(self):
        super()._finish()
        self.reveals.append(self.hand.reveal())

    def observe(self, seat):
        with self.lock:
            obs = super().observe(seat)
            if "hand_id" in obs and not self.hand.is_complete:
                # The countdown is an integer and cannot carry a seed; dropping it
                # lets repeated polls of the same decision collapse to one entry.
                text = json.dumps({k: v for k, v in obs.items() if k != "time_remaining_ms"},
                                  sort_keys=True)
                self.observed.setdefault(obs["hand_id"], set()).add(text)
            return obs


def run(seats=2, hands=3, seconds=0.25, roles=("house", "chaos")):
    if not roles or any(role not in ROLES for role in roles):
        raise ValueError(f"roles must be drawn from {ROLES}")
    session = _EvidenceSession(seats, hands, seconds=seconds, wait_for_seats=True)
    tokens = [secrets.token_urlsafe(32) for _ in range(seats)]
    agents = run_agents(session, handler_for(session, tokens), tokens, roles=tuple(roles))
    if len(session.records) != hands:
        raise RuntimeError("incomplete transcript session")
    if not all(agent["accepted"] for agent in agents):
        raise RuntimeError("an agent finished without an accepted action")
    meta = {"fast": session.fast, "seconds": session.seconds, "seats": seats, "hands": hands,
            "roles": [role for _, role in zip(tokens, itertools.cycle(roles))]}
    required = FALLBACK_SOURCES if "chaos" in roles else {"agent"}
    check(session.records, required_sources=required, session=meta,
          reveals=session.reveals, observations=session.observed)
    if "chaos" not in roles:
        fallbacks = {event["source"] for record in session.records for event in record["history"]
                     if event["type"] == "action"} - {"agent"}
        if fallbacks:
            raise RuntimeError(f"cooperative session hit fallbacks: {sorted(fallbacks)}")
    return {"session": meta, "agents": agents, "hands": session.records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path, help="write the transcript to a new file")
    parser.add_argument("--roles", nargs=2, choices=ROLES, default=["house", "chaos"],
                        metavar="ROLE", help="seat roles, default: house chaos")
    args = parser.parse_args()
    result = run(roles=tuple(args.roles))
    with args.transcript.open("x") as file:
        json.dump(result, file, indent=2)
    print(json.dumps({"session": result["session"], "agents": result["agents"],
                      "hands_completed": len(result["hands"])}))


if __name__ == "__main__":
    main()
