#!/usr/bin/env python3
"""Screenshot the on-chain evidence and the live page for the submission.

Grabs the two contracts, the chip token's transfers, and the seven transactions
that prove a full escrow round trip (deploy, approve, seat, cash out, two gas
grants), plus the landing page at desktop size. Hashes are read from
data/evidence-tx.json, which is verified against the chain by the caller.

    xvfb-run -a python -m scripts.capture_evidence

BaseScan sits behind a Cloudflare check that headless Chromium fails, so this
runs a headed browser on a virtual display and waits for the real page.
"""

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "evidence" / "screens"
EXPLORER = "https://sepolia.basescan.org"
CHIPS = "0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860"
ESCROW = "0xAC5746AdA3E341656097bAaE1335983D4c5a8f91"

PAGES = [
    ("chips-contract", f"{EXPLORER}/address/{CHIPS}", False),
    ("chips-token-transfers", f"{EXPLORER}/token/{CHIPS}", False),
    ("escrow-contract", f"{EXPLORER}/address/{ESCROW}", False),
    ("escrow-transactions", f"{EXPLORER}/address/{ESCROW}#transactions", False),
    ("escrow-logs", f"{EXPLORER}/address/{ESCROW}#eventlog", False),
]


def settle(page, tries=20):
    """Wait out Cloudflare's check and drop the cookie banner before shooting."""
    for _ in range(tries):
        body = page.inner_text("body")[:200]
        if "security verification" not in body and "Just a moment" not in body:
            break
        page.wait_for_timeout(1500)
    page.wait_for_timeout(1200)
    dismiss(page)
    page.wait_for_timeout(700)


def dismiss(page):
    for sel in ("#cn-accept-cookie", "button:has-text('Got it')", "button:has-text('Accept')"):
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                el.click()
                page.wait_for_timeout(250)
                return
        except Exception:
            pass


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    txs = json.loads((ROOT / "data" / "evidence-tx.json").read_text())
    shots = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False,
                                    args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000},
                                  device_scale_factor=1.5)
        page = ctx.new_page()

        for name, url, full in PAGES:
            page.goto(url, wait_until="load", timeout=90000)
            settle(page)
            path = OUT / f"{name}.png"
            page.screenshot(path=str(path), full_page=full)
            shots.append(path)

        for name, meta in txs.items():
            page.goto(f"{EXPLORER}/tx/{meta['hash']}", wait_until="load", timeout=90000)
            settle(page)
            path = OUT / f"tx-{name}.png"
            page.screenshot(path=str(path))
            shots.append(path)

        # the live page, past the 18+ slab so the table is in shot
        ctx2 = browser.new_context(viewport={"width": 1600, "height": 1000},
                                   device_scale_factor=2)
        page2 = ctx2.new_page()
        page2.goto("https://kbird.ai/dead-mans-hand/", wait_until="load", timeout=90000)
        page2.wait_for_timeout(2500)
        try:
            gate = page2.query_selector("button:has-text('I am 18 or older')")
            if gate:
                gate.click()
                page2.wait_for_timeout(2000)
        except Exception:
            pass
        page2.screenshot(path=str(OUT / "site-hero.png"))
        shots.append(OUT / "site-hero.png")
        page2.screenshot(path=str(OUT / "site-full.png"), full_page=True)
        shots.append(OUT / "site-full.png")
        # a clean band of the hero art for titles and thumbnails
        page2.screenshot(path=str(OUT / "site-hero-band.png"),
                         clip={"x": 0, "y": 0, "width": 1600, "height": 330})
        shots.append(OUT / "site-hero-band.png")
        ctx2.close()

        browser.close()

    for path in shots:
        print("%-32s %8d bytes" % (path.name, path.stat().st_size))
    print("%d screenshots in %s" % (len(shots), OUT))


if __name__ == "__main__":
    sys.exit(main())
