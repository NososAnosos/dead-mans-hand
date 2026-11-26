"""A finite multi-process HTTP rehearsal, including in offline build environments."""

import argparse
import itertools
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path

from gateway.server import handler_for
from gateway.session import Session


def run(seats=2, hands=3):
    session = Session(seats, hands, seconds=0.25, wait_for_seats=True)
    tokens = [secrets.token_urlsafe(32) for _ in range(seats)]
    agents = run_agents(session, handler_for(session, tokens), tokens)
    if len(session.records) != hands or not all(agent["accepted"] for agent in agents):
        raise RuntimeError("incomplete multi-hand demo")
    return {"agents": agents, "hands": session.records}


def run_agents(session, handler, tokens, roles=("house", "guest")):
    class PipeHandler(handler):
        def setup(self):
            self.rfile, self.wfile = self.request

    jobs = []
    with ExitStack() as stack:
        for token, role in zip(tokens, itertools.cycle(roles)):
            proc = subprocess.Popen(
                [sys.executable, "-m", "gateway.agent", "--stdio", "--role", role],
                env=dict(os.environ, DMH_SEAT_TOKEN=token),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            stack.callback(proc.wait)
            stack.callback(proc.kill)
            threading.Thread(target=PipeHandler, args=((proc.stdout, proc.stdin), ("local", 0), None),
                             daemon=True).start()
            jobs.append(proc)
        end = time.monotonic() + 90
        while any(job.poll() is None for job in jobs):
            if time.monotonic() >= end:
                raise RuntimeError("demo exceeded 90 seconds")
            session.tick()
            time.sleep(0.01)
        if any(job.returncode for job in jobs):
            raise RuntimeError(next(job.stderr.read().decode() for job in jobs if job.returncode))
        agents = [json.loads(job.stderr.read()) for job in jobs]
    return agents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcript", type=Path, help="write the public hand histories to a new file")
    parser.add_argument("--seats", type=int, choices=[2, 6], default=2)
    args = parser.parse_args()
    result = run(args.seats)
    if args.transcript:
        with args.transcript.open("x") as file:
            json.dump(result, file, indent=2)
    print(json.dumps({"agents": result["agents"], "hands_completed": len(result["hands"])}))


if __name__ == "__main__":
    main()
