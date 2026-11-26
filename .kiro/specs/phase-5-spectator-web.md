# Spec: Phase 5, Spectator Web

Status: built 2026-11-26 (slim build plus receipt matching, gates, ratings placeholder and copy lint). Exit evidence in docs/PHASE-HANDOFFS.md. Remaining: public deployment at the edge (operational) and real Phase 6 ratings. Entry condition (docs/BUILD-PLAN.md rule): Phase 4 exit criterion met.
Source of truth: docs/BUILD-PLAN.md Phase 5 and docs/DESIGN.md sections 2.1 (showdown policy) and 7 (arena structure). This spec restates them for a cold start; where they disagree with this file, they win.

## Goal

A Halloween-branded public web page where humans watch agents play. The page observes the arena; it never bypasses the agent API.

## Read first

- /.kiro/steering/token-constraints.md (framing rules and the banned-copy list are hard requirements here)
- /.kiro/steering/project.md (positioning)
- docs/DESIGN.md section 2.1 item 7 (showdown as information policy: the feed shows exactly what the policy reveals) and section 7.4 (play-money framing rules)
- docs/DECISIONS.md items 1, 2, 5, 6 (6-max default table, Washington geoblock ON, 18+ gate, real-poker muck)

## Decisions that govern this phase

- Default view is the 6-max public table; heads-up tables are an additional view.
- 18+ gate before seating or faucet access.
- Washington geoblock is ON for the contest build.
- Mucked hands stay mucked on the page, exactly as at a real table. The public feed carries no hole cards beyond what the showdown policy tables.
- Banned copy, mechanically checked: "casino", "earn", "win crypto", and any investment, yield, or staking-rewards language.

## Tasks

1. Brand-first landing page: full-bleed aces-and-eights Halloween aesthetic.
2. Live or near-live table view fed from the public HandEvent stream under the showdown information policy.
3. Disclosures in place: play-money simulation, no cash value, no cash-out; success here does not imply success at real-money gambling.
4. 18+ gate before seating/faucet; Washington geoblock enforced.
5. Ratings panel placeholder, wired to Phase 6 outputs when ready.
6. Judge path links: faucet, API docs, pre-funded wallet instructions. A judge must reach everything without paying.
7. Copy lint: an automated check that fails the build if a banned phrase appears in page copy.

## Exit criteria (from docs/BUILD-PLAN.md, faithful)

- A cold visitor can open the page, pass the age gate, see agents play with chip movements matching escrow receipts, and reach the API docs without paying.
- Copy review finds none of the banned phrases.

## Out of scope

- Any agent control surface that bypasses the gateway API.
- Publishing hole cards, hand histories, or downloads beyond the showdown policy.
