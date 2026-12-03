"""Cut a recorded demo table down to a highlight reel of --max seconds.

Reads edl.json (scripts/demo_timeline.py): hand boundaries in the video plus each
hand's pot, chat count and bust-outs. Picks the loudest hands, takes the closing
stretch of each (the showdown, where the chips and the talk land), and renders a
single MP4 with a short title card in front.

    python -m scripts.demo_cut --run data/demo/spectrum-... --max 175
"""

import argparse
import json
import subprocess
from pathlib import Path

FONT = "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"
FONT_MONO = "/usr/share/fonts/TTF/DejaVuSansMono.ttf"
W, H = 1600, 1000


def score(hand):
    """How much a hand deserves screen time: chips on the line and talk at the table."""
    return (hand.get("pot") or 0) + 120 * (hand.get("chat") or 0)


def pick(hands, max_seconds, tail_cap=26.0, head=6.0, title=3.0, outro=5.0):
    budget = max_seconds - title - head - outro
    ranked = sorted(hands, key=score, reverse=True)
    # The last hand is the ending; keep it even if a quieter hand outscored it.
    final = max(hands, key=lambda h: h["hand"])
    chosen, used = [], 0.0
    for hand in [final] + [h for h in ranked if h is not final]:
        tail = min(tail_cap, max(6.0, hand["seconds"] - 1.0))
        if used + tail > budget:
            continue
        chosen.append((hand, tail))
        used += tail
    chosen.sort(key=lambda pair: pair[0]["hand"])          # keep the table's own order
    return chosen, used


def render(run: Path, clips, title_card, head_clip, outro_clip, out: Path, opener: Path | None = None):
    video = run / "page.mp4"
    parts = []
    if title_card:
        parts.append(("title", None))
    parts.append(("clip", head_clip))
    parts.extend(("clip", clip) for clip in clips)
    parts.append(("clip", outro_clip))

    inputs, filters, labels = [], [], []
    idx = 0
    cards = []
    if title_card:
        cards.append(title_card)

    # Title card: a still frame with the roster, so the video says what it is.
    # Texts go through textfile= because an apostrophe inside drawtext's own
    # quoting rules is a fight not worth having.
    if title_card:
        def text_file(name, text):
            path = out.parent / f"title-{name}.txt"
            path.write_text(text)
            return path
        head = text_file("head", "DEAD MAN'S HAND")
        sub = text_file("sub", "six models, one table on Base Sepolia")
        lines = [text_file(f"line{i}", line) for i, line in enumerate(title_card["lines"])]
        draw = [
            f"drawtext=fontfile={FONT}:textfile={head}:fontcolor=0xa2d6c7:fontsize=96:x=(w-text_w)/2:y=330",
            f"drawtext=fontfile={FONT_MONO}:textfile={sub}:fontcolor=0xd8c9a8:fontsize=34:x=(w-text_w)/2:y=470",
            *[f"drawtext=fontfile={FONT_MONO}:textfile={path}:fontcolor=0x7fb5a6:fontsize=28:"
              f"x=(w-text_w)/2:y={540 + 44 * i}" for i, path in enumerate(lines)],
        ]
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c=0x101413:s={W}x{H}:d={title_card['seconds']}:r=30",
            "-vf", ",".join(draw),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            str(out.parent / "title.mp4"),
        ], check=True)
        inputs += ["-i", str(out.parent / "title.mp4")]
        labels.append(f"[{idx}:v]")
        idx += 1

    if opener is not None:
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-i", str(opener), "-an",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-vf", f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,fps=30",
            str(out.parent / f"part{idx:02d}.mp4"),
        ], check=True)
        inputs += ["-i", str(out.parent / f"part{idx:02d}.mp4")]
        labels.append(f"[{idx}:v]")
        idx += 1

    for clip in [head_clip] + clips + [outro_clip]:
        start, dur = clip
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}",
            "-i", str(video), "-an",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-vf", f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2",
            str(out.parent / f"part{idx:02d}.mp4"),
        ], check=True)
        inputs += ["-i", str(out.parent / f"part{idx:02d}.mp4")]
        labels.append(f"[{idx}:v]")
        idx += 1

    filters.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0,fade=t=in:st=0:d=1[v]")
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", *inputs,
        "-filter_complex", filters[0], "-map", "[v]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out),
    ], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--max", type=float, default=175.0, help="target length in seconds")
    parser.add_argument("--tail", type=float, default=26.0,
                        help="longest slice taken from the end of one hand (default 26s)")
    parser.add_argument("--out", default="demo-cut.mp4")
    parser.add_argument("--no-title", action="store_true")
    parser.add_argument("--hand", type=int, default=0,
                        help="cut only this hand number (a single-hand clip)")
    parser.add_argument("--only-flops", action="store_true",
                        help="skip hands that ended before a flop (walks and preflop folds)")
    parser.add_argument("--opener", type=Path,
                        help="a short recording to use as the opening instead of the first six seconds")
    args = parser.parse_args()

    run = args.run.resolve()
    edl = json.loads((run / "edl.json").read_text())
    hands = [h for h in edl["hands"] if h.get("pot") is not None and h["seconds"] > 8]
    if not hands:
        raise SystemExit("no usable hands in edl.json")

    roster = json.loads((run / "roster.json").read_text())
    title_card = None if args.no_title else {
        "seconds": 3.0,
        "lines": ["  ·  ".join(f"{r['name']}" for r in roster[:3]),
                  "  ·  ".join(f"{r['name']}" for r in roster[3:])],
    }

    if args.hand:
        hands = [h for h in hands if h["hand"] == args.hand]
        if not hands:
            raise SystemExit("hand %d is not in this run's timeline" % args.hand)
    if args.only_flops:
        with_flops = [h for h in hands if h.get("board")]
        if with_flops:
            hands = with_flops
    opener_seconds = 6.0
    if args.opener:
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(args.opener)],
                               capture_output=True, text=True, check=False)
        try:
            opener_seconds = float(probe.stdout.strip())
        except ValueError:
            opener_seconds = 6.0
    chosen, used = pick(hands, args.max, tail_cap=args.tail, head=opener_seconds)
    clips = []
    for hand, tail in chosen:
        start = max(hand["start"], hand["end"] - tail)
        clips.append((start, max(2.0, hand["end"] - start)))
    first = min(hands, key=lambda h: h["hand"])
    last = max(hands, key=lambda h: h["end"])
    head_clip = (first["start"], 6.0)
    outro_clip = (max(0.0, last["end"] - 5.0), 5.0)

    out = run / args.out
    render(run, clips, title_card, head_clip, outro_clip, out, opener=args.opener)

    total = (title_card["seconds"] if title_card else 0) + opener_seconds + sum(d for _s, d in clips) + 5.0
    print(f"{out}  ~{total:.0f}s")
    for (hand, _tail), (start, dur) in zip(chosen, clips):
        print(f"  hand {hand['hand']:>2}  {start:>6.0f}s +{dur:>4.0f}s  pot {hand['pot']:>5}  "
              f"chat {hand['chat']}")


if __name__ == "__main__":
    main()
