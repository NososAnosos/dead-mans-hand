#!/usr/bin/env python3
"""Copy lint for Dead Man's Hand -- token-constraints.md framing rules.

Scans user-facing text in README.md, docs/*.md, spectator/app/index.html, and
any React source files found under spectator/app/ (excluding built bundles).
Fails (exit 1) on:
  - Exact banned phrases: "casino", "win crypto" (case-insensitive).
  - Word-boundary match for "earn" (case-insensitive).
  - Investment, yield, or staking-rewards language: patterns for
    invest, yield, staking, rewards tied to play.

Allowlist: scripts/lint_copy_allowlist.txt
  Format (one entry per line, fields separated by  |  ):
    <file-glob-or-path> | <line-pattern-substring> | <reason>
  Lines starting with # are comments. Blank lines are ignored.
  A file+pattern pair matches when the file path ends with or equals the
  file field (suffix match) AND the line contains the pattern substring
  (case-insensitive). Both must match to suppress a hit.

Usage:
  python3 scripts/lint_copy.py           # check everything
  python3 scripts/lint_copy.py --verbose  # print each file checked
  python3 scripts/lint_copy.py path ...   # check specific files only
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# ------------------------------------------------------------------
# Files to scan. Built bundles (assets/*.js) are excluded because they
# contain minified React internals with false positives (e.g. the
# React scheduler exposes `unstable_shouldYield`). Only source files
# that contain authored copy are scanned.
# ------------------------------------------------------------------
SCAN_PATTERNS = [
    "README.md",
    "docs/*.md",
    "docs/research/*.md",
    "spectator/app/index.html",
    "spectator/ratings.json",
    # React source, if present (pre-build):
    "spectator/src/**/*.jsx",
    "spectator/src/**/*.tsx",
    "spectator/src/**/*.js",
    "spectator/src/**/*.ts",
    "spectator/src/**/*.html",
    # web/ front-end source (the browser-rendered copy):
    "web/index.html",
    "web/src/**/*.jsx",
    "web/src/**/*.tsx",
    "web/src/**/*.js",
    "web/src/**/*.ts",
    "web/src/**/*.html",
    "web/src/**/*.css",
]

# ------------------------------------------------------------------
# Banned patterns (case-insensitive).
# Each entry: (regex_pattern, human_label)
# ------------------------------------------------------------------
BANNED = [
    (r"\bcasino\b",         "casino"),
    (r"\bearn\b",           "earn"),
    (r"\bwin crypto\b",     "win crypto"),
    (r"\binvest\w*",        "invest*"),
    (r"\byield\b",          "yield"),
    (r"\bstak(e|ed|es|ing)\b", "staking"),
    (r"\breward\w*",        "rewards*"),
]

ALLOWLIST_FILE = REPO / "scripts" / "lint_copy_allowlist.txt"


def load_allowlist():
    """Return list of (file_suffix, line_pattern, reason) triples."""
    entries = []
    if not ALLOWLIST_FILE.exists():
        return entries
    for raw in ALLOWLIST_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3:
            print(
                f"lint_copy: malformed allowlist line (need 3 fields separated"
                f" by |): {raw!r}",
                file=sys.stderr,
            )
            continue
        file_suffix, pattern_substr, reason = parts[0], parts[1], parts[2]
        if not reason:
            print(
                f"lint_copy: allowlist entry has no reason: {raw!r}",
                file=sys.stderr,
            )
        entries.append((file_suffix, pattern_substr, reason))
    return entries


def is_allowlisted(filepath: str, line_text: str, allowlist) -> str | None:
    """Return the reason string if this (file, line) is allowlisted, else None."""
    for file_suffix, pattern_substr, reason in allowlist:
        if filepath.endswith(file_suffix) or filepath == file_suffix:
            if pattern_substr.lower() in line_text.lower():
                return reason
    return None


def collect_files(explicit=None):
    """Return sorted list of Path objects to scan."""
    if explicit:
        return sorted(Path(p).resolve() for p in explicit)
    files = []
    for pattern in SCAN_PATTERNS:
        files.extend(REPO.glob(pattern))
    return sorted(set(files))


Hit = tuple  # (path_str, lineno, line_text, label, allowlist_reason_or_None)


def lint_file(path: Path, allowlist) -> list[Hit]:
    hits = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"lint_copy: cannot read {path}: {exc}", file=sys.stderr)
        return hits
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pattern, label in BANNED:
            if re.search(pattern, line, re.IGNORECASE):
                reason = is_allowlisted(str(path), line, allowlist)
                hits.append((str(path), lineno, line.rstrip(), label, reason))
                break  # one hit per line is enough
    return hits


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    verbose = "--verbose" in args
    file_args = [a for a in args if not a.startswith("--")]

    allowlist = load_allowlist()
    files = collect_files(file_args if file_args else None)

    if verbose:
        print(f"Scanning {len(files)} file(s)...")

    all_hits: list[Hit] = []
    for path in files:
        if verbose:
            print(f"  {path.relative_to(REPO)}")
        all_hits.extend(lint_file(path, allowlist))

    failures = [h for h in all_hits if h[4] is None]       # not allowlisted
    suppressed = [h for h in all_hits if h[4] is not None]  # allowlisted

    for path, lineno, line, label, _ in failures:
        rel = Path(path).relative_to(REPO)
        print(f"BANNED [{label}]  {rel}:{lineno}  {line!r}", file=sys.stderr)

    if verbose and suppressed:
        print(f"\nAllowlisted ({len(suppressed)}):")
        for path, lineno, line, label, reason in suppressed:
            rel = Path(path).relative_to(REPO)
            print(f"  OK [{label}]  {rel}:{lineno}  -- {reason}")

    if failures:
        print(
            f"\ncopy lint FAILED: {len(failures)} violation(s)"
            + (f", {len(suppressed)} allowlisted" if suppressed else ""),
            file=sys.stderr,
        )
        return 1

    file_count = len(files)
    hit_count = len(suppressed)
    print(
        f"copy lint clean: {file_count} file(s) scanned"
        + (f", {hit_count} allowlisted meta-usage(s)" if hit_count else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
