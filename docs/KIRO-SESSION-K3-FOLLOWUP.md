# Session K3 Follow-up: stale copy_lint.py references

Commit: d462f5a  
Branch: kiro/two-door-auth  
Task: fix three documentation references to the deleted `scripts/copy_lint.py` so they point at `scripts/lint_copy.py`.

---

## References found and changed

A tree-wide search for `copy_lint` (excluding `.git/` and `docs/KIRO-SESSION-K3.md`) found five hits:

| File | Line | Type | Action |
|------|------|------|--------|
| `docs/PHASE-HANDOFFS.md` | 99 | stale script name + false em-dash claim | Updated (see below) |
| `docs/JUDGE-DRY-RUN.md` | 92 | SP10: stale script name + invalid directory args | Updated (see below) |
| `docs/JUDGE-DRY-RUN.md` | 124 | C1: stale script name | Updated (see below) |
| `tests/test_spectator.py` | 367 | Function name `test_copy_lint_catches_a_planted_banned_phrase` | Not touched - it is a name, not a script reference |
| `scripts/lint_copy_allowlist.txt` | 62 | Comment documenting what PHASE-HANDOFFS.md line 99 says | Not touched - it is a comment in the allowlist, not a script reference |

### docs/PHASE-HANDOFFS.md line 99

Before:
```
- **Copy lint.** `scripts/copy_lint.py` fails on the banned phrases (casino, earn, win crypto, investment, yield, staking, rewards) and em-dashes across every published file; `tests/test_spectator.py` runs it on each test run and includes a planted-phrase negative test.
```

After:
```
- **Copy lint.** `scripts/lint_copy.py` fails on the banned phrases (casino, earn, win crypto, investment, yield, staking, rewards) across the whole tree (33 files including web/src). The em-dash check was part of the deleted `scripts/copy_lint.py` and is not present in the current script. `tests/test_spectator.py` runs it on each test run and includes a planted-phrase negative test.
```

### docs/JUDGE-DRY-RUN.md SP10 (line 92)

Before:
```
| SP10 | Confirm no banned phrases appear in the served page source: `.venv/bin/python scripts/copy_lint.py web/src/ docs/ spectator/` | Script exits 0 (no banned phrases found) | |
```

After:
```
| SP10 | Confirm no banned phrases appear in the served page source: `.venv/bin/python scripts/lint_copy.py` | Script exits 0 (no banned phrases found) | |
```

Directory arguments removed: `lint_copy.py` takes explicit file paths or no arguments; directory arguments are silently ignored (the script's glob logic roots from `REPO`, not from the argument as a directory).

### docs/JUDGE-DRY-RUN.md C1 (line 124)

Before:
```
| C1 | Run the copy lint against all published files: `.venv/bin/python scripts/copy_lint.py` | Exits 0; no output (no banned phrases found) | |
```

After:
```
| C1 | Run the copy lint against all published files: `.venv/bin/python scripts/lint_copy.py` | Exits 0; no output (no banned phrases found) | |
```

---

## Pre-existing uncommitted change

`docs/JUDGE-DRY-RUN.md` already carried an uncommitted change from an earlier session: the Notes section was updated to record that the public spectator is now live at `https://deadmanshand.pages.dev/`. That change was included in the same commit.

---

## Verification

### `python3 scripts/lint_copy.py` (and `.venv/bin/python scripts/lint_copy.py`)

```
copy lint clean: 33 file(s) scanned, 73 allowlisted meta-usage(s)
EXIT:0
```

### Copy-lint pytest selection (9 tests)

```
tests/test_spectator.py::test_page_copy_avoids_banned_phrases[index.html] PASSED
tests/test_spectator.py::test_page_copy_avoids_banned_phrases[App.jsx] PASSED
tests/test_spectator.py::test_page_copy_avoids_banned_phrases[Cards.jsx] PASSED
tests/test_spectator.py::test_page_copy_avoids_banned_phrases[lobby.jsx] PASSED
tests/test_spectator.py::test_page_copy_avoids_banned_phrases[styles.css] PASSED
tests/test_spectator.py::test_page_copy_avoids_banned_phrases[tableState.js] PASSED
tests/test_spectator.py::test_page_copy_avoids_banned_phrases[ratings.json] PASSED
tests/test_spectator.py::test_page_copy_avoids_banned_phrases[SPECTATOR.md] PASSED
tests/test_spectator.py::test_copy_lint_catches_a_planted_banned_phrase PASSED

9 passed in 0.11s
```

---

## Commit

```
commit d462f5a
docs: point copy-lint references at lint_copy.py

Also includes a pre-existing uncommitted Notes-section edit in
docs/JUDGE-DRY-RUN.md from an earlier session (public spectator URL
now live at deadmanshand.pages.dev).

 2 files changed, 4 insertions(+), 4 deletions(-)
```
