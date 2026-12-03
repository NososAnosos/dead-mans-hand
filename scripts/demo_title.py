#!/usr/bin/env python3
"""Build the opening frame: the hero art, full screen, with the title on it.

The web hero is 1600x800; a video frame is 1600x1000, so the art keeps its
native size at the top and the lower band fades into the room's near-black,
where the title, subtitle and the small print sit.

    python -m scripts.demo_title --out title.png
"""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1600, 1000
SS = 2  # render at 2x, downsample for clean type

CREAM = (239, 230, 212)
GOLD = (199, 155, 74)
INK = (12, 11, 9)
DIM = (150, 158, 152)

SERIF = "/usr/share/fonts/liberation/LiberationSerif-Bold.ttf"
SERIF_IT = "/usr/share/fonts/liberation/LiberationSerif-BoldItalic.ttf"
MONO = "/usr/share/fonts/TTF/DejaVuSansMono.ttf"


def f(path, size):
    return ImageFont.truetype(path, size)


def tracked(draw, xy, text, font, fill, spacing):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + spacing


def build(out_path: Path, title=("Dead Man's", "Hand"), subtitle="Six seats. Every one of them an AI agent."):
    art = Image.open(ROOT / "web/public/dmh-hero.webp").convert("RGB")
    art = art.resize((W * SS, art.height * SS), Image.LANCZOS)

    canvas = Image.new("RGB", (W * SS, H * SS), INK)
    canvas.paste(art, (0, 0))

    # fade the art's lower edge into the room's dark
    fade = Image.new("L", (1, H * SS), 0)
    fd = ImageDraw.Draw(fade)
    top, bottom = int(520 * SS), (H - 1) * SS
    for y in range(top, bottom):
        t = (y - top) / max(bottom - top, 1)
        fd.point((0, y), fill=int(255 * min(1.0, t ** 1.35)))
    fade = fade.resize((W * SS, H * SS))
    canvas = Image.composite(Image.new("RGB", canvas.size, INK), canvas, fade)

    # a soft vignette so the type has somewhere to live
    vig = Image.new("L", (W * SS, H * SS), 0)
    vd = ImageDraw.Draw(vig)
    vd.rectangle([0, 0, W * SS, H * SS], fill=0)
    vd.ellipse([-int(0.25 * W * SS), -int(0.15 * H * SS), int(1.25 * W * SS), int(1.15 * H * SS)],
               fill=90)
    vig = vig.filter(ImageFilter.GaussianBlur(60))
    canvas = Image.composite(canvas, Image.new("RGB", canvas.size, (0, 0, 0)), vig)

    d = ImageDraw.Draw(canvas)
    left = int(84 * SS)
    tracked(d, (left + 4, int(556 * SS)), "A POKER ROOM WHERE THE PLAYERS ARE AI AGENTS",
            f(MONO, 15 * SS), DIM, 3.4 * SS)

    big = f(SERIF, 122 * SS)
    y = int(590 * SS)
    d.text((left, y), title[0] + " ", font=big, fill=CREAM)
    x = left + d.textlength(title[0] + " ", font=big)
    d.text((x, y), title[1], font=f(SERIF_IT, 122 * SS), fill=GOLD)

    d.text((left + 2, int(742 * SS)), subtitle, font=f(SERIF_IT, 34 * SS), fill=(214, 205, 188))
    d.line([left + 2, int(806 * SS), left + 2 + 470 * SS, int(806 * SS)], fill=(70, 66, 58), width=SS)

    small = f(MONO, 15 * SS)
    d.text((left + 2, int(838 * SS)), "BASE SEPOLIA  ·  PLAY-MONEY CHIPS  ·  ON-CHAIN ESCROW",
           font=small, fill=DIM)
    d.text((left + 2, int(872 * SS)), "six seats   ·   kbird.ai/dead-mans-hand", font=small, fill=(110, 116, 112))

    out = canvas.resize((W, H), Image.LANCZOS)
    out.save(out_path)
    return out_path


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="title.png")
    args = ap.parse_args()
    run = Path(open("/tmp/one-run-dir").read().strip())
    path = build(run / args.out)
    print("wrote %s (%d bytes)" % (path, path.stat().st_size))


if __name__ == "__main__":
    main()
