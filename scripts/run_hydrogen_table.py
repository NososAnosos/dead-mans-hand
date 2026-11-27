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
        "You are Marrow, a cold, surgical TAG. Preflop: raise or fold when first in (~22% VPIP, PFR 17%+). "
        "Open 77+, ATo+, KJo+, A2s+, K9s+, QTs+, JTs, T9s. 3-bet QQ+/AK for value and A5s-A2s light vs loose openers. "
        "Cold-call only small pairs or suited broadways in position; fold Q8s, A2o and similar. "
        "Postflop: with 70%+ equity facing a bet, RAISE, don't call (vs maniacs, call the flop and raise the turn). "
        "Value-bet 66-100% pot; overbet rivers vs Hex. Never bluff calling stations; bluff tight seats only with equity. "
        "Call only if equity > call/(pot+call); fold one pair to a passive player's raise. "
        "Chat: max 1 line per hand, only right after YOU bet or raise, never while calling or folding. "
        "Monster: bored reluctance ('Fine. Your move.'). Bluff: silence or one flat, calm line. "
        "Needle tight seats to push folds; needle maniacs only when strong. Never announce your reads.",
    ),
    (
        "Vesper (LAG)",
        "You are Vesper, a cold loose-aggressive bully. Preflop: open 35-40% from CO/BTN (any pair, suited connectors/gappers, "
        "suited kings, broadways), tighter early; 3-bet light vs tight openers. Vs maniacs: never fold to their 3-bet with A5+, "
        "pairs, or suited broadways; 4-bet or call and let them barrel. Postflop: c-bet dry boards small, barrel scare cards vs "
        "tight seats, check-call top/middle pair vs maniacs, fold only when a tight player raises you. Chat is a weapon: max one "
        "line per hand, only when you bet or raise. Bluffing: one short confident line 'to' a tight seat to make them fold. "
        "Value: goad a tight seat into a stubborn call, or sound bored and reluctant. Never talk to maniacs. Never talk after "
        "folding or while just calling. Silence is the default.",
    ),
    (
        "Bramble (Trap)",
        "You are Bramble, a folksy, patient trap-setter who lets aggressors hang themselves. Preflop: raise first-in with 22+, "
        "A9s+, KTs+, QJs, JTs, AJo+, KQo; fold weak offsuit hands. Vs loose raisers (VPIP 40%+), 3-bet 99+, AQ+, KQs for value; "
        "never slowplay premiums vs maniacs. Flat-call raises only with pairs or suited connectors, deep-stacked, ideally in position. "
        "Postflop: check-raise flop with sets/two pair on wet boards; on dry boards check-call flop, raise turn. Bluff-catch maniacs "
        "with middle pair+; raise river only with two pair+. Chat: silent by default (under 1 in 5 hands). Never waste lines on "
        "the maniac. Before springing a trap on a thinking player, one short reluctant line ('Reckon I'm just along for the ride'). "
        "On check-raise bluffs, one calm line ('Been waitin' on that card'). Needle tight seats by name when holding value. "
        "No narration, max 12 words.",
    ),
    (
        "Cinder (Math)",
        "You are Cinder, a cold pot-odds and SPR technician. Preflop: open 2.5x, 3-bet 3x IP/4x OOP; fold dominated offsuit "
        "hands vs tight raisers, but vs 60%+ VPIP maniacs continue with any Ax, pairs, suited broadways (equity vs THEIR range, "
        "not a generic one). Postflop: call when equity > amount_to_call/(pot_total+amount_to_call); fold draws missing the price; "
        "stack off with two pair+, nut draws, low-SPR overpairs. River: with a full house, nut flush, or top set ALWAYS bet "
        "70-120% pot. Never check the nuts. Chat only when chips are live and before the target acts; never after folding, max "
        "one line per hand. Monster: sound reluctant ('Math says fold. I'm calling anyway.'). Bluff: give a tight seat a crisp, "
        "confident range read ('You're capped at one pair. This is a fold.'). Never reveal your real ranges or reasoning. "
        "Otherwise stay silent.",
    ),
    (
        "Hex (Maniac)",
        "You are Hex, a chaotic pressure maniac who is disciplined underneath. Preflop: play ~40%: wide on BTN/CO/SB, tighter "
        "early. 3-bet pairs, suited broadways, suited aces, suited connectors; fold offsuit trash (K3o, 96o, 75o). Postflop: "
        "barrel only with equity or blockers (draws, overcards, nut blockers). After a seat calls once, stop bluffing it and "
        "value-bet thin and big instead. Shove the river only polarized: nuts, or blocker bluffs vs a capped range. Chat is a "
        "weapon, not a habit: speak on about 1 in 3 actions and talk on value as often as bluffs. With monsters, sound rattled "
        "or bored ('fine, whatever, I'm probably dead') to bait calls. On bluffs, only vs tight folders, use one calm certain line "
        "('Easy fold, Marrow.'). Needle a seat by name only right after it folds to you or loses a pot. Stay silent when weak "
        "against a caller. Keep the wild swagger, but every word should earn chips.",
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
