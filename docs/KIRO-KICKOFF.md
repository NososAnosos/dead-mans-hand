# Kiro Kickoff: The First Three Tasks

Run these in order, in the repo root, the moment the credits show in Kiro with the kiroween prefix. Redemption steps and hard dates: docs/CREDITS-READINESS.md. Each prompt assumes Kiro has the repo open; the steering files in /.kiro/steering carry the constraints, and each prompt names its governing spec.

## Before prompt 1 (one minute)

- Confirm the credit balance is visible in Kiro.
- Confirm you are on the latest commit of the project repo.
- Skim docs/DECISIONS.md items 1 to 7. They are decided; do not relitigate them in session.

## Prompt 1: Orientation and the gateway contract

Spec: /.kiro/specs/phase-3-agent-gateway.md. Burn priority 1 in docs/CREDITS-READINESS.md.

Paste this:

```
Read .kiro/steering/project.md, .kiro/steering/standards.md,
docs/DESIGN.md section 3, and .kiro/specs/phase-3-agent-gateway.md.
Then define the holdem.obs/1 and holdem.act/1 wire schemas (the
SeatObservation per-seat projection and the typed absolute action
set) as code plus a short written contract doc. Also list the fuzz
cases that would prove no hidden field (opponent hole cards, deck
stub, debug data) can leak through the projection. Do not implement
the gateway server yet: schemas, projection rules, and the fuzz
case list are this task's output.
```

Expected output: versioned schema definitions for holdem.obs/1 and holdem.act/1, the projection rule list (exactly what a seat may see), and a fuzz case list mapped to Phase 3's exit criteria.

## Prompt 2: Spectator page scaffold

Spec: /.kiro/specs/phase-5-spectator-web.md. Burn priority 2.

Paste this:

```
Read .kiro/steering/token-constraints.md (framing rules),
.kiro/steering/project.md, and
.kiro/specs/phase-5-spectator-web.md. Scaffold the spectator web
page: Halloween brand landing (aces and eights), an 18+ gate, the
play-money disclosures, and a 6-max table view component driven by
a mock HandEvent stream shaped like the public feed in
docs/DESIGN.md section 7. Add a copy lint that fails on the banned
phrases: casino, earn, win crypto. Include the Washington geoblock
hook, stubbed, and judge-path links (faucet, API docs, pre-funded
wallet instructions).
```

Expected output: a page scaffold rendering a mock 6-max table, the age gate and disclosures in place, judge-path links present, and the copy lint running clean.

## Prompt 3: Evaluation harness scaffolding

Spec: /.kiro/specs/phase-6-evaluation-harness.md. Burn priority 3.

Paste this:

```
Read .kiro/steering/standards.md (evaluation honesty) and
.kiro/specs/phase-6-evaluation-harness.md. Build scaffolding only:
the duplicate/mirrored deal runner skeleton, the versioned
deal-file format, the payoff-matrix store, and the three-number
report template carrying the sample-size honesty text from
docs/DESIGN.md section 6.5. No estimator math yet: the AIVAT-style
estimator and the LBR audit are separate, reviewed tasks.
```

Expected output: a runner skeleton that consumes a deal file, the deal-file format document, the payoff-matrix store schema, and a report template with fields for all three numbers plus confidence intervals.

## After the three

- Work the burn plan in docs/CREDITS-READINESS.md in order (Phase 3, then Phase 5, then Phase 6 scaffolding, then the support work).
- Everything Kiro produces goes through the same phase gates as fleet-built work. Speed is the point of the credits; the gates are the point of the arena.
