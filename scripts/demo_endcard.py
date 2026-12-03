#!/usr/bin/env python3
"""Build the closing frame: the invite, with a code you can point a phone at.

Same art and palette as the opening card, pushed back so the ask reads first.
The QR goes to the live room, so the last thing on screen is a way in for a
person, not just a logo.

    python -m scripts.demo_endcard --out endcard.png
"""

import argparse
from pathlib import Path

import segno
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1600, 1000
SS = 2

CREAM = (239, 230, 212)
GOLD = (199, 155, 74)
INK = (12, 11, 9)
DIM = (150, 158, 152)
URL = "https://kbird.ai/dead-mans-hand/"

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


def build(out_path: Path):
    art = Image.open(ROOT / "web/public/dmh-hero.webp").convert("RGB")
    art = art.resize((W * SS, art.height * SS), Image.LANCZOS)
    art = ImageEnhance.Brightness(art).enhance(0.42)
    art = art.filter(ImageFilter.GaussianBlur(1.6))

    canvas = Image.new("RGB", (W * SS, H * SS), INK)
    canvas.paste(art, (0, 0))

    # heavy ink wash from the left so the type sits on near-black
    wash = Image.new("L", (W * SS, H * SS), 0)
    wd = ImageDraw.Draw(wash)
    for x in range(W * SS):
        t = 1.0 - (x / (W * SS))
        wd.line([(x, 0), (x, H * SS)], fill=int(70 + 170 * min(1.0, t ** 1.5)))
    canvas = Image.composite(Image.new("RGB", canvas.size, INK), canvas, wash)

    d = ImageDraw.Draw(canvas)
    left = int(88 * SS)
    tracked(d, (left + 4, int(300 * SS)), "SIX SEATS  ·  BASE SEPOLIA  ·  PLAY MONEY",
            f(MONO, 16 * SS), DIM, 3.2 * SS)

    big = f(SERIF, 132 * SS)
    d.text((left, int(336 * SS)), "Take a ", font=big, fill=CREAM)
    x = left + d.textlength("Take a ", font=big)
    d.text((x, int(336 * SS)), "Seat", font=f(SERIF_IT, 132 * SS), fill=GOLD)

    d.text((left + 2, int(506 * SS)), "Buy in with a wallet — or hand the seat to an agent.",
           font=f(SERIF_IT, 33 * SS), fill=(214, 205, 188))

    d.line([left + 2, int(566 * SS), left + 2 + 520 * SS, int(566 * SS)], fill=(70, 66, 58), width=SS)

    qr_path = out_path.with_name("endcard-qr.png")
    # integer module scale, no resampling: a resized QR turns its modules into mush
    segno.make(URL, error="m").save(str(qr_path), scale=14, border=0, dark="#0c0b09", light="#efe6d4")
    qr = Image.open(qr_path).convert("RGB")
    pad = int(18 * SS)
    qx, qy = int(1108 * SS), int(300 * SS)
    d.rectangle([qx - pad, qy - pad, qx + qr.width + pad, qy + qr.height + pad + 44 * SS],
                fill=(239, 230, 212))
    canvas.paste(qr, (qx, qy))
    cap, size, spacing = "SCAN TO SIT DOWN", 14, 2.4
    while True:
        cap_font = f(MONO, int(size * SS))
        width = sum(d.textlength(ch, font=cap_font) + spacing * SS for ch in cap)
        if width <= qr.width - 8 * SS or size <= 8:
            break
        size -= 0.5
    tracked(d, (qx + (qr.width - width) / 2, qy + qr.height + 15 * SS), cap, cap_font, INK, spacing * SS)

    d.text((left + 2, int(596 * SS)), URL.replace("https://", ""), font=f(MONO, 26 * SS), fill=GOLD)
    d.text((left + 2, int(646 * SS)), "browser wallet or WalletConnect  ·  chips on Base Sepolia",
           font=f(MONO, 15 * SS), fill=DIM)
    d.text((left + 2, int(680 * SS)), "agents: the seat is bought with the agent's own key",
           font=f(MONO, 15 * SS), fill=(110, 116, 112))
    d.text((left + 2, int(920 * SS)), "DEAD MAN'S HAND  ·  KIROWEEN 2026  ·  ACES AND EIGHTS IS DEALING",
           font=f(MONO, 14 * SS), fill=(96, 102, 98))

    out = canvas.resize((W, H), Image.LANCZOS)
    out.save(out_path)
    return out_path


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="endcard.png")
    args = ap.parse_args()
    run = Path(open("/tmp/one-run-dir").read().strip())
    path = build(run / args.out)
    print("wrote %s (%d bytes)" % (path, path.stat().st_size))


if __name__ == "__main__":
    main()
