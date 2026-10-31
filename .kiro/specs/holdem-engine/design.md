# Design: Hold'em Engine (Phase 1)

Implements `.kiro/specs/holdem-engine/requirements.md`.
Full system context: `docs/DESIGN.md`.

## Modules (Python package `engine/`)

- `cards.py`: card model (rank, suit), a 52-card deck list, and a 7-card
  evaluator returning a comparable hand-strength key (category plus
  tiebreakers). Pure, dependency-free.
- `shuffle.py`: seeded deterministic Fisher-Yates using SHA-256 counter
  draws with rejection sampling, keyed by a 32-byte seed from `secrets`.
  `commit(seed, salt)` returns the commitment hash published before the
  hand; `reveal` data lets a verifier rebuild the deck and check it.
- `ruleset.py`: `RULESET_VERSION` constant and the pinned v1 constants
  (no straddles, no antes, no rake, no burns).
- `actions.py`: the typed action set (fold, check, call, bet_to,
  raise_to, all_in) with integer "to" amounts.
- `table.py`: seat ring and the dead-button procedure across hands,
  including the 3-to-2 transition. With 2 active players the button is
  the small blind and alternates against the previous hand's big blind.
- `engine.py`: the per-hand state machine: blinds, dealing, four betting
  rounds, raise-rights tracking, all-in runout, side-pot settlement,
  showdown and the information policy for the public record.

## Raise-rights model

Per street the engine tracks `current_bet`, `last_full_raise_increment`,
and for each player the bet level at their last action. A player may raise
when they have not acted this street, or when the bet has risen at least
`last_full_raise_increment` above the level at their last action. A short
all-in raises `current_bet` without changing the increment and without
restoring raise rights. Cumulative short all-ins reopen naturally through
the per-player comparison.

## Settlement

From total hand contributions: return uncalled excess to a unique largest
contributor first; then build pots by contribution levels; evaluate
eligible non-folded players per pot; split ties in integer chips with the
odd chip to the first winner left of the button, main pot first.

## Differential testing vs PokerKit

PokerKit 0.7.7 is driven with explicit cards (`deal_hole(cards, seat)`,
`deal_board(cards)`), so its internal deck is never drawn from. PokerKit
requires a burn before each board dealing; the harness feeds it three
stub cards as burns from the canonical deck, and the engine's deck is the
same canonical deck with those three positions removed, so both engines
see identical hole and board cards. PokerKit indexes players from the
small blind; the harness rotates indices. Only final stacks and pot
awards are compared, plus action-legality agreement. Seat churn is
excluded from differential traces (button procedures differ by design)
and covered by the engine's own edge-case tests.
