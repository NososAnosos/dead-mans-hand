# Kiroween Credits: Readiness Checklist

Purpose: when the Kiro credits land, zero time is lost to cold start. Everything Kiro needs is already in the repo: steering and phase specs in /.kiro, the design in docs/DESIGN.md, the plan in docs/BUILD-PLAN.md, and the decisions in docs/DECISIONS.md.

## Where things stand (Oct 31, 2026)

- The credits request form was submitted Oct 31, 2026. The form required: Devpost registration for Kiroween, the Devpost email and profile URL, country of residence, a Kiro account with its Kiro user ID, a named category (Frankenstein) plus a sentence about the planned build, and consent to a Didit identity verification if otherwise eligible.
- If a Didit verification email arrives (photos of a government ID plus face, instructions by email, run on Devpost's behalf), complete it promptly. Review and distribution were stated as within 48 business hours.
- The credit code arrives by email once the request is approved. Watch the inbox of the Devpost email address, including spam and promotions folders.

## Redeem the moment the code arrives

1. Log into Kiro. Use the same account whose Kiro user ID was on the request form; redemption requires a Kiro login.
2. Redeem the code inside Kiro. Success looks like this message: "Kiroupon successfully redeemed!"
3. Confirm the balance: credits appear within 1 to 2 minutes, shown with a kiroween prefix.
4. Open docs/KIRO-KICKOFF.md and run prompt 1.

## Hard dates (do not miss)

| Date | What |
|---|---|
| Tue Dec 1, 2026, 12:00 PM PT | Last moment to request credits (already done Oct 31) |
| Fri Dec 4, 2026 | Last day to redeem the code. Unredeemed codes expire and will not be replaced. |
| Fri Dec 4, 2026, 2:00 PM PT | Kiroween submission deadline. |
| Dec 31, 2026, 11:59 PM PT | Redeemed credits expire. |

Note the collision: the redemption deadline and the submission deadline fall on the same day, and the submission matters more. Redeem immediately on arrival, never in December.
Terms from the form: one code per entrant; credits are for building the hackathon submission; no cash value.

## If the code has not arrived

- The stated review and distribution window is 48 business hours after the request (and after any Didit step). Past that window: check spam and promotions, confirm the balance in the Kiro usage dashboard, and flag it the same day. The Dec 4 redemption deadline has no replacement policy, so silence is the expensive option.

## Prioritized burn plan (what the credits do first)

Sequencing logic: the Dec 4 submission deadline outranks the Dec 31 credit expiry. Credits burn on work that is (a) on the submission critical path, (b) specified well enough for Kiro to run cold from /.kiro/specs, and (c) expensive in human hours. Engine correctness (Phase 1) and the solver core (Phase 4) are test-gated fleet work; Kiro's comparative advantage is breadth implementation against a written spec.

1. Phase 3, agent gateway and reference agents (spec: /.kiro/specs/phase-3-agent-gateway.md). First because it is the integration spine: the token service, solver seats, spectator feed, and evaluation harness all hang off the gateway contract. It is also the most demonstrable Kiro work in the project: schemas, observation projection, clocks, cadence, fuzz tests.
2. Phase 5, spectator web (spec: /.kiro/specs/phase-5-spectator-web.md). Second because the demo video and the judge experience live here. It is high-visibility, self-contained once the HandEvent stream shape exists, and its copy rules (banned phrases, required disclosures) can be enforced mechanically by a lint.
3. Phase 6, evaluation harness scaffolding (spec: /.kiro/specs/phase-6-evaluation-harness.md). Third because the duplicate-deal runner, versioned deal-file format, payoff-matrix store, and three-number report template are well-bounded builds. The statistical core (AIVAT-style estimator, LBR audit) gets fleet review on top of the Kiro scaffolding.

Then, as capacity allows: Phase 2 contract and escrow test scaffolding (security-critical paths get extra human review regardless of who writes the first draft), Phase 4 blueprint plumbing (data pipelines, distribution logging), and Phase 7 submission materials (README judge path, Kiro usage narrative draft, checklist dry runs).

## Standing rules while burning

- Every Kiro task starts from a spec in /.kiro/specs plus the steering files. Work that is not in a spec gets added to the spec first; the spec is the receipt that the Kiro use is genuine.
- Phase exit criteria still gate. Kiro output that has not passed its phase gate is a draft, not a deliverable.
- After the Dec 4 submission, remaining balance can fund judge-period fixes and polish until Dec 31. Nothing deadline-critical may be scheduled after Dec 4.
