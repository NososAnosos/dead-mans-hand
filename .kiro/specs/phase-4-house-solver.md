# Spec: Phase 4, House Solver

Status: calibration ladder and blueprint pipeline done 2026-11-26 (see docs/SOLVER.md and docs/fixtures/solver-calibration.json). Remaining: heads-up depth-limited re-solving and any longer training runs before Phase 6 strength measurement. Entry condition (docs/BUILD-PLAN.md rule): Phase 3 exit criterion met.
Source of truth: docs/BUILD-PLAN.md Phase 4 and docs/DESIGN.md section 5. This spec restates them for a cold start; where they disagree with this file, they win.

## Goal

The OpenSpiel calibration ladder, then a Hold'em blueprint seat that is honest about its limits. House agents play through the Phase 3 gateway only and log action distributions for Phase 6.

## Read first

- /.kiro/steering/standards.md (evaluation honesty, LLM seat rules)
- docs/DESIGN.md section 5 (solver path, play-time strength, LLM scaffolding requirements) and section 3.7 (mixing and RNG)
- docs/research/holdem-knowledge.md section 3 (solver science) and docs/research/game-theory-harness.md (algorithm families)
- docs/DECISIONS.md item 1 (6-max is the headline seat; heads-up is a supporting format)

## Decisions that govern this phase

- 6-max is the headline house agent: coarse blueprint plus depth-limited search, with NO Nash certificate claimed. Pluribus did not solve 6-max Nash and neither do we.
- Heads-up gets blueprint plus depth-limited or nested subgame re-solving inside the shared decision clock. A re-solving agent at a longer clock is a different agent; clocks stay equal for all seats.
- Sampling from a strategy distribution uses a CSPRNG whose seed is not derived from public state; log (distribution, draw, action) for AIVAT in Phase 6.
- LLM seats are not strength seats. Any LLM agent follows the scaffolding requirements in docs/DESIGN.md section 5.2 or is labeled agent_type: llm_raw and kept out of strength claims.

## Tasks

1. Kuhn poker: tabular CFR/CFR+; drive exploitability toward zero. This is the unit test for the regret code.
2. Leduc poker: MCCFR or CFR+; reproduce the known approximate game value; keep exact best-response exploitability as a regression gate.
3. Abstracted Hold'em blueprint: MCCFR (external sampling) on a coarse card abstraction plus a restricted bet-size tree.
4. Play-time layer: depth-limited search inside the shared clock for heads-up; coarse blueprint plus depth-limited search for 6-max.
5. Distribution logging on every decision, in the shape Phase 6 consumes.
6. README for the solver: state plainly what was and was not proven, especially for 6-max.

## Exit criteria (from docs/BUILD-PLAN.md, faithful)

- Kuhn exploitability below a stated epsilon.
- Leduc exploitability regression green.
- The blueprint agent seats at a live table via the gateway and completes hands within the clock.
- The README states what was and was not proven (especially 6-max).

## Out of scope

- Claiming equilibrium guarantees in multiplayer. Quality claims for 6-max are empirical (duplicate win rates plus LBR-style audits in Phase 6), never certificates.
- Training compute beyond the realistic indie budget described in docs/DESIGN.md section 5.1.
