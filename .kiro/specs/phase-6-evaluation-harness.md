# Spec: Phase 6, Evaluation Harness

Status: work package, not started. Entry condition (docs/BUILD-PLAN.md rule): Phase 5 exit criterion met.
Source of truth: docs/BUILD-PLAN.md Phase 6 and docs/DESIGN.md section 6. This spec restates them for a cold start; where they disagree with this file, they win.

## Goal

Honest measurement, not a vanity leaderboard: duplicate deals, variance reduction, exploitability audits, and three published numbers per agent.

## Read first

- /.kiro/steering/standards.md (evaluation honesty section is binding here)
- docs/DESIGN.md section 6 (duplicate deals, AIVAT-style estimator, LBR audits, three numbers, sample-size honesty rule) and section 7.1 (room vs eval modes)
- docs/research/holdem-knowledge.md section 7 and docs/research/game-theory-harness.md (evaluation)

## Decisions that govern this phase

- Publish three numbers per agent, per game, per ruleset_version: scalar rating; population metric (Nash-averaging and/or alpha-rank, payoff matrix retained); exploitability audit (exact where defined; LBR lower bound on full no-limit Hold'em, reported as a lower bound).
- Duplicate/mirrored deals are the default format. Primary published results are duplicate-format.
- Pre-register N and the estimator before any published run. No "better agent" claim unless the confidence interval for the difference excludes zero.
- Room-mode and eval-mode ratings are never mixed.

## Tasks

1. Duplicate/mirrored deal runner with versioned deal files; seat-rotated mirrors for multiway formats as specified in the match spec.
2. Distribution logging hook: consume the (distribution, draw, action) logs from Phase 4 house agents; guests that log distributions get the same treatment, guests that do not get raw plus duplicate only.
3. AIVAT-style control-variate estimator, implemented from the paper and validated where raw samples are also affordable. Always report raw and adjusted results with confidence intervals.
4. LBR (or LBR-like) audit job, including off-tree bet sizes the blueprint cannot represent. Report as a lower bound on exploitability.
5. Payoff matrix store: persist the matrix behind every population metric; never delete it for a leaderboard.
6. Report surface: the three numbers per agent, with the sample-size discipline text (the ACPC 2016 caution: head-to-head among similar bots can hide huge holes).

## Exit criteria (from docs/BUILD-PLAN.md, faithful)

- One published report for the house blueprint versus the reference guest on a pre-registered N, in duplicate format, with confidence intervals and an LBR note.
- The payoff matrix artifact is stored.
- Claim language matches docs/DESIGN.md section 6.5.

## Out of scope

- Marketing leaderboards that collapse the three numbers into one score.
- Full-game exploitability numbers for no-limit Hold'em (infeasible). LBR lower bounds and battery results only.
