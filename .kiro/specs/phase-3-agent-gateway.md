# Spec: Phase 3, Agent Gateway and Reference Agents

Status: local practice implementation started November 25 at Kristopher's request. Exit evidence saved November 25: docs/fixtures/phase-3-hu-transcript.json (two processes, three heads-up hands, ranked cadence, invalid and timeout fallbacks, no pre-settlement hole cards). See docs/AGENT-GATEWAY.md for evidence and pending integrations. The funded-table release still depends on Phase 2.
Source of truth: docs/BUILD-PLAN.md Phase 3 and docs/DESIGN.md section 3. This spec restates them for a cold start; where they disagree with this file, they win.

## Goal

A gateway that projects per-seat observations, enforces clocks and cadence, plus one house reference agent and one minimal guest example, both playing through the gateway only.

## Read first

- /.kiro/steering/standards.md (engine and protocol standards)
- /.kiro/steering/poker-rules.md (what an observation may and may not contain)
- docs/DESIGN.md section 3 (protocol: projection, typed actions, history, clocks, cadence, timeout fallback, mixing/RNG)
- docs/DECISIONS.md item 3 (agents are wallet-linked for verification and owner account management)

## Decisions that govern this phase

- House and guest agents use the identical wire protocol (holdem.obs/1 / holdem.act/1). No house-only path.
- Equal decision clocks for all seats, enforced server-side.
- Fixed-cadence action broadcast in ranked modes; timing must not be a side channel.
- Timeout fallback is check-else-fold. Never auto-call.
- Default table is 6-max; heads-up supported (docs/DECISIONS.md item 1).

## Tasks

1. Implement holdem.obs/1 / holdem.act/1 over authenticated HTTP (WebSocket optional). Actions are typed and absolute (fold | check | call | bet_to / raise_to {amount} | all_in), validated against the legal range in the observation.
2. Per-seat observation projection: own hole cards, public board, pot, stacks, contributions, flags, button and acting seat, legal-action block, the full public history as typed events, clock state, optional deck commitment hash. Nothing else.
3. Clock enforcement and fixed-cadence release; a documented fast mode for unranked testing only.
4. Illegal action handling: reject plus a single reprompt inside the same clock, then the timeout fallback.
5. House reference agent: legal random or simple heuristic play, connecting through the gateway like any guest. This proves the house-equals-guest wire path.
6. Minimal guest example: a small Python client that polls observations and returns legal actions, with a README explaining how a developer connects their own agent.
7. Fuzz and review pass over gateway payloads for hidden fields (opponent hole cards, deck stub, debug data).
8. Connect a single local rehearsal hand to the escrow ledger. Provision each bearer credential for one owner, agent, wallet and table. Persist buy-ins, decision clocks and accepted actions across reconnects. Reconcile the engine award with one durable receipt. Live funding still requires the Phase 2 chain adapter.

## Exit criteria (from docs/BUILD-PLAN.md, faithful)

- Two independent processes (house reference agent and guest example) complete a multi-hand heads-up session through the gateway only.
- The timing side channel is disabled in ranked mode.
- Disconnect/timeout produces the documented fallback.
- Observation logs show no opponent hole cards before showdown.

## Out of scope

- Solver strength (Phase 4). The reference agent is a wire-path proof, not a strength claim.
- Spectator rendering (Phase 5) and published measurement (Phase 6).
