#!/usr/bin/env python3
"""Float cards over the demo: screenshots and terminal clips that genie in.

The base video is the table. This pass drops evidence on top of it: a contract
page or a transaction grows out of a point in the frame, holds long enough to
read, and then either shrinks away or flies into the seat it belongs to.

    python -m scripts.demo_overlay --run data/demo/one-hand-... \
        --video camera-two-hands.mp4 --manifest data/demo/.../overlay.json \
        --out overlay.mp4

Each event in the manifest is {"kind": "image"|"terminal", "src": ..., "start":
seconds, "dur": seconds, "box": [x,y,w,h], "enter": "genie", "exit": "genie"|
"seat", "seat": [x,y,w,h], "label": "..."}.
"""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1600, 1000, 30
TEAL = (20, 184, 166)
CREAM = (232, 226, 212)
INK = (12, 13, 11)
MONO = "/usr/share/fonts/TTF/DejaVuSansMono.ttf"
SANS = "/usr/share/fonts/TTF/DejaVuSans.ttf"


def font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def ease_out_back(p, s=1.70158):
    p = min(max(p, 0.0), 1.0)
    return 1 + (s + 1) * (p - 1) ** 3 + s * (p - 1) ** 2


def ease_in_out(p):
    p = min(max(p, 0.0), 1.0)
    return 3 * p * p - 2 * p * p * p


def rounded(im, radius=16):
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.size[0] - 1, im.size[1] - 1],
                                           radius=radius, fill=255)
    out = im.convert("RGBA")
    out.putalpha(mask)
    return out


def card_from_image(path, box, label, scale=1.15):
    im = Image.open(path).convert("RGB")
    max_w, max_h = int(box[2] * scale), int(box[3] * scale)
    ratio = min(max_w / im.width, max_h / im.height)
    im = im.resize((int(im.width * ratio), int(im.height * ratio)), Image.LANCZOS)
    im = rounded(im, 18)
    return frame(im, label)


def frame(inner, label, pad=10):
    """Wrap a picture or terminal in a thin cream border with a caption bar."""
    cap_h = 46 if label else 0
    w = inner.width + pad * 2
    h = inner.height + pad * 2 + cap_h
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=20, fill=(16, 20, 19, 246),
                        outline=(70, 78, 74, 255), width=2)
    card.paste(inner, (pad, pad), inner)
    if label:
        d.text((pad + 4, h - cap_h + 10), label, font=font(SANS, 24), fill=CREAM)
    return rounded(card, 20)


