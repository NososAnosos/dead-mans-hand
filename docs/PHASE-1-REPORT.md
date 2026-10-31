# Phase 1 Report: Hold'em Engine

**Date:** 2026-10-31. **Ruleset:** `dmh-rules/1` (engine/ruleset.py; rules pinned in docs/DESIGN.md section 2.1).
**Gate:** docs/BUILD-PLAN.md Phase 1 exit criterion.

## What exists

A complete no-limit Texas Hold'em engine for 2 to 6 players, cash format, rake-free, in pure Python (standard library only), plus a differential test harness against PokerKit 0.7.7 (MIT).

| Path | Lines | Contents |
|---|---|---|
| engine/cards.py | 117 | Card model, canonical deck, best-5-of-7 evaluator with full tiebreakers |
| engine/shuffle.py | 57 | Seeded Fisher-Yates (SHA-256 counter draws, rejection sampling), commit-reveal |
| engine/actions.py | 38 | Typed actions: fold, check, call, bet_to, raise_to, all_in (absolute "to" totals, integer chips) |
| engine/engine.py | 749 | The hand state machine: blinds, betting rounds, raise rights, runout, settlement, showdown information policy |
| engine/table.py | 85 | Seat ring and dead-button procedure across hands, including the 3-to-2 transition |
| engine/ruleset.py | 8 | RULESET_VERSION and the v1 constants (no straddles, no antes, no rake, no burns) |
| tests/ (8 files) | 947 | 54 pytest tests: evaluator, shuffle/commit-reveal, betting order, raise rights, side pots, showdown policy, table transitions, differential smoke |
| tests/differential/run_differential.py | 556 | Seeded differential runner vs PokerKit with legality cross-checks and replayable disagreement records |

Pinned rules implemented and unit-tested: heads-up inversion (button is the small blind, first preflop, last postflop); big-blind option; minimum opening bet and minimum raise increments; short all-in does not reopen; cumulative short all-ins do reopen (per-player raise-rights tracking, not just last raise size); side pots by contribution levels with folded players' chips as dead money inside the tiers the live players contest; uncalled excess returned before pot construction; split-pot remainder to the first winner left of the button; dead button under seat churn; showdown as information policy (all-in hands tabled, last aggressor first otherwise, beaten hands muck out of the public record, uncontested winner never revealed).

Commit-reveal: every hand exposes a commitment hash before the deal; after the hand, `reveal()` returns the seed and salt, and `engine.shuffle.verify` reconstructs the deck and checks it. Covered by tests/test_shuffle.py.

## Verification numbers (coordinator-run, this machine)

- Unit and edge-case suite: **54 passed, 0 failed** (`pytest tests/`), re-run on the final engine after all fixes.
- Evaluator differential vs PokerKit `StandardHighHand`: **200,000 comparisons, 0 mismatches** (random boards with two hole-card pairs, ordering and equality compared).
- Full-hand differential vs PokerKit (seeded battery, seed 777001, blinds 5/10, stack profiles 25/40/100 BB and mixed): **100,000 hands, 99,996 agreements, 4 recorded disagreements, 0 unexplained.** Per player count: 2, 3, 4, and 5 players ran 20,000 hands each with zero disagreements; 6 players ran 20,000 hands with the 4 disagreements, all in the two explained classes documented below. Full records: tests/differential/results/summary.json (the runner exits 1 whenever any disagreement is recorded, by design, so a completed run with explained divergences reports EXIT:1 alongside complete results).
- Every disagreement record carries the full deck, action trace, and both outcomes, and replays deterministically with the runner's machinery.

## How the differential works, and its two documented alignments

Both engines receive identical hole and board cards (PokerKit is dealt explicit cards; the three stub cards PokerKit requires as burns are allocated from the canonical deck, and the engine's deck is the same deck with those positions moved to the tail, per DESIGN's "burn cards do not exist in software"). At every decision the harness cross-checks actor, can-check, call amount, and min/max raise bounds between the engines; at hand end it compares final stacks exactly.

Two PokerKit behaviors are alignments of the harness, disclosed here rather than hidden:

1. **Uncalled-excess raises.** PokerKit forbids a raise that would only create uncalled excess (no live opponent can cover it). Our engine allows the action and returns the excess, which matches real table behavior. The harness treats this as agreement in the legality check and the random driver never selects such a raise, so the battery does not exercise bet sizing above the covering stack. This is a coverage boundary of the battery, not a rules disagreement.
2. **Seat churn is excluded from differential traces.** PokerKit advances the button by its own procedure; the pinned dead-button procedure (including 3-to-2) is covered by the engine's own unit tests instead.

## Disagreements found, and their disposition

**The development campaign (pre-fix engine, stopped at 72,152 hands, 40 disagreements, records preserved in tests/differential/results/summary-prefix.json): one engine bug, found and fixed.**

Split-pot remainders (37 of the 40 records). The engine built a settlement tier for every contribution level, including folded players' levels. When a folded player's level sat below the live players' levels, it manufactured a phantom pot, and that pot's split remainder landed differently from the single pot a dealer (and PokerKit) pushes. Two-part fix, both verified by replaying recorded traces to exact agreement: tiers with identical eligible sets are merged (folded chips are dead money inside real pots, never a tier of their own), and the split remainder goes entirely to the first winner left of the button, per DESIGN section 2.1 item 6 and PokerKit's own chip-pushing code. Maximum divergence before the fix was 5 chips in a 4-way split; no winner was ever wrong, only remainder placement. The remaining 3 of the 40 records were the short all-in reopening divergence documented as gate-battery class 1 below, already understood at the time.

**The gate battery (fixed engine, 100,000 hands): 4 disagreements, all explained oracle divergences where the pinned ruleset differs from PokerKit. No engine change for either class.**

1. **Short all-in reopening (3 records).** A player who has already acted and then faces an all-in wager smaller than a full-size bet (wagers of 2 to 6 chips against a 10-chip minimum, across the three records): PokerKit reopens raising to that player; the pinned ruleset (DESIGN section 2.1 item 5: a short all-in does not reopen betting for players who have already acted and are not facing a full-size wager) says it does not. The design governs.
2. **Tied winners across multiple real tiers (1 record, trace 20839).** Two players tied and won both the main pot (2,015) and a side pot (699). The pinned rules settle pot by pot (DESIGN section 2.1 item 6, "main pot first"), each pot's odd chip to the first winner left of the button, so both odd chips went to the same player. PokerKit settles the combined 2,714 in a single division (verified by inspecting its pre-push pot state), producing no odd chip and a 1-chip difference to each winner. Real dealing settles pot by pot; the design governs.

## What is NOT built yet

Everything after Phase 1: the Base Sepolia token, faucet, escrow and envelope buy-in (Phase 2); the agent gateway and reference agents (Phase 3); house solver agents (Phase 4); the spectator page (Phase 5); the evaluation harness (Phase 6); demo video and Devpost submission (Phase 7). The repo is a local git repository; it has not been pushed anywhere. The .kiro spec for this phase exists (specs/holdem-engine) and the Kiroween credits claimed 2026-10-31 had not yet arrived during this phase, so no credit-funded build work is claimed here.

## Phase 2 entry notes

The engine's settlement output (per-pot amount, eligible seats, winners) is the exact input the escrow's `settle_pots` consumes. Awards and returned excess are reported separately, which maps to envelope sweep behavior. Nothing in Phase 2 requires engine changes that are known today.
