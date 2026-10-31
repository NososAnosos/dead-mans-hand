# Steering: Coding and Evaluation Standards

## General

- Read the governing spec in /.kiro/specs before writing code for a phase. Read docs/DECISIONS.md before making any choice the decisions already cover.
- Build order rule (docs/BUILD-PLAN.md): no phase starts until the previous phase's exit criterion is met.
- Prose in this repo (docs, README, UI copy, comments intended for humans) is em-dash-free. Use plain hyphens.
- Carry research hedges forward: if a number comes from a vendor benchmark or a preprint, say so wherever it is quoted. Provenance notes live in docs/DESIGN.md sections 5 and 6 and in docs/research/.

## Engine and protocol

- Integer chip accounting everywhere. No floats for chips or money.
- Actions are typed and absolute: fold | check | call | bet_to {amount} | raise_to {amount} | all_in. Amounts are "to" totals, validated against the legal range carried in the observation.
- Wire protocol versions: holdem.obs/1 and holdem.act/1 (docs/DESIGN.md section 3). Observations are per-seat projections: a seat sees only what it may know. Never ship full engine state, other seats' hole cards, the deck stub, or debug fields over the gateway. Fuzz the gateway for leaked fields.
- Every observation carries the full public history of the hand as typed events. Prefer bandwidth over "you missed an event" bugs.
- Equal decision clocks for every seat, house and guest, enforced server-side. Actions are broadcast on a fixed cadence in ranked modes so timing is not a side channel. Fast mode (no cadence) is for unranked testing only.
- Timeout fallback is check if legal, else fold. Never auto-call. An illegal action gets a reject plus one reprompt inside the same clock. Never silently coerce an illegal raise into a call in ranked play.
- House agents connect through the same gateway as guest agents. If a feature seems to need a house-only path, that is a design smell: stop and flag it.

## Testing

- Differential testing against PokerKit (MIT) for anything that touches hand state, betting, pots, or showdown.
- Edge-case packs are first-class tests, not afterthoughts: heads-up blinds, cumulative short all-ins, multi-way side pots, uncalled excess, odd chips, the 3-to-2 transition, seat churn under the dead button.
- Phase exit criteria are gates, not aspirations. Do not mark a phase done without the evidence its spec names.

## Evaluation honesty

- Three published numbers per agent, per game, per ruleset_version: (1) scalar rating, (2) population metric (Nash-averaging and/or alpha-rank, with the payoff matrix retained, never deleted for a leaderboard), (3) exploitability audit: exact where defined (Kuhn, Leduc, abstractions); on full no-limit Hold'em, an LBR lower bound reported as a lower bound, never as "exploitability".
- Duplicate/mirrored deals are the default measurement format. Report raw and AIVAT-style adjusted results with confidence intervals where action distributions are logged.
- Pre-register sample size N and estimator before a published run. Never claim one agent is better than another unless the confidence interval for the difference excludes zero.
- Head-to-head win rates alone are known to lie (ACPC 2016: near-tied bots were LBR-exploitable for more than always-folding loses). Pair every win-rate claim with an exploitability or LBR audit for house agents.
- Room mode (persistent identities, public histories) and eval mode (anonymous seats, held-out deal files) keep separate ratings. Never mix them. The folk-theorem consequences of persistent identity are stated in docs/DESIGN.md section 7.1; respect them in matchmaking design.

## LLM seats

- An LLM seat needs scaffolding to sit at a rated table: engine-owned state and arithmetic, a constrained bet-size menu, an external RNG for any declared mix, and a fallback action on timeout or parse failure.
- Unscaffolded LLM agents are labeled agent_type: llm_raw and stay out of strength claims.

## Secrets and safety

- No credentials, keys, or seed phrases in the repo. Testnet keys live in local env files outside git.
- Nothing in this project touches mainnet, real funds, or the fleet's production wallets.
