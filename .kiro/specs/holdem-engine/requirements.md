# Requirements: Hold'em Engine (Phase 1)

Source of truth: `docs/DESIGN.md` section 2 and `docs/BUILD-PLAN.md` Phase 1.
Decisions: `docs/DECISIONS.md`.

## Scope

An authoritative no-limit Texas Hold'em state machine for 2 to 6 players,
cash format, rake-free. Engine and tests only. No token, no gateway, no web.

## Requirements

1. The engine SHALL use integer chip accounting everywhere. No floats.
2. Actions SHALL be typed and absolute: fold, check, call, bet_to(amount),
   raise_to(amount), all_in. Amounts are "to" totals in chips.
3. Every hand SHALL record a `ruleset_version` string.
4. Heads-up SHALL invert: the button posts the small blind, acts first
   preflop, and acts last postflop.
5. With 3 or more players, the small blind SHALL be the first active seat
   left of the button and the big blind the next; the big blind retains the
   option to raise preflop when all others call.
6. The minimum opening bet on a street SHALL be the big blind, unless the
   bettor is all-in for less. A raise SHALL be at least the size of the
   previous bet or raise on that street.
7. A short all-in SHALL NOT reopen betting for players who already acted.
   Cumulative short all-ins whose increments sum to a full raise SHALL
   reopen betting. The engine SHALL track per-player raise rights, not
   only the last raise size.
8. Side pots SHALL be built from total per-hand contributions by levels.
   Uncalled excess SHALL be returned to the bettor before pot construction.
   Each pot SHALL settle separately, main pot first. An odd chip in a split
   pot SHALL go to the first winner to the left of the button for that pot.
9. A hand with one non-folded player SHALL award all pots to that player
   without showdown. The winner's hole cards SHALL NOT be revealed.
10. At showdown, tabled hand value SHALL be authoritative (cards speak).
    When betting completes with all remaining players all-in, all hands
    SHALL be tabled. Otherwise the last aggressor on the final street
    tables first; players who can muck SHALL muck without their cards
    entering the public record.
11. The table SHALL use a dead-button procedure under seat churn, including
    the 3-to-2 transition, such that no player pays the big blind twice in
    a row or skips it because of churn.
12. The shuffle SHALL be Fisher-Yates driven by a 32-byte CSPRNG seed.
    Before a hand, the engine SHALL expose a commitment hash binding the
    deck; after the hand it SHALL reveal the seed material so any party
    can reconstruct and verify the deck.
13. There SHALL be no burn cards in the engine. The deck is dealt directly.
14. Straddles, antes, run-it-twice, and rake SHALL be off in ruleset v1.

## Acceptance

- A pytest suite covers each requirement plus the crafted edge cases:
  heads-up blinds, cumulative short all-ins, multi-way side pots, uncalled
  excess, odd chips, the 3-to-2 button transition, the big-blind option,
  all-in runouts, and the muck policy.
- A differential harness drives this engine and PokerKit (MIT) with the
  same seeded decks and the same legal action sequences and compares
  final stacks and pot awards. The Phase 1 gate is in `docs/BUILD-PLAN.md`.
- A commit-reveal verify path reconstructs a published hand's deck from
  the revealed seed.
