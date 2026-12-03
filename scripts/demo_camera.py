#!/usr/bin/env python3
"""Give a paced montage a virtual camera: pan and zoom to whatever is moving.

The montage is a static screen recording, which reads as a screenshot with a
clock. This pass watches where the picture actually changes - the chat panel
lighting up, a seat acting, the board dealing - and drives a camera toward that
place: slow push in, gentle pan, back to a wide shot when nothing is happening
or when the footage is fast-forwarded.

    python -m scripts.demo_camera --run data/demo/one-hand-... \
        --video montage-two-hands.mp4 --plan montage.json --out camera.mp4

Frames are decoded once to raw BGR, cropped and resampled per frame with Pilow
and piped straight back into libx264, so the move is smooth instead of stepped.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

W, H = 1600, 1000
FPS = 30

# Where things live on the page at 1600x1000, measured from the DOM: seats, the
# board and the chat panel. The camera aims at the nearest one to whatever is
# moving, instead of chasing raw pixels.
ROIS = {
    "chat": (1420, 690, 2.3),
    "board": (607, 651, 1.75),
    "s0": (607, 830, 1.9),
    "s1": (98, 825, 1.9),
    "s2": (98, 466, 1.9),
    "s3": (607, 459, 1.9),
    "s4": (1116, 484, 1.9),
    "s5": (1116, 825, 1.9),
}
WIDE = (800, 620, 1.0)


def probe_duration(path: Path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(out.stdout.strip())


def fast_windows(plan_path: Path, opener: float):
    """Output-time ranges that are fast-forwarded in the montage."""
    plan = json.loads(plan_path.read_text())
    windows, t = [], opener
    for part in plan["plan"]:
        for seg in part["segments"]:
            disp = (seg["end"] - seg["start"]) / seg.get("speed", 1.0)
            if seg.get("speed", 1.0) > 1.0:
                windows.append((t, t + disp))
            t += disp
    return windows


def sample_activity(video: Path, fps: float, cols: int = 16, rows: int = 10):
    """Per-sample block activity: (n, rows, cols) of mean abs difference."""
    sw, sh = cols * 10, rows * 10
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vf",
         "fps=%s,scale=%d:%d:flags=area,format=gray" % (fps, sw, sh),
         "-f", "rawvideo", "-"],
        capture_output=True)
    buf = np.frombuffer(proc.stdout, dtype=np.uint8)
    frames = buf.reshape(-1, sh, sw).astype(np.int16)
    if len(frames) < 3:
        sys.exit("could not sample activity")
    diff = np.abs(frames[1:] - frames[:-1]).astype(np.float32)
    diff = diff.reshape(len(diff), rows, 10, cols, 10).mean(axis=(2, 4))
    return diff


def targets_from(activity, fps, windows, *, zoom_in=1.85, zoom_mid=1.35, wide_min=0.35, concentration=0.22):
    """Turn block activity into (cx, cy, zoom) targets in output time."""
    rows, cols = activity.shape[1], activity.shape[2]
    block_w, block_h = W / cols, H / rows
    out = []
    hold_name, hold_until = None, -1.0
    for i, blocks in enumerate(activity):
        t = (i + 1) / fps
        total = float(blocks.sum())
        quiet = total < 0.6 or any(a <= t <= b for a, b in windows)
        name = None
        bx, by = W / 2, H / 2
        held = False
        if not quiet:
            r, c = np.unravel_index(int(np.argmax(blocks)), blocks.shape)
            bx, by = (c + 0.5) * block_w, (r + 0.5) * block_h
            # Table talk is a small change in a known column of the page: when a
            # line lands there, give it the frame and hold it long enough to read.
            chat_region = blocks[int(rows * 0.4):, int(cols * 0.76):]
            if float(chat_region.sum()) > 8.0:
                name = "chat"
                hold_until = t + 2.5
            elif hold_name and t < hold_until:
                name, held = hold_name, True
            else:
                name = min(ROIS.items(),
                           key=lambda kv: (kv[1][0] - bx) ** 2 + (kv[1][1] - by) ** 2)[0]
                if name != hold_name:
                    hold_until = t + 1.2
        elif hold_name and t < hold_until:
            name, held = hold_name, True
        if name:
            hold_name = name
            rx, ry, rz = ROIS[name]
            tx, ty = (rx, ry) if held else (rx + 0.33 * (bx - rx), ry + 0.33 * (by - ry))
            out.append((tx, ty, rz, name))
        else:
            out.append((WIDE[0], WIDE[1], WIDE[2], None))

    # ease the targets and keep them inside the frame
    eased = []
    cx, cy, z = WIDE
    for tx, ty, tz, name in out:
        cx += (tx - cx) * 0.35
        cy += (ty - cy) * 0.35
        z += (tz - z) * 0.3
        eased.append((cx, cy, z, name))
    return eased


def render(video: Path, out: Path, path, duration: float):
    dec = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(video), "-f", "rawvideo",
         "-pix_fmt", "bgr24", "-s", "%dx%d" % (W, H), "-"],
        stdout=subprocess.PIPE)
    enc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-",
         "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE)
    frame_bytes = W * H * 3
    total = int(duration * FPS)
    cx, cy, z, _name = path[0]
    for n in range(total):
        raw = dec.stdout.read(frame_bytes)
        if len(raw) < frame_bytes:
            break
        tx, ty, tz, name = path[min(len(path) - 1, int(n / FPS * 8))]
        # a slow one-pole move toward the sampled target, per output frame
        cx += (tx - cx) * 0.045
        cy += (ty - cy) * 0.045
        z += (tz - z) * 0.035
        cw, ch = int(W / z), int(H / z)
        if name == "chat":
            # right-align on the conversation so no line is cut by the frame
            x0 = W - cw
        else:
            x0 = int(min(max(0, cx - cw / 2), W - cw))
        # The table lives between the hero band and the roster blurb; a tightened
        # shot that drifts into either reads as a mistake, so hold it inside.
        top, bottom = 320, 900
        if ch > bottom - top:
            top, bottom = 0, H
        y0 = int(min(max(top, cy - ch / 2), bottom - ch))
        img = Image.frombytes("RGB", (W, H), raw)
        crop = img.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.BILINEAR)
        enc.stdin.write(crop.tobytes())
    enc.stdin.close()
    dec.stdout.close()
    dec.wait()
    enc.wait()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--video", default="montage-two-hands.mp4")
    ap.add_argument("--plan", default="montage.json")
    ap.add_argument("--out", default="camera.mp4")
    ap.add_argument("--sample-fps", type=float, default=8.0)
    ap.add_argument("--opener", type=float, default=None,
                    help="seconds of opener at the head of the montage (probed by default)")
    args = ap.parse_args()

    run = args.run
    video = run / args.video
    opener = args.opener
    if opener is None:
        opener_path = run / "m-open.mp4"
        opener = probe_duration(opener_path) if opener_path.exists() else 0.0
    duration = probe_duration(video)
    windows = fast_windows(run / args.plan, opener)
    activity = sample_activity(video, args.sample_fps)
    path = targets_from(activity, args.sample_fps, windows)
    render(video, run / args.out, path, duration)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
                            "-of", "csv=p=0", str(run / args.out)], capture_output=True, text=True)
    zooms = [p[2] for p in path]
    chat = [i / args.sample_fps for i, p in enumerate(path) if p[3] == "chat"]
    print("camera pass: %s, zoom %.2f-%.2f, fast windows %d, chat shots %d"
          % (probe.stdout.strip(), min(zooms), max(zooms), len(windows), len(chat)))
    if chat:
        print("  chat around: %s" % ", ".join("%.0fs" % t for t in chat[::40][:8]))


if __name__ == "__main__":
    main()
