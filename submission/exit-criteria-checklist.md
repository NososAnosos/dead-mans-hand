# Phase 7 Exit-Criteria Checklist -- Dry Run

Assembled: 2026-12-01 (K4 session).
Source of truth: .kiro/specs/phase-7-demo-submission.md (Exit criteria) and docs/BUILD-PLAN.md Phase 7.

Legend: PASS = criterion met and evidence on hand | FAIL = criterion not met | OPEN = not yet complete, action required

---

## Criterion 1: Dry run of the judge path by a second machine or account, with zero payment and zero mainnet wallet

**Result: PASS**

Evidence:
- docs/JUDGE-DRY-RUN.md contains the full judge-path checklist (sections S, T, F, J, G, M, SP, H, R, C) covering every step from faucet to settlement to measurement report.
- K1 session (docs/KIRO-SESSION-K1.md) executed every target check: lobby HTTP 200, healthz ok, all external faucet URLs resolve, both contracts confirmed deployed via eth_getCode RPC, all four judge wallets verified with live ETH and chip balances, failed-transfer transactions confirmed status 0x0 on-chain, settle transaction confirmed status 0x1 on-chain.
- All judge-path steps are free: no payment, no mainnet wallet. The faucet dispenses free testnet ETH; the chip contract register() costs only Base Sepolia gas (covered by pre-funded wallets); chips are play money with no cash value.
- Pre-funded judge wallets (judge-01 through judge-04) verified live with ETH and chip balances (K1 session).
- docs/JUDGE-PATH.md confirmed complete with sections A-F covering every step.
- Zero mainnet involvement confirmed by contract addresses on chain_id 84532 (Base Sepolia), not chain_id 8453 (Base mainnet).

---

## Criterion 2: Video uploaded and public

**Result: OPEN**

Required beats (from .kiro/specs/phase-7-demo-submission.md task 1):
- a. Agents connecting through the API.
- b. Faucet plus envelope buy-in, with no payment.
- c. Hands playing (spectator view, optional gateway logs).
- d. The measurement report: three numbers per agent.
- Constraint: under 3 minutes. No banned framing language.

Needs: Kristopher to approve the run-of-show, record (or authorize recording of) the demo, and upload it to a public URL. This is Kristopher's action. No code work is queued.

---

## Criterion 3: Devpost draft filled; submission checklist all checked or explicitly waived

**Result: OPEN (three items outstanding)**

Items ready:
- Project name: PASS (Dead Man's Hand)
- Category: PASS (Frankenstein)
- Tagline: PASS
- Description: PASS (play-money framing; live spectator URL filled in)
- Blog post URL: PASS (https://kbird.ai/writing/dead-mans-hand/ -- Kristopher to confirm live before submitting)
- Spectator URL: PASS (https://deadmanshand.pages.dev/, verified live K2)
- Contracts: PASS (both on Base Sepolia, both deployed)
- Judge instructions: PASS (updated with live URL)
- Judge wallet keys (private field): PASS (four wallets in .judge-wallets.env, never in repo)
- Kiro usage narrative: PASS structurally (drafted in submission/kiro-usage-narrative.md, grounded in K0-K3 session record), but OPEN pending Kristopher's approval before pasting
- Framing compliance: PASS (copy lint clean, 33 files, K3 session; build gate wired)
- Transfer restriction evidence: PASS (two failed-transfer txs on-chain, status 0x0, documented in docs/JUDGE-PATH.md section E)
- Age gate: PASS (18+ gate on spectator, documented in docs/JUDGE-PATH.md section D)
- Washington geoblock: PASS (HTTP 451 server-side confirmed K2, edge middleware deployed K2)
- Pre-funded judge wallets: PASS (four wallets, verified K1)

Items OPEN:
- Public repo URL: OPEN -- repo is local-only. Kristopher must push to a public GitHub repo with a LICENSE file and /.kiro at the root.
- Demo video URL: OPEN -- not recorded. Kristopher must record and upload.
- Kiro credits / Didit identity check: OPEN -- Didit identity check still pending, Kristopher's hand alone. The Kiroween participant credits have not yet been issued. The credits are the program's intended funding for this project's Kiro work (per DECISIONS.md item 7); the K0-K4 sessions ran on the account's regular usage allowance.

---

## Open items and what each needs

| Item | What is needed | Whose hand |
| --- | --- | --- |
| Public repo URL | Push repo to GitHub (public), confirm LICENSE file and /.kiro at root, paste URL into Devpost | Kristopher |
| Demo video | Approve run-of-show, record, upload publicly, paste URL into Devpost | Kristopher |
| Kiro credits / Didit | Complete Didit identity verification to unlock Kiroween participant credits | Kristopher (Didit identity check; no code work queued) |
| Kiro usage narrative approval | Review submission/kiro-usage-narrative.md and approve before pasting into Devpost | Kristopher |
| Blog post URL verification | Confirm https://kbird.ai/writing/dead-mans-hand/ is live and publicly accessible | Kristopher |

No open items are assigned to a build queue. All remaining blockers are Kristopher's decisions or actions.

---

## Supporting evidence index

| Evidence | Location |
| --- | --- |
| Judge-path full checklist | docs/JUDGE-DRY-RUN.md |
| Judge-path narrative | docs/JUDGE-PATH.md |
| Judge wallet addresses and tx history | deployments/base-sepolia-judges.json |
| Deployment record | docs/DEPLOYMENT.md |
| Spectator verification (HTTP 200, feed, geoblock) | docs/KIRO-SESSION-K2.md |
| Judge-path target audit (all URLs, all contracts, all wallets) | docs/KIRO-SESSION-K1.md |
| Copy lint clean run (33 files, 0 violations) | docs/KIRO-SESSION-K3.md |
| Copy lint reference fix | docs/KIRO-SESSION-K3-FOLLOWUP.md |
| Constraint summary (K0 orientation) | docs/KIRO-SESSION-K0.md |
| Phase 7 spec | .kiro/specs/phase-7-demo-submission.md |
| Transfer restriction evidence (failed txs on-chain) | docs/JUDGE-PATH.md section E |
| Measurement report (ratings.json) | spectator/ratings.json |
| Measurement report fixture | docs/fixtures/phase-6-eval-report.json |
