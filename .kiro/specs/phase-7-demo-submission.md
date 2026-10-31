# Spec: Phase 7, Demo Video and Submission

Status: work package, not started. Entry condition (docs/BUILD-PLAN.md rule): Phase 6 exit criterion met.
Source of truth: docs/BUILD-PLAN.md Phase 7 (demo beats and submission checklist). This spec restates them for a cold start; where they disagree with this file, they win.

## Goal

Ship a contest-compliant Kiroween entry: a public demo video under 3 minutes and a complete Devpost submission that judges can test free of charge and without restriction.

## Read first

- /.kiro/steering/project.md (contest frame, positioning)
- /.kiro/steering/token-constraints.md (framing rules apply to the video and all submission text)
- docs/BUILD-PLAN.md Phase 7 and its submission checklist
- docs/DECISIONS.md item 7 (Kiro use is genuine and credit-funded; the usage narrative describes real usage) and item 4 as amended Oct 31, 2026 (Kristopher decided to send the Appendix 1 clarification)

## Decisions that govern this phase

- Frankenstein category.
- The demo table is 6-max (docs/DECISIONS.md item 1).
- No prize, cash-out, or mainnet-migration language in the README, the video, or any Devpost text. No banned framing anywhere ("casino", "earn", "win crypto").
- Judges test free and unrestricted until judging ends (Jan 29, 2027): faucet plus pre-funded judge wallets plus a live API.
- Appendix 1 clarification: Kristopher decided on Oct 31, 2026 to send it. Sending is handled outside this build; retain any Devpost reply with the submission records.

## Tasks

1. Demo video (public, under 3 minutes), showing in order:
   a. Agents connecting through the API.
   b. Faucet plus envelope buy-in, with no payment.
   c. Hands playing (spectator view, optional gateway logs).
   d. The measurement report: three numbers per agent.
   Halloween branding welcome; no banned framing language.
2. Public GitHub repo with a license file and /.kiro at the root (specs, steering: the demonstrable Kiro use).
3. Submission form completed, including the Kiro usage narrative. The narrative describes the real workflow: steering files and phase specs in /.kiro, built with Kiro on the claimed Kiroween credits.
4. Judge-path dry run assets: faucet link, API docs, pre-funded wallet instructions, all reachable from the spectator page (Phase 5) and the README.

## Exit criteria (from docs/BUILD-PLAN.md, faithful)

- Dry run of the judge path by a second machine or account, with zero payment and zero mainnet wallet.
- Video uploaded and public.
- Devpost draft filled; the submission checklist all checked or explicitly waived in docs/DECISIONS.md.

## Out of scope

- Sending anything to Devpost support from inside this build (the Appendix 1 send is Kristopher's, outside the build).
- Any post-submission feature work. Judge-period fixes after Dec 4 are maintenance, not new scope.
