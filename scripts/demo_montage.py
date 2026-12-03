#!/usr/bin/env python3
"""Paced montage of a recorded demo table.

The recording is mostly waiting: on a 10 minute table only ~6% of frames show
anything moving (cards dealt, chips pushed, chat typed). This script finds the
quiet stretches and fast-forwards them, so a hand plays in ~60-90s instead of
three and a half minutes, and can stitch pieces of several hands together.

    python -m scripts.demo_montage --run data/demo/one-hand-... --hand 1 \
        --kicker 2:8 --opener opener-trim.webm --out montage.mp4

Activity is measured per frame with ffmpeg's tblend difference (cached in
activity-<fps>.json next to the video), the plan is written to montage.json and
the segments are rendered at their own speed, then concatenated.
"""

import argparse
import json
import subprocess
from pathlib import Path

FONT = "/usr/share/fonts/TTF/DejaVuSansMono.ttf"
FONT_BOLD = "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"
W, H = 1600, 1000
FPS = 30


def sh(cmd):
    subprocess.run(cmd, check=True)


def activity(video: Path, fps: float, cache: Path):
    if cache.exists():
        data = json.loads(cache.read_text())
        if data.get("fps") == fps and data.get("video") == video.name:
            return data["values"]
    raw = cache.with_suffix(".txt")
    sh(["ffmpeg", "-v", "error", "-i", str(video), "-vf",
        "fps=%s,tblend=all_mode=difference,signalstats,"
        "metadata=print:key=lavfi.signalstats.YAVG:file=%s" % (fps, raw), "-f", "null", "-"])
    vals = []
    for line in raw.read_text().splitlines():
        if "YAVG=" in line:
            try:
                vals.append(float(line.split("YAVG=")[1]))
            except ValueError:
                pass
    cache.write_text(json.dumps({"video": video.name, "fps": fps, "values": vals}))
    return vals


def spans_from_activity(vals, fps, start, end, active_thr, pad, merge_gap):
    """Return [(start, end)] spans of the hand where something is happening."""
    lo = max(0, int(start * fps))
    hi = min(len(vals), int(end * fps))
    marks = [i for i in range(lo, hi) if vals[i] > active_thr]
    spans = []
    for i in marks:
        a, b = i / fps - pad, (i + 1) / fps + pad
        if spans and a <= spans[-1][1] + merge_gap:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    spans = [[max(start, a), min(end, b)] for a, b in spans]
    # the showdown always lands in the last seconds of the hand
    tail = [end - 6.0, end]
    if spans and tail[0] <= spans[-1][1] + 0.5:
        spans[-1][1] = end
    else:
        spans.append([max(start, tail[0]), end])
    return [(a, b) for a, b in spans if b - a > 0.35]


def plan_hand(spans, start, end, *, idle_speed=8.0, long_gap=12.0, long_keep=2.4,
              jump_speed=16.0, min_gap=2.5):
    """Fill the quiet time between spans with fast-forward, or cut it away.

    A pause shorter than min_gap is dead air with nothing to watch: cut it. A
    pause up to long_gap is fast-forwarded whole, so the table keeps moving. A
    longer pause loses its middle and keeps a short high-speed flash, which is
    the difference between a time-lapse and a stall.
    """
    segs = []
    cursor = start
    for a, b in spans:
        if a - cursor >= min_gap:
            gap = a - cursor
            if gap <= long_gap:
                segs.append({"start": cursor, "end": a, "speed": idle_speed})
            else:
                mid = (cursor + a) / 2.0
                half = long_keep / 2.0
                segs.append({"start": mid - half, "end": mid + half, "speed": jump_speed})
        segs.append({"start": a, "end": b, "speed": 1.0})
        cursor = b
    if end - cursor > 0.4:
        segs.append({"start": cursor, "end": end, "speed": idle_speed})
    return segs


