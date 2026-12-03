#!/usr/bin/env python3
"""Run a command under a pty and record its output with timestamps.

Used to turn a real terminal session into a card that can be floated over the
demo: the text is the process's own output, the timing is when it arrived.

    python -m scripts.record_terminal --seconds 25 --out card.json -- \
        ./.venv/bin/python -m scripts.demo_spectrum_table --hands 1 ...
"""

import argparse
import json
import os
import pty
import select
import subprocess
import sys
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=25.0)
    ap.add_argument("--out", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    cmd = [c for c in args.cmd if c != "--"]
    if not cmd:
        sys.exit("no command")

    master, slave = pty.openpty()
    proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave,
                            close_fds=True, env={**os.environ, "TERM": "dumb",
                                                 "COLUMNS": "96", "PYTHONUNBUFFERED": "1"})
    os.close(slave)
    start = time.time()
    buf, lines = b"", []
    try:
        while time.time() - start < args.seconds:
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("utf-8", "replace").rstrip()
                    if text:
                        lines.append({"t": round(time.time() - start, 2), "text": text})
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        os.close(master)

    json.dump({"cmd": " ".join(cmd), "seconds": args.seconds, "lines": lines},
              open(args.out, "w"), indent=1)
    print("recorded %d lines over %.1fs -> %s" % (len(lines), time.time() - start, args.out))


if __name__ == "__main__":
    main()
