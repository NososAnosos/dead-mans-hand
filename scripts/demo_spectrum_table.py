"""Run a demo table where each seat is a different model, and record it.

Same machinery as scripts/run_hydrogen_table.py, except every seat gets its own
model and endpoint: the room shows a spectrum of current models (Gemini 4,
Claude Sonnet/Opus 5.5, GPT-OSS 120B, Gemini 3.8 Flash, Muse Wonder) sitting at
one table. Decisions and table chat come from that seat's own model; when a model
is slow or answers off-menu the seat falls back to check/fold and the status file
records which happened, so the run is auditable after the fact.

Writes to <run-dir>: spectator.log, seat-N.log, seat-N.status.json, roster.json
and (with --record) the durable hand-by-hand record.

    python -m scripts.demo_spectrum_table --hands 20 --seconds 25 \
        --run-dir data/demo/$(date -u +%Y%m%dT%H%M%SZ)

Add --local to drive every seat from the on-box Ollama model (qwen3:4b-instruct) instead
(a 20-second smoke test that costs no quota).
"""

import argparse
import json
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent

# (seat label on camera, model id, endpoint port, persona prompt index)
ROSTER = [
    ("Gemini 4 Hydrogen", "gemini-4-hydrogen-high", 18933, 0),
    ("Claude Sonnet 5.5", "claude-sonnet-5-5-high", 18933, 1),
    ("Claude Opus 5.5", "claude-opus-5-5-high", 18933, 2),
    ("GPT-OSS 120B", "gpt-oss-120b-medium", 18933, 3),
    ("Gemini 3.8 Flash", "gemini-3.8-flash-high", 18933, 4),
    ("Muse Wonder 1.0", "muse-wonder-1.0", 18932, 5),
]


def _wait_http(url, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1.0) as res:
                if res.status == 200:
                    return
        except Exception:
            time.sleep(0.2)
    raise TimeoutError(f"{url} did not answer in {timeout}s")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8481)
    parser.add_argument("--hands", type=int, default=20)
    parser.add_argument("--seconds", type=float, default=25.0)
    parser.add_argument("--fast", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--tournament", action="store_true")
    parser.add_argument("--blind-interval", type=int, default=6)
    parser.add_argument("--to-a-champion", action="store_true",
                        help="play on past --hands until one seat holds every chip")
    parser.add_argument("--local", action="store_true",
                        help="drive all six seats from lfm3-omni-2b:18440 (smoke test, no quota)")
    parser.add_argument("--run-dir", type=Path, default=Path("data/demo/spectrum"))
    parser.add_argument("--exit-when-done", action="store_true",
                        help="exit once the hands are played instead of leaving the replay up")
    parser.add_argument("--roster", type=Path, help="JSON roster to use instead of the built-in one")
    args = parser.parse_args()

    from scripts.run_hydrogen_table import PERSONAS  # the persona prompts, unchanged

    roster = ROSTER
    if args.roster:
        roster = [(r["name"], r["model"], int(r["port"]), int(r.get("persona", i)))
                  for i, r in enumerate(json.loads(args.roster.read_text()))]
    if args.local:
        roster = [(name, "qwen3:4b-instruct-2507-q4_K_M", 11434, idx) for name, _m, _p, idx in roster]

    names = [name for name, _m, _p, _i in roster]
    seats = len(roster)
    hands = args.hands if not args.to_a_champion else max(args.hands, 200)

    run_dir = args.run_dir
    run_dir.mkdir(parents=True, exist_ok=True)
    seat_dir = run_dir / "seats"          # spectator creates it itself (must not exist)
    record_path = run_dir / "record.json"
    (run_dir / "roster.json").write_text(json.dumps(
        [{"name": n, "model": m, "port": p, "persona_index": i, "prompt": PERSONAS[i % len(PERSONAS)][1]}
         for n, m, p, i in roster], indent=2))

    spec_cmd = [
        sys.executable, "-m", "gateway.spectator",
        "--host", args.host, "--port", str(args.port),
        "--live", str(seat_dir),
        "--seats", str(seats),
        "--hands", str(hands),
        "--seconds", str(args.seconds),
        "--omniscient",
        "--names", *names,
        "--record", str(record_path),
    ]
    if args.fast:
        spec_cmd.append("--fast")
    if args.tournament:
        spec_cmd.extend(["--tournament", "--blind-interval", str(args.blind_interval)])

    spec_log = (run_dir / "spectator.log").open("w")
    spectator = subprocess.Popen(spec_cmd, cwd=ROOT, stdout=spec_log, stderr=subprocess.STDOUT)
    agents, agent_logs = [], []
    print(f"spectator on http://{args.host}:{args.port}/  run dir {run_dir}", flush=True)

    def shutdown(*_a):
        for proc in agents:
            if proc.poll() is None:
                proc.terminate()
        if spectator.poll() is None:
            spectator.terminate()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        deadline = time.monotonic() + 20
        while not (seat_dir / f"seat-{seats - 1}.json").exists():
            if spectator.poll() is not None:
                raise RuntimeError("spectator exited before it wrote the seat files; see spectator.log")
            if time.monotonic() >= deadline:
                raise TimeoutError("timed out waiting for the last seat file")
            time.sleep(0.1)

        for port in {p for _n, _m, p, _i in roster}:
            _wait_http(f"http://127.0.0.1:{port}/v1/models", timeout=20.0)

        for i, (name, model, port, persona_index) in enumerate(roster):
            log_file = (run_dir / f"seat-{i}.log").open("w")
            agent_logs.append(log_file)
            cmd = [
                sys.executable, "-m", "gateway.agent",
                "--seat-file", str(seat_dir / f"seat-{i}.json"),
                "--status-file", str(seat_dir / f"seat-{i}.status.json"),
                "--model", model,
                "--model-port", str(port),
                "--system-prompt", PERSONAS[persona_index % len(PERSONAS)][1],
                "--name", name,
                "--seat-names", *names,
                "--chat",
            ]
            agents.append(subprocess.Popen(cmd, cwd=ROOT, stdout=log_file, stderr=subprocess.STDOUT))
            print(f"seat {i + 1}: {name} on {model} (:{port})", flush=True)

        for proc in agents:
            proc.wait()
        print(f"table finished; record at {record_path}", flush=True)
        if args.exit_when_done:
            return
        spectator.wait()
    finally:
        for proc in agents:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if spectator.poll() is None:
            spectator.terminate()
            spectator.wait()
        for f in agent_logs:
            f.close()
        spec_log.close()


if __name__ == "__main__":
    main()
