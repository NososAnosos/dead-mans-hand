"""Map a recorded demo video's timeline to hand numbers, so it can be cut.

Samples the page's header strip ("LIVE | Hand N | STREET") every --every seconds,
OCRs the hand number, and writes edl.json with each hand's start/end offset in
the video plus its stats from the run record (pot, actions, chat, busts).

    python -m scripts.demo_timeline --run data/demo/spectrum-... --every 2
"""

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

CROP = "crop=400:56:1220:308"          # the header bar: LIVE | Hand N | STREET | Live
HAND = re.compile(r"Hand\W{0,3}(\d{1,3})", re.I)


def ocr_hand_number(pngs, tmp: Path):
    """[(seconds, hand_no or None)] for each sampled frame."""
    out = []
    for png in pngs:
        text = subprocess.run(
            ["tesseract", str(png), "-", "--psm", "6"],
            capture_output=True, text=True, check=False).stdout
        m = HAND.search(text.replace("\n", " "))
        out.append(m.group(1) if m else None)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--every", type=float, default=2.0)
    parser.add_argument("--video", default="page.mp4")
    args = parser.parse_args()

    run = args.run.resolve()
    video = run / args.video
    if not video.exists():
        raise SystemExit(f"no video at {video}")

    with tempfile.TemporaryDirectory() as tmp_name:
        cache = run / "ocr.json"
        if cache.exists() and json.loads(cache.read_text()).get("every") == args.every:
            readings = json.loads(cache.read_text())["readings"]
        else:
            tmp = Path(tmp_name)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video),
                            "-vf", f"fps=1/{args.every},{CROP},scale=1200:-1:flags=lanczos,format=gray",
                            str(tmp / "f%05d.png")], check=True)
            frames = sorted(tmp.glob("f*.png"))
            readings = ocr_hand_number(frames, tmp)
            cache.write_text(json.dumps({"every": args.every, "readings": readings}))

    samples = [{"t": round(i * args.every, 1), "hand": (int(h) if h else None)}
               for i, h in enumerate(readings)]
    record = json.loads((run / "record.json").read_text())
    max_hand = max((h["hand_id"] for h in record.get("hands", [])), default=0)

    # Hands are dealt in order, so walk the hands and take the first sample after
    # the previous hand's start that reads this number. That drops OCR noise (a
    # stray "15" mid-hand) instead of letting it move a boundary backwards.
    starts, prev, last_t = {}, -1.0, samples[-1]["t"] if samples else 0.0
    for hand_no in range(1, max_hand + 1):
        hit = next((s for s in samples if s["t"] > prev and s["hand"] == hand_no), None)
        if hit is None:
            continue
        starts[hand_no] = hit["t"]
        prev = hit["t"]

    hands = []
    ordered = sorted(starts)
    for i, hand_no in enumerate(ordered):
        start = starts[hand_no]
        end = starts[ordered[i + 1]] if i + 1 < len(ordered) else last_t
        rec = next((h for h in record.get("hands", []) if h["hand_id"] == hand_no), None)
        stats = {"hand": hand_no, "start": start, "end": end,
                 "seconds": round(end - start, 1)}
        if rec:
            settled = next((e for e in rec["history"] if e["type"] == "settled"), None)
            stats.update({
                "pot": sum(p.get("amount", 0) for p in (settled or {}).get("pots", [])),
                "actions": len(rec["history"]),
                "chat": len(rec.get("chat") or []),
                "busts": sum(1 for s in (settled or {}).get("stacks", []) if s == 0),
                "awards": (settled or {}).get("awards", {}),
                "board": (settled or {}).get("board", []),
            })
        hands.append(stats)

    payload = {"video": str(video), "sampled_every": args.every, "hands": hands}
    (run / "edl.json").write_text(json.dumps(payload, indent=2))
    for h in hands:
        print(f"hand {h['hand']:>2}  {h['start']:>6.0f}-{h['end']:>6.0f}s "
              f"({h['seconds']:>5.1f}s)  pot {h.get('pot')}  chat {h.get('chat')}  "
              f"actions {h.get('actions')}")
    print(f"wrote {run / 'edl.json'}")


if __name__ == "__main__":
    main()
