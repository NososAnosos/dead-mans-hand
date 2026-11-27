"""Copy lint for published pages, per /.kiro/steering/token-constraints.md.

Fails when a banned phrase appears in any published copy file: "casino",
"earn", "win crypto", and investment, yield, staking or rewards language.
Published prose is also em-dash-free by house style. Run directly or via
tests/test_spectator.py, which lints the same list on every test run.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

BANNED = [r"casino", r"\bearn", r"win crypto", r"\binvest", r"\byield",
          r"\bstak(e|ed|es|ing)\b", r"\breward"]

PUBLISHED = [
    "web/index.html",
    "web/src/App.jsx",
    "web/src/Cards.jsx",
    "web/src/lobby.jsx",
    "web/src/styles.css",
    "web/src/tableState.js",
    "spectator/ratings.json",
    "docs/SPECTATOR.md",
]


def lint(paths):
    """Return (path, pattern) for every banned match, plus em-dash violations."""
    failures = []
    for path in paths:
        text = Path(path).read_text(encoding="utf-8").lower()
        for pattern in BANNED:
            if re.search(pattern, text):
                failures.append((str(path), pattern))
        if "—" in text:
            failures.append((str(path), "em-dash"))
    return failures


def main() -> None:
    failures = lint(REPO / name for name in PUBLISHED)
    for path, pattern in failures:
        print(f"BANNED: {pattern!r} in {path}", file=sys.stderr)
    if failures:
        raise SystemExit(1)
    print(f"copy lint clean: {len(PUBLISHED)} files")


if __name__ == "__main__":
    main()
