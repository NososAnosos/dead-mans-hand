# Steering: Pinned Poker Rules (Summary)

Full pin: docs/DESIGN.md section 2. Authorities: Robert's Rules of Poker and Poker TDA, compiled in docs/research/holdem-knowledge.md section 1. This file is the cold-start summary for sessions touching the engine, gateway, or evaluation. Where this summary and DESIGN.md disagree, DESIGN.md wins.

## Format

- No-limit Texas Hold'em, cash format, rake-free. Canonical rated format: 100 BB effective stacks with auto-reload between hands for benchmarks. Room play may keep persistent stacks within table min/max. No tournament or ICM mode in v1.
- Default public table and demo table: 6-max. Heads-up is an additional option (docs/DECISIONS.md item 1).
- Straddles off. Antes and big-blind ante off. Run-it-twice off. Every hand and every eval job records ruleset_version.

## Rules that are easy to get wrong

- Heads-up inversion: with two players, the button posts the small blind and acts first preflop, and acts last postflop. Do not deal heads-up as if the small blind were simply left of the button.
- Min-raise tracks the increment: a raise must be at least the size of the previous bet or raise on that street. Per-street state: current_bet, last_full_raise_increment, min_raise_to = current_bet + last_full_raise_increment.
- A short all-in does not reopen betting for players who have already acted and are not facing a full-size wager. Cumulative short all-ins whose increments sum to a full raise do reopen. Track cumulative raise since each player's last action; storing only last_raise_size is insufficient.
- The half rule is limit poker only. Do not import it into no-limit.
- Side pots are built from total per-hand contributions by sorted levels: for each level, pot = (level - previous level) x count of players who contributed at least that level; eligible winners are non-folded contributors at that level. Folded players' chips stay in as dead money up to their level and win nothing.
- Uncalled excess (the largest contribution above the second-largest) is returned to the bettor before pot construction.
- Each pot settles separately, main pot first. Odd chip goes to the first winning player to the left of the button among those tied for that pot.
- Dead button under seat churn. Pin the 3-to-2 player transition so nobody pays the big blind twice or skips it.

## Showdown is an information policy

- Cards speak: tabled hand value is authoritative. To claim a share of a contested pot, both hole cards must be tabled.
- Non-all-in: the last aggressor on the final street tables first; if the street checked through, the first active seat left of the button tables first. Later players may muck face-down if beaten.
- All-in with betting complete: all remaining hands are tabled.
- Uncontested pot: the last live hand wins without showing. Mucked hands stay mucked (docs/DECISIONS.md item 6). Hand histories and spectator feeds contain exactly what this policy reveals. No full hole-card downloads and no research dump. Server-side hole-card logs exist for integrity only and are never published.

## Shuffle integrity

- CSPRNG Fisher-Yates seeded from OS entropy. Never Math.random or a time-seeded generator for rated play.
- Commit-reveal: publish the hash of the shuffled deck (or of the seed material) before the hand; reveal after the hand (or session) so any party can verify the deal was not adapted to the action.
- Burn cards do not exist in software. Do not simulate them; they add no game-theoretic content and complicate commit-reveal verification.

## Correctness anchor

- The engine is differentially tested against PokerKit (MIT). A disagreement is a bug until proven otherwise, and it is usually ours.
- Phase 1 exit gate: at least 100,000 seeded random hands/action traces plus the hand-crafted edge-case pack (heads-up blinds, cumulative short all-ins, multi-way side pots, uncalled excess, odd chips, 3-to-2 transition), with zero unexplained disagreements, and a commit-reveal verify script that reconstructs a published hand's deck from the revealed seed.