def render_segment(video: Path, seg, out: Path):
    dur = seg["end"] - seg["start"]
    speed = seg.get("speed", 1.0)
    vf = []
    if speed != 1.0:
        vf.append("setpts=PTS/%s" % speed)
    vf.append("fps=%d" % FPS)
    vf.append("scale=%d:%d:force_original_aspect_ratio=decrease" % (W, H))
    vf.append("pad=%d:%d:(ow-iw)/2:(oh-ih)/2" % (W, H))
    if speed >= 6:
        label = out.parent / ("speed-%s.txt" % ("%g" % speed).replace(".", "_"))
        label.write_text("%sx" % ("%g" % speed))
        vf.append("drawtext=fontfile=%s:textfile=%s:fontcolor=0xffffff@0.75:"
                  "fontsize=26:x=w-text_w-28:y=20" % (FONT, label))
    sh(["ffmpeg", "-y", "-v", "error", "-ss", "%.2f" % seg["start"], "-t", "%.2f" % dur,
        "-i", str(video), "-an", "-vf", ",".join(vf),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
        str(out)])


def freeze(video: Path, at: float, seconds: float, out: Path):
    sh(["ffmpeg", "-y", "-v", "error", "-ss", "%.2f" % at, "-i", str(video),
        "-frames:v", "1", "-vf", "scale=%d:%d" % (W, H), str(out.parent / "still.png")])
    sh(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", "%.2f" % seconds,
        "-i", str(out.parent / "still.png"), "-vf", "fps=%d" % FPS,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
        str(out)])


def normalize(path: Path, out: Path):
    sh(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-an", "-vf",
        "fps=%d,scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2"
        % (FPS, W, H, W, H),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", str(out)])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--hand", type=int, action="append", default=[],
                    help="hand number to include, in order (repeatable)")
    ap.add_argument("--kicker", default="", help="HAND:SECONDS - the closing seconds of another hand")
    ap.add_argument("--opener", type=Path, default=None)
    ap.add_argument("--out", default="montage.mp4")
    ap.add_argument("--fps", type=float, default=4.0)
    ap.add_argument("--active", type=float, default=0.12, help="YAVG above this counts as action")
    ap.add_argument("--pad", type=float, default=1.5, help="seconds kept either side of an action")
    ap.add_argument("--idle-speed", type=float, default=8.0)
    ap.add_argument("--long-gap", type=float, default=9.0)
    args = ap.parse_args()

    run = args.run
    video = run / "page.mp4"
    edl = json.loads((run / "edl.json").read_text())
    hands = {h["hand"]: h for h in edl["hands"]}
    vals = activity(video, args.fps, run / ("activity-%g.json" % args.fps))

    plan = []
    for number in args.hand:
        hand = hands.get(number) or hands.get(str(number))
        if hand is None:
            raise SystemExit("hand %s missing from edl.json" % number)
        spans = spans_from_activity(vals, args.fps, hand["start"], hand["end"],
                                    args.active, args.pad, 1.2)
        segs = plan_hand(spans, hand["start"], hand["end"], idle_speed=args.idle_speed,
                         long_gap=args.long_gap)
        plan.append({"hand": number, "kind": "hand", "segments": segs})
    if args.kicker:
        number, seconds = args.kicker.split(":")
        hand = hands.get(int(number)) or hands.get(str(number))
        if hand is None:
            raise SystemExit("kicker hand %s missing" % number)
        start = max(hand["start"], hand["end"] - float(seconds))
        plan.append({"hand": int(number), "kind": "kicker",
                     "segments": [{"start": start, "end": hand["end"], "speed": 1.0}]})

    total = sum((s["end"] - s["start"]) / s.get("speed", 1.0)
                for part in plan for s in part["segments"])
    (run / "montage.json").write_text(json.dumps({"plan": plan, "seconds": total}, indent=2))

    parts = []
    if args.opener:
        out = run / "m-open.mp4"
        normalize(args.opener, out)
        parts.append(out)
    index = 0
    for part in plan:
        for seg in part["segments"]:
            index += 1
            out = run / ("m-%03d.mp4" % index)
            render_segment(video, seg, out)
            parts.append(out)

    listing = run / "m-concat.txt"
    listing.write_text("".join("file '%s'\n" % p.name for p in parts))
    sh(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
        "-c", "copy", "-movflags", "+faststart", str(run / args.out)])
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
                            "-of", "csv=p=0", str(run / args.out)],
                           capture_output=True, text=True)
    print("segments %d, planned %.1fs, rendered %s" % (index, total, probe.stdout.strip()))


if __name__ == "__main__":
    main()
