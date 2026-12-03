#!/usr/bin/env python3
"""Voice the demo: character lines for the cold open, then narration.

Beats live in a JSON file, each with its own voice, pace and place on the
timeline, so the three table voices land under the title and the narration
follows the edit. Synthesis is local edge-tts; the mix is ffmpeg.

    python -m scripts.demo_voice --run data/demo/one-hand-... --beats vo.json
"""

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import edge_tts


async def say(text, voice, out, rate="+0%", pitch="+0Hz", tries=4):
    """edge-tts drops connections under load; retry with a little backoff."""
    for attempt in range(tries):
        try:
            await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(str(out))
            if out.exists() and out.stat().st_size > 2000:
                probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                        "format=duration", "-of", "csv=p=0", str(out)],
                                       capture_output=True, text=True)
                if probe.stdout.strip() and float(probe.stdout.strip()) > 0.5:
                    return
        except Exception as err:
            if attempt == tries - 1:
                raise
            await asyncio.sleep(1.5 * (attempt + 1))


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--beats", default="vo.json")
    ap.add_argument("--out", default="voice.m4a")
    args = ap.parse_args()

    doc = json.loads((args.run / args.beats).read_text())
    beats = doc["beats"]
    music = doc.get("music")
    vo = args.run / "vo"
    vo.mkdir(parents=True, exist_ok=True)

    for b in beats:
        path = vo / f"{b['id']}.mp3"
        if not path.exists() or b.get("force"):
            asyncio.run(say(b["text"], b["voice"], path, b.get("rate", "+0%"), b.get("pitch", "+0Hz")))
        b["path"] = path
        b["seconds"] = duration(path)
        print("%-10s %-26s %5.1fs  start %5.1fs  %s" % (b["id"], b["voice"].split("-")[-1],
                                                        b["seconds"], b.get("start", 0), b["text"][:60]))

    # nothing may talk over anything else
    spans = sorted(((b.get("start", 0), b.get("start", 0) + b["seconds"], b["id"]) for b in beats))
    for (a0, a1, aid), (b0, b1, bid) in zip(spans, spans[1:]):
        if b0 < a1 - 0.02:
            print("  ! overlap: %s ends %.2f, %s starts %.2f" % (aid, a1, bid, b0))

    # lay the beats on one timeline
    inputs, filters, mixes = [], [], []
    for i, b in enumerate(beats):
        inputs += ["-i", str(b["path"])]
        delay = int(b.get("start", 0) * 1000)
        gain = b.get("gain", 1.0)
        filters.append("[%d:a]adelay=%d|%d,volume=%.2f[a%d]" % (i, delay, delay, gain, i))
        mixes.append("[a%d]" % i)
    if music:
        m_i = len(beats)
        inputs += ["-i", str(args.run / music["src"])]
        dur = float(music.get("dur", 0) or 0) or 1e6
        fi, fo = float(music.get("fade_in", 2.0)), float(music.get("fade_out", 4.0))
        gain = 10 ** (float(music.get("gain_db", -26)) / 20.0)
        filters.append("[%d:a]atrim=0:%.3f,afade=t=in:st=0:d=%.2f,afade=t=out:st=%.2f:d=%.2f,volume=%.3f[m]"
                       % (m_i, dur, fi, max(0.0, dur - fo), fo, gain))
        mixes.append("[m]")

    graph = ";".join(filters) + ";" + "".join(mixes) + \
        "amix=inputs=%d:normalize=0:dropout_transition=0,loudnorm=I=-16:TP=-1.5:LRA=11[out]" % len(mixes)

    out = args.run / args.out
    subprocess.run(["ffmpeg", "-y", "-v", "error"] + inputs +
                   ["-filter_complex", graph, "-map", "[out]", "-c:a", "aac", "-b:a", "192k",
                    str(out)], check=True)
    print("mix: %s  %.1fs  (%d beats)" % (out, duration(out), len(beats)))


if __name__ == "__main__":
    sys.exit(main())
