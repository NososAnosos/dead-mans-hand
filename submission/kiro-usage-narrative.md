# How I Used Kiro

DRAFT -- pending Kristopher's approval, do not paste into Devpost.

Assembled: 2026-12-01 (K4 session).
Source: K0-K3 session records (docs/KIRO-SESSION-K0.md through docs/KIRO-SESSION-K3-FOLLOWUP.md). Every claim below maps to a session document. The earlier "How I used Kiro" draft from the Nov 27 readiness pack is superseded and must not be used: it described Kiro working phase by phase through the build, which does not match the actual session record.

---

## The workflow

Dead Man's Hand was built in two stages, and Kiro's role in each is distinct.

**Phases 1-6** were executed by fleet agents (not Kiro sessions). The /.kiro directory -- specs, steering files, and hooks -- governed every decision those agents made: the game engine spec, the token-and-escrow spec, the agent gateway spec, the house solver spec, the spectator web spec, and the evaluation harness spec are all in .kiro/specs/ and were the working build documents throughout. The steering files in .kiro/steering/ (poker-rules.md, token-constraints.md, project.md, standards.md) set the invariants that every phase had to respect. These are real working documents, not decoration: the specs carry exit criteria that gate each phase, and the token constraints are hard law that any agent (or human) working in this repo must follow. Kiro did not execute Phases 1-6; the specs and steering files it governed did.

**Phase 7** (demo and submission) is where Kiro sessions did the work directly.

---

## Session K0 -- Constraint summary (orientation)

The first Kiro session read every steering file and decisions document and produced docs/KIRO-SESSION-K0.md: a cold-start constraint summary covering the chain rule, banned framing phrases, table format, geoblock, buy-in default, showdown policy, and the Kiro usage requirement from DECISIONS.md item 7. No code was written. The session's purpose was to establish that subsequent Kiro sessions would operate under the full constraint set without having to re-derive it each time.

---

## Session K1 -- Judge-path audit and dry-run asset check

K1 executed the Phase 7 judge-path dry run. It made live RPC calls to verify both contracts (chips at 0xa33F353Ee827fDF425BF03621aAC8fEA9032fcDd, escrow at 0x8Bf5FC6BE345c35c838C72A9f8451a337423d7fb) were deployed on Base Sepolia. It checked every external URL in docs/JUDGE-PATH.md (faucet, bridge, BaseScan). It verified all four pre-funded judge wallets had live ETH and chip balances. It confirmed the two failed-transfer transactions on-chain (status 0x0) that prove the chip transfer restriction. It identified four stale items in the documentation and closed them: the README status line, the README spectator URL pointer, the JUDGE-DRY-RUN.md notes section, and a "Left for later" section in SPECTATOR.md that listed public deployment as a future task when it was already live. The session also confirmed that deployments/base-sepolia-judges.json contains addresses only and no private keys.

---

## Session K2 -- Deployment verification

K2 verified the public deployment package. It confirmed the spectator page at https://deadmanshand.pages.dev/ returns HTTP 200 with correct framing ("no cash value" in the meta description). It opened the SSE feed and confirmed mode=replay, 6 seats, network=base-sepolia, receipts enabled. It traced the feed-origin chain from the Cloudflare Pages function through the VPS proxy (models.kbird.ai:8080/dmh-feed) and confirmed the stream was identical at both endpoints. It tested the Washington geoblock server-side (HTTP 451 from the VPS on CF-Region: WA) and verified the edge middleware by code inspection of the deployed Cloudflare Workers function. It also found and corrected one stale date in docs/SPECTATOR.md (deployment date was listed as 2026-11-26; git log confirmed the correct date is 2026-11-27, commit 7c6d437).

---

## Session K3 -- Framing lint consolidation and build gate

K3 addressed a spec requirement from phase-5-spectator-web.md task 7: the banned-phrase lint must fail the build. Two lint scripts existed -- scripts/lint_copy.py (the whole-tree check) and scripts/copy_lint.py (an older narrower check called by the test suite). K3 consolidated them: extended lint_copy.py to also scan web/src/ and web/index.html (which the old script missed), deleted copy_lint.py, updated the test suite to use lint_copy.py directly, and added a prebuild script to web/package.json so npm run build fails if any web source file contains a banned phrase. The session ran the full tree lint (exit code 0; final clean run: 33 files, 73 allowlisted meta-usages) and ran the 9 copy-lint pytest cases to confirm all passed. The session also committed the three prior untracked session docs (K0, K1, K2) in the same commit.

## Session K3 follow-up -- Reference fix

After K3 committed, a tree-wide search found three documentation references still pointing at the deleted scripts/copy_lint.py. The follow-up fixed them in docs/PHASE-HANDOFFS.md (the copy lint description) and docs/JUDGE-DRY-RUN.md (steps SP10 and C1). It also corrected a false claim in PHASE-HANDOFFS.md that the lint checked em-dashes (the deleted script did; the current one does not). The follow-up ran the lint clean (33 files, exit code 0, 73 allowlisted meta-usages) and all 9 copy-lint tests passed. Committed as d462f5a.

---

## What Kiro did not do

Kiro did not build the game engine, the token contracts, the agent gateway, the house solver, the spectator React app, or the evaluation harness. Those are Phases 1-6, executed before these Kiro sessions. The claim for Kiro usage is specifically Phase 7: the steering constraint summary, the judge-path audit and documentation cleanup, the deployment verification, and the lint consolidation and build gate. The /.kiro specs and steering files that governed all phases are present and genuine in the repo: they were written as working documents to be used by any build agent, Kiro or otherwise.

The Kiroween participant credits were intended to fund this project's Kiro work. As of the time this narrative was drafted, no credits had been issued -- the Didit identity check required to unlock them was still pending -- so the K0-K3 sessions ran on the account's regular usage allowance, not on Kiroween credits. Completing the Didit check is Kristopher's step; it does not change what the sessions actually did.

---

## Note on DECISIONS.md item 7

DECISIONS.md item 7 records that "Build with Kiro visibly and genuinely: specs, hooks, and steering live in /.kiro at the repo root, and the Kiroween participant credits [...] get used on this project's own build work. The submission's Kiro usage narrative will describe real usage, because the usage is real." This narrative is that description. A proposed amendment to item 7 was under consideration at the time this narrative was drafted; it has not been applied and is not referenced here.
