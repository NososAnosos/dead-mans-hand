# Tasks: Hold'em Engine (Phase 1)

- [x] 1. Scaffold: `pyproject.toml`, package layout, ruleset constants.
- [x] 2. `cards.py`: card model and 7-card evaluator with unit tests.
- [x] 3. `shuffle.py`: seeded shuffle, commit-reveal, verify test.
- [x] 4. `actions.py` and betting-round state: blinds (incl. heads-up
      inversion), action order, street closure, big-blind option.
- [x] 5. Raise rights: min-raise increments, short all-in no-reopen,
      cumulative reopen, per-player tracking, edge-case tests.
- [x] 6. Settlement: uncalled excess, side pots by levels, odd chip,
      multi-way tests.
- [x] 7. Showdown and information policy: table order, all-in table-all,
      mucking, uncontested no-reveal, tests.
- [x] 8. `table.py`: dead button ring, 3-to-2 and 2-to-3 transitions,
      tests.
- [x] 9. Differential harness vs PokerKit with seeded traces and a JSON
      summary; run the largest feasible batch toward the 1e5 gate.
- [x] 10. `docs/PHASE-1-REPORT.md`: what exists, observed numbers, what
      is not built yet.
