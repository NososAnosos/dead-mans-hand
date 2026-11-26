"""Automates the documented loopback-TCP check in docs/AGENT-GATEWAY.md: one
table server process and two independent agent processes over real TCP."""

import http.client
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
HANDS = 3


def read_seat(path, server, deadline):
    while True:
        if server.poll() is not None:
            raise AssertionError(f"server exited early: {server.stderr.read()}")
        try:
            seat = json.loads(path.read_text())
            if {"port", "token"} <= seat.keys():
                return seat
        except (FileNotFoundError, ValueError):
            pass
        if time.monotonic() >= deadline:
            raise AssertionError(f"seat file never appeared: {path}")
        time.sleep(0.05)


def test_house_and_guest_processes_finish_a_session_over_loopback_tcp(tmp_path):
    seat_dir = tmp_path / "seats"
    # Ranked fixed-cadence release (no --fast). The default 5 s clock would take
    # about two minutes; 0.5 s keeps the test short with headroom so a loaded
    # host does not turn an agent decision into a timeout fallback.
    server = subprocess.Popen(
        [sys.executable, "-m", "gateway.server", str(seat_dir), "--seats", "2",
         "--hands", str(HANDS), "--seconds", "0.5"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    agents = []
    try:
        deadline = time.monotonic() + 30
        seats = [read_seat(seat_dir / f"seat-{i}.json", server, deadline) for i in range(2)]
        assert seats[0]["port"] == seats[1]["port"]
        for i, role in enumerate(("house", "guest")):
            agents.append(subprocess.Popen(
                [sys.executable, "-m", "gateway.agent", "--seat-file",
                 str(seat_dir / f"seat-{i}.json"), "--role", role],
                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        results = []
        for role, agent in zip(("house", "guest"), agents):
            out, err = agent.communicate(timeout=120)
            assert agent.returncode == 0, err
            summary = json.loads(out)
            assert summary["role"] == role
            assert summary["accepted"] > 0
            assert summary["rejected"] == 0
            results.append(summary)

        assert server.poll() is None, "server should keep serving completed histories"
        conn = http.client.HTTPConnection("127.0.0.1", seats[0]["port"], timeout=10)
        try:
            conn.request("GET", "/history", headers={"Authorization": "Bearer " + seats[0]["token"]})
            reply = conn.getresponse()
            assert reply.status == 200
            hands = json.loads(reply.read())["hands"]
        finally:
            conn.close()
        assert [record["hand_id"] for record in hands] == list(range(1, HANDS + 1))
        actions = 0
        for record in hands:
            settled = False
            for event in record["history"]:
                if event["type"] == "settled":
                    settled = True
                if event["type"] == "action":
                    actions += 1
                    assert event["source"] == "agent"
                assert settled or "hole_cards" not in event
            assert settled
        assert actions == sum(summary["accepted"] for summary in results)
    finally:
        for proc in agents:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        server.terminate()
        try:
            server.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.communicate()
