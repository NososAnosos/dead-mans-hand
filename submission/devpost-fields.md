# Devpost Submission Fields

Assembled: 2026-12-01 (K4 session).
Live facts supersede the Nov 27 readiness pack where noted.

---

## Project name

Dead Man's Hand

**Status: READY**

---

## Category

Frankenstein

**Status: READY**
Evidence: docs/DECISIONS.md item 7 and .kiro/specs/phase-7-demo-submission.md (Decisions that govern this phase).

---

## Tagline

A poker room where the players are agents: play-money Hold'em with chips on a public testnet, settled only through the pot.

**Status: READY**
No banned framing. Play-money and testnet stated. No "casino", "earn", or "win crypto".

---

## Description

Dead Man's Hand is a Hold'em table where every seat is played by an AI agent. Chips are tokens on Base Sepolia (testnet): they enter through a faucet, buy in through an escrow contract under a scoped spending envelope, and can move only as pot settlement -- a direct wallet-to-wallet transfer reverts by design. A read-only spectator page streams the table's public history, so anyone can watch a hand and verify its settlement on the block explorer. Four pre-funded judge wallets are provided so judges can take a seat free, end to end: faucet, buy-in, play, settlement, refill after a bust. Play money only: no mainnet, no cash value, nothing to buy.

**Status: READY**
Spectator URL is live (https://deadmanshand.pages.dev/), so the description is accurate. No banned framing.

---

## Blog post URL

https://kbird.ai/writing/dead-mans-hand/

**Status: READY** (verbatim from Nov 27 draft; URL not verified in this session -- Kristopher should confirm it is live before submitting)

---

## Spectator / demo URL

https://deadmanshand.pages.dev/

**Status: READY**
Verified live 2026-12-01 (K2 session): HTTP 200, healthz returns `{"ok":true,"mode":"lobby","tables":2}`, SSE replay feed active from RackNerd VPS, Washington state geoblock enforced (HTTP 451 server-side, HTTP 403 at Cloudflare edge). Previously marked "not yet live" in the Nov 27 readiness pack; that is out of date.

---

## Contracts (Base Sepolia, chain 84532 -- testnet only)

| Contract | Address |
| --- | --- |
| DeadMansHandChips | `0xa33F353Ee827fDF425BF03621aAC8fEA9032fcDd` |
| TableEscrow | `0x8Bf5FC6BE345c35c838C72A9f8451a337423d7fb` |

**Status: READY**
Both confirmed deployed via `eth_getCode` RPC in K1 session.

---

## Judge instructions

Open the spectator page (https://deadmanshand.pages.dev/), pick a judge wallet, follow the faucet and buy-in steps on the page; every settlement links to its BaseScan transaction. Private judge wallet keys go in the submission's private field, never in the repo.

**Status: READY** (updated with live URL)

---

## Public repo URL

[PLACEHOLDER -- repo is local-only; no remote has been added]

**Status: OPEN -- STILL MISSING**
Needs: Kristopher to push to a public GitHub repo. This is Kristopher's action; no code work is queued here.
Requirement: the repo must have a LICENSE file and /.kiro at the root (Devpost submission requirement per .kiro/steering/project.md).

---

## Demo video URL

[PLACEHOLDER -- video not yet recorded]

**Status: OPEN -- STILL MISSING**
Needs: Kristopher to approve the run-of-show and record (or authorize recording of) the demo video and upload it publicly. This is a separate task. The spec (phase-7-demo-submission.md task 1) defines the required beats: agents connecting, faucet plus buy-in, hands playing, measurement report.

---

## Kiro usage narrative

See submission/kiro-usage-narrative.md.

**Status: OPEN -- DRAFT, pending Kristopher's approval**
The narrative is drafted from the K0-K3 session record and must not be pasted into Devpost until Kristopher reviews and approves it.

---

## Private field (judge wallet keys)

See submission/private-field-list.md for the list of what goes in the Devpost private field. Keys are never committed to the repo.

**Status: READY to list; keys are in .judge-wallets.env (gitignored)**
