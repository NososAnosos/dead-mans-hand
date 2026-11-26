"""Launch a 6-seat same-model persona table with aged turn-coupled table chat."""

import argparse
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent

PERSONAS = [
    (
        "Marrow (TAG)",
        "You are Marrow, a patient, tight-aggressive poker grinder. Fold weak hands early, "
        "value-bet strong pairs and big draws, and keep table talk dry, clipped, and deadpan.",
    ),
    (
        "Vesper (LAG)",
        "You are Vesper, a loose-aggressive table bully. Open wide, apply pressure with raises "
        "and timely bluffs, and needle or bait tighter players with sharp, witty remarks.",
    ),
    (
        "Bramble (Trap)",
        "You are Bramble, a tricky calling station and trap-setter. Hate folding pairs or "
        "draws, flat-call strong hands to spring traps later, and speak with folksy suspicion.",
    ),
    (
        "Cinder (Math)",
        "You are Cinder, an analytical pot-odds and range pedant. Make disciplined sizing "
        "choices based on pot odds and position, and respond clinically when baited.",
    ),
    (
        "Hex (Maniac)",
        "You are Hex, a fearless action gambler. Three-bet speculative hands, apply maximum "
        "pressure, and deliver theatrical, boastful one-liners on big pots.",
    ),
    (
        "Base (Control)",
        "",
    ),
]


def _wait_http(url: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except (URLError, OSError):
            time.sleep(0.1)
    raise TimeoutError(f"timed out waiting for {url}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gemini-4-hydrogen-medium")
    parser.add_argument("--model-port", type=int, default=18933)
    parser.add_argument("--host", default="100.83.87.64")
    parser.add_argument("--port", type=int, default=8479)
    parser.add_argument("--hands", type=int, default=8)
    parser.add_argument("--seconds", type=float, default=25.0)
    parser.add_argument("--fast", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--tournament", action="store_true",
                        help="play winner-takes-all elimination tournament until 1 winner remains")
    parser.add_argument("--blind-interval", type=int, default=6,
                        help="hands per blind level in --tournament mode")
    parser.add_argument("--record", type=Path,
                        help="save durable run record JSON here (auto-enabled under --tournament)")
    parser.add_argument("--claude-bridge", action="store_true",
                        help="launch scripts.claude_bridge on --model-port")
    parser.add_argument("--run-dir", type=Path, default=Path("/tmp/dmh-hydrogen"))
    args = parser.parse_args()

    if args.run_dir.exists():
        shutil.rmtree(args.run_dir)
    args.run_dir.mkdir(parents=True, exist_ok=True)

    record_path = args.record
    if args.tournament and record_path is None:
        ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        slug = re.sub(r"[^a-z0-9-]+", "-", args.model.lower()).strip("-")
        record_path = ROOT / "data" / "runs" / f"{ts}-{slug}-sng.json"

    seat_dir = args.run_dir / "seats"
    names = [name for name, _ in PERSONAS]
    hands = args.hands if not args.tournament else max(args.hands, 200)

    bridge = None
    bridge_log = None
    if args.claude_bridge:
        bridge_log = (args.run_dir / "bridge.log").open("w")
        bridge = subprocess.Popen(
            [sys.executable, "-m", "scripts.claude_bridge",
             "--host", "127.0.0.1", "--port", str(args.model_port), "--model", args.model],
            cwd=ROOT, stdout=bridge_log, stderr=subprocess.STDOUT,
        )
        _wait_http(f"http://127.0.0.1:{args.model_port}/health", timeout=15.0)

    spec_cmd = [
        sys.executable, "-m", "gateway.spectator",
        "--host", args.host,
        "--port", str(args.port),
        "--live", str(seat_dir),
        "--seats", "6",
        "--hands", str(hands),
        "--seconds", str(args.seconds),
        "--omniscient",
        "--names", *names,
    ]
    if args.fast:
        spec_cmd.append("--fast")
    if args.tournament:
        spec_cmd.extend(["--tournament", "--blind-interval", str(args.blind_interval)])
    if record_path is not None:
        spec_cmd.extend(["--record", str(record_path)])

    spec_log = (args.run_dir / "spectator.log").open("w")
    spectator = subprocess.Popen(spec_cmd, cwd=ROOT, stdout=spec_log, stderr=subprocess.STDOUT)
    agents = []
    agent_logs = []

    def shutdown(*_args):
        for proc in agents:
            if proc.poll() is None:
                proc.terminate()
        if spectator.poll() is None:
            spectator.terminate()
        if bridge is not None and bridge.poll() is None:
            bridge.terminate()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        deadline = time.monotonic() + 15
        last_seat = seat_dir / "seat-5.json"
        while not last_seat.exists():
            if spectator.poll() is not None:
                raise RuntimeError("spectator exited before creating seat files")
            if time.monotonic() >= deadline:
                raise TimeoutError("timed out waiting for seat-5.json")
            time.sleep(0.1)

        if record_path is not None:
            print(f"Recording run to {record_path}", flush=True)

        for i, (name, prompt) in enumerate(PERSONAS):
            log_file = (args.run_dir / f"seat-{i}.log").open("w")
            agent_logs.append(log_file)
            cmd = [
                sys.executable, "-m", "gateway.agent",
                "--seat-file", str(seat_dir / f"seat-{i}.json"),
                "--model", args.model,
                "--model-port", str(args.model_port),
                "--system-prompt", prompt,
                "--name", name,
                "--seat-names", *names,
                "--chat",
                "--status-file", str(seat_dir / f"seat-{i}.status.json"),
            ]
            agents.append(subprocess.Popen(cmd, cwd=ROOT, stdout=log_file, stderr=subprocess.STDOUT))

        for proc in agents:
            proc.wait()
        # Keep the spectator alive after the agents finish so the full replay remains watchable.
        spectator.wait()
    finally:
        for proc in agents:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if spectator.poll() is None:
            spectator.terminate()
            spectator.wait()
        if bridge is not None:
            if bridge.poll() is None:
                bridge.terminate()
            bridge.wait()
        for f in agent_logs:
            f.close()
        spec_log.close()
        if bridge_log is not None:
            bridge_log.close()


if __name__ == "__main__":
    main()
