"""Blueprint pipeline: abstraction sanity, MCCFR smoke, and the exit-criterion
seat: a trained blueprint plays a full session through the gateway over
loopback TCP, inside the shared decision clock, logging every distribution."""

import json
import subprocess
import sys
import time
from pathlib import Path

from solver.abstraction import _equity, bucket, preflop_key
from solver.blueprint import Blueprint

ROOT = Path(__file__).parent.parent


def test_preflop_keys_are_canonical():
    assert preflop_key(["As", "Ah"]) == "AA"
    assert preflop_key(["Kh", "As"]) == preflop_key(["Ac", "Kd"]) == "AKo"
    assert preflop_key(["Ks", "As"]) == "AKs"
    assert preflop_key(["2d", "7c"]) == "72o"
    assert len({preflop_key([a, b]) for a in ("As", "Ah") for b in ("Kd", "Kh", "Ks")}) >= 2


def test_equity_buckets_order_obvious_hands():
    board = ("Qd", "9c", "4s")
    strong = _equity(("As", "Ah"), board)
    weak = _equity(("7h", "2c"), board)
    assert strong > 0.75 > 0.25 > weak
    # Buckets are deterministic: same (hole, board) always lands in the same bin.
    assert bucket(["As", "Ah"], list(board)) == bucket(["As", "Ah"], list(board))
    assert bucket(["As", "Ah"], []) == "AA"


def test_equity_buckets_are_stable_across_processes():
    code = "from solver.abstraction import bucket; print(bucket(['As','Ah'], ['Qd','9c','4s']))"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == bucket(["As", "Ah"], ["Qd", "9c", "4s"])


def test_mccfr_smoke_deterministic_and_normalized(tmp_path):
    a, b = Blueprint(), Blueprint()
    a.train(60, seed=7)
    b.train(60, seed=7)
    assert a.ssum == b.ssum and len(a.ssum) > 30
    for row in a.ssum.values():
        assert all(v >= 0 for v in row.values())
    labels = ["f", "c", "p"]
    sigma = a.strategy("P:AA:", labels)
    assert abs(sum(sigma) - 1) < 1e-9
    assert a.strategy("never-seen-infoset", labels) == [0.0, 1.0, 0.0]  # check/call fallback
    path = tmp_path / "bp.json"
    a.save(path)
    loaded = Blueprint.load(path)
    assert loaded.strategy("P:AA:", labels) == a.strategy("P:AA:", labels)
    assert loaded.iterations == 60


def test_blueprint_seat_completes_hands_over_tcp_within_the_clock(tmp_path):
    blueprint = Blueprint()
    blueprint.train(60, seed=11)
    blueprint_path = tmp_path / "blueprint.json"
    blueprint.save(blueprint_path)
    log_path = tmp_path / "distributions.jsonl"

    seat_dir = tmp_path / "seats"
    server = subprocess.Popen(
        [sys.executable, "-m", "gateway.server", str(seat_dir), "--seats", "2",
         "--hands", "3", "--seconds", "0.5"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    agents = []
    try:
        deadline = time.monotonic() + 30
        seats = []
        for i in range(2):
            path = seat_dir / f"seat-{i}.json"
            while not path.exists():
                assert server.poll() is None, server.stderr.read()
                assert time.monotonic() < deadline, "seat file never appeared"
                time.sleep(0.05)
            seats.append(json.loads(path.read_text()))

        agents.append(subprocess.Popen(
            [sys.executable, "-m", "gateway.agent", "--seat-file", str(seat_dir / "seat-0.json"),
             "--role", "house"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        agents.append(subprocess.Popen(
            [sys.executable, "-m", "gateway.agent", "--seat-file", str(seat_dir / "seat-1.json"),
             "--role", "blueprint", "--blueprint", str(blueprint_path),
             "--distribution-log", str(log_path)],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        for agent in agents:
            out, err = agent.communicate(timeout=120)
            assert agent.returncode == 0, err
            summary = json.loads(out)
            assert summary["accepted"] > 0
            assert summary["rejected"] == 0  # every blueprint action landed inside the clock
    finally:
        for proc in agents:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        server.terminate()
        server.communicate(timeout=10)

    entries = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert len(entries) > 0
    for entry in entries:
        assert 0.0 <= entry["draw"] < 1.0
        assert entry["action"] in entry["distribution"]
        assert abs(sum(entry["distribution"].values()) - 1) < 1e-9


def test_blueprint_policy_reports_trained_and_off_tree_outcomes():
    from gateway.session import Session
    from solver.agent import BlueprintPolicy

    blueprint = Blueprint()
    room = Session(2, hands=1, fast=True)
    obs = room.observe(0)
    trained_key = f"P:{preflop_key(obs['hole_cards'])}:"
    blueprint.ssum[trained_key] = {"f": 0.0, "c": 1.0, "p": 0.0}

    policy = BlueprintPolicy(blueprint)
    policy(obs)
    assert policy.report == {"outcome": "blueprint"}

    unseen_obs = dict(obs, history=[{"type": "action", "street": "preflop", "action": "bet_to"}] * 5)
    policy(unseen_obs)
    assert policy.report == {"outcome": "fallback-off-tree"}