def terminal_frames(spec, size):
    """Render a recorded pty session into frames, one line at a time."""
    lines = [{"t": l["t"], "text": l["text"].replace("https://sepolia.basescan.org/tx/", "tx ")}
             for l in spec["lines"]]
    total = spec.get("frames", 1)
    max_visible = int(spec.get("max_lines", 9))
    w = size[0]
    h = 46 + max_visible * 28 + 22
    bg = (10, 14, 13, 250)
    frames = []
    for i in range(total):
        t = i / max(total - 1, 1)
        im = Image.new("RGBA", (w, h), bg)
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, w, 30], fill=(24, 30, 28, 255))
        for k, c in enumerate(((200, 80, 70), (200, 170, 70), (90, 170, 110))):
            d.ellipse([12 + k * 18, 10, 24 + k * 18, 22], fill=c)
        d.text((w - 240, 6), "live session · Base Sepolia", font=font(MONO, 16), fill=(150, 158, 152))
        f = font(MONO, 22)
        y = 46
        shown = 0
        # a real terminal scrolls: keep the tail of the session in view
        revealed = [l for i, l in enumerate(lines) if t * (len(lines) + 2) >= i + 1]
        for line in revealed[-max_visible:]:
                text = line["text"]
                limit = max(24, (w - 40) // 13)
                if len(text) > limit:
                    text = text[:limit - 1] + "…"
                colour = TEAL if text.startswith(("seat", "hand", "spectator")) else (214, 226, 219)
                d.text((18, y), text, font=f, fill=colour)
                y += 24
                shown += 1
        if int(t * 12) % 2 == 0 and y <= h - 34:
            d.rectangle([18, y + 2, 30, y + 22], fill=TEAL)
        frames.append(rounded(im, 12))
        if shown == 0:
            frames[-1] = frames[-1]
    return frames


def load_events(manifest, base_size):
    events = []
    for ev in manifest["events"]:
        kind = ev.get("kind", "image")
        box = ev["box"]
        if kind == "image":
            card = card_from_image(ev["src"], box, ev.get("label", ""))
        elif kind == "terminal":
            spec = json.loads(Path(ev["src"]).read_text())
            spec["frames"] = max(2, int(ev["dur"] * FPS))
            spec["span"] = ev.get("span", 5.0)
            inner = terminal_frames(spec, (int(box[2] * 1.15), 0))
            card = frame(inner[0], ev.get("label", ""))
            events.append({**ev, "kind": kind, "frames": inner,
                           "card": card, "size": None})
            continue
        events.append({**ev, "kind": kind, "card": card})
    return events


def state(ev, t):
    """Position, scale and opacity for one event at time t."""
    p = (t - ev["start"]) / max(ev["dur"], 1e-3)
    p = min(max(p, 0.0), 1.0)
    bx, by, bw, bh = ev["box"]
    cx, cy = bx + bw / 2, by + bh / 2
    scale, alpha, cx, cy = 1.0, 1.0, cx, cy
    if ev.get("enter", "genie") == "genie":
        grow = min(p / 0.18, 1.0)
        scale = 0.08 + 0.92 * ease_out_back(grow) if grow < 1 else 1.0
        alpha = min(p / 0.10, 1.0)
    out_from = 0.80 if ev.get("exit") == "seat" else 0.88
    if p > out_from:
        q = (p - out_from) / (1 - out_from)
        if ev.get("exit") == "seat":
            sx, sy, sw, sh = ev.get("seat", ev["box"])
            tx, ty = sx + sw / 2, sy + sh / 2
            e = ease_in_out(q)
            cx = cx + (tx - cx) * e
            cy = cy + (ty - cy) * e
            scale = 1.0 - 0.78 * e
            alpha = 1.0 - max(0.0, (q - 0.55)) / 0.45
        else:
            scale = 1.0 - 0.9 * ease_in_out(q)
            alpha = 1.0 - q
    return cx, cy, max(scale, 0.02), max(alpha, 0.0)


def shadow_for(card):
    sh = Image.new("RGBA", (card.width + 60, card.height + 60), (0, 0, 0, 0))
    plate = Image.new("RGBA", card.size, (0, 0, 0, 150))
    plate.putalpha(card.getchannel("A").point(lambda v: int(v * 0.55)))
    sh.paste(plate, (30, 34), plate)
    return sh.filter(ImageFilter.GaussianBlur(18))


def render(video, out, events, duration):
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(video), "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-"],
                           stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS),
                            "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium",
                            "-crf", "20", "-pix_fmt", "yuv420p", "-movflags",
                            "+faststart", str(out)], stdin=subprocess.PIPE)
    shadows = {id(ev["card"]): shadow_for(ev["card"]) for ev in events}
    frame_bytes = W * H * 3
    total = int(duration * FPS)
    for n in range(total):
        raw = dec.stdout.read(frame_bytes)
        if len(raw) < frame_bytes:
            break
        t = n / FPS
        base = Image.frombytes("RGB", (W, H), raw).convert("RGBA")
        active = [ev for ev in events if ev["start"] <= t <= ev["start"] + ev["dur"]]
        if active:
            base = Image.alpha_composite(base, Image.new("RGBA", (W, H), (6, 8, 7, 120)))
        for ev in active:
            cx, cy, scale, alpha = state(ev, t)
            card = ev["card"]
            if ev["kind"] == "terminal":
                idx = min(len(ev["frames"]) - 1,
                          int((t - ev["start"]) / ev["dur"] * len(ev["frames"])))
                card = frame(ev["frames"][idx], ev.get("label", ""))
            w, h = max(8, int(card.width * scale)), max(8, int(card.height * scale))
            c = card.resize((w, h), Image.LANCZOS)
            if alpha < 1:
                a = c.getchannel("A").point(lambda v: int(v * alpha))
                c.putalpha(a)
            sh = shadows[id(ev["card"])].resize((int(w * 1.0) + 60, int(h * 1.0) + 60),
                                                Image.LANCZOS)
            px, py = int(cx - w / 2), int(cy - h / 2)
            base.alpha_composite(sh, (max(0, px - 30), max(0, py - 34)))
            base.alpha_composite(c, (max(0, px), max(0, py)))
        enc.stdin.write(base.convert("RGB").tobytes())
    enc.stdin.close()
    dec.stdout.close()
    dec.wait()
    enc.wait()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--video", default="camera-two-hands.mp4")
    ap.add_argument("--manifest", default="overlay.json")
    ap.add_argument("--out", default="overlay.mp4")
    args = ap.parse_args()

    video = args.run / args.video
    manifest = json.loads((args.run / args.manifest).read_text())
    duration = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
         str(video)], capture_output=True, text=True).stdout.strip())
    events = load_events(manifest, (W, H))
    render(video, args.run / args.out, events, duration)
    out = args.run / args.out
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
                            "-of", "csv=p=0", str(out)], capture_output=True, text=True)
    print("overlay pass: %s, %d cards" % (probe.stdout.strip(), len(events)))


if __name__ == "__main__":
    main()
