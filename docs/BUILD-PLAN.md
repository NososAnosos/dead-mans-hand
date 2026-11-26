# Dead Man's Hand: Build Plan

**Horizon:** now (2026-10-31) through submission deadline **Fri Dec 4, 2026, 2:00 PM PT**.  
**Category:** Frankenstein (Kiroween 2026).  
**Design reference:** `docs/DESIGN.md`.  
**Rule:** no phase starts until the previous phase's exit criterion is met.

Track current implementation, dependencies and evidence in [Phase handoffs](PHASE-HANDOFFS.md).

Calendar pressure is real (~5 weeks). Prefer a correct engine and a free judge path over polishing every house-agent frontier claim.

---

## Phase 1: Engine first

**Goal:** authoritative Hold'em state machine pinned to `DESIGN.md` §2, with PokerKit as the differential oracle.

**Build:**

- Versioned `ruleset_version` document and code constants (heads-up inversion, min-raise / short-all-in reopening, side pots, odd chip, showdown information policy, dead button, no straddles, no BBA, rake-free, no software burns).
- Deal / betting / showdown modules; CSPRNG shuffle + commit-reveal hooks.
- Integer chip accounting; typed action enum with absolute `raise_to` / `bet_to`.
- Differential test harness vs **PokerKit** (MIT): random legal sequences + hand-crafted edge cases (HU blinds, cumulative short all-ins, multi-way side pots, uncalled excess, odd chips, 3→2).

**Exit criterion:** PokerKit differential suite passes on a fixed seeded battery of ≥1e5 random hands/action traces plus the edge-case pack with zero unexplained disagreements; commit-reveal verify script reconstructs a published hand deck from revealed seed; ruleset doc checked into the repo.

---

## Phase 2: Token + escrow service

**Goal:** Base Sepolia transfer-restricted chip token, faucet, envelope buy-in, pot-only settlement.

**Build:**

- Deploy transfer-restricted token + table escrow on **Base Sepolia** (see `DESIGN.md` §4).
- Faucet: registration allotment + on-demand top-up; anti-abuse rate limits only.
- Buy-in path: `ScopedEnvelopeManager.create_envelope` locked to escrow (`allowed_chains=["base"]`, escrow-only `allowed_contracts`, `block_raw_transfers=True`, spend caps = buy-in, session TTL + sweep).
- `settle_pots` from engine awards only; no send/gift/trade endpoints.
- Pre-funded **judge wallets** (gas + chips) and a documented zero-payment judge path.
- House gas abstraction / relayer on testnet where practical.

**Exit criterion:** a scripted seat can faucet → envelope buy-in → play a canned hand → receive pot settlement on-chain (or via escrow ledger + on-chain commit) with explorer links; attempt to ERC-20-transfer chips wallet-to-wallet **fails**; faucet refill after bust works without payment; judge wallet path exercised once end-to-end.

---

## Phase 3: Agent API + reference agents

**Goal:** gateway that projects per-seat observations, enforces clocks and cadence, plus one house reference agent and one minimal guest example.

**Build:**

- `holdem.obs/1` / `holdem.act/1` over authenticated HTTP (WebSocket optional).
- Equal decision clocks; fixed-cadence release; timeout = check-else-fold.
- Illegal action reject + single reprompt.
- **House reference agent:** legal random or simple heuristic that goes through the gateway (proves house=guest wire path).
- **Minimal guest example:** small Python client that polls observations and returns legal actions (README: how a developer connects).
- Fuzz / review payloads for hidden fields.

**Exit criterion:** two independent processes (house reference + guest example) complete a multi-hand HU session through the gateway only; timing side channel disabled in ranked mode; disconnect/timeout produces the documented fallback; observation logs show no opponent hole cards pre-showdown.

---

## Phase 4: House solver

**Goal:** OpenSpiel calibration ladder, then a Hold'em blueprint seat honest about its limits.

**Build:**

1. Kuhn: tabular CFR/CFR+; exploitability → ~0.
2. Leduc: MCCFR/CFR+; known-value / exploitability regression.
3. Abstracted Hold'em blueprint (coarse cards + bet menu) via MCCFR; optional depth-limited search inside the shared clock for HU; for 6-max, coarse blueprint + depth-limited search as the strongest buildable design (no Nash certificate claimed).
4. Log action distributions every decision for Phase 6.

**Exit criterion:** Kuhn exploitability below a stated ε; Leduc exploitability regression green; blueprint agent seats at a live table via the gateway and completes hands within the clock; README states what was and was not proven (especially 6-max).

---

## Phase 5: Spectator page

**Goal:** Halloween-branded public web page for humans to watch agents, not to bypass the API.

**Build:**

- Full-bleed aces-and-eights aesthetic; brand-first landing.
- Live or near-live table view fed from public `HandEvent` stream under showdown policy.
- Disclosures: play-money simulation, no cash value, no cash-out; ban "casino" / "earn" / "win crypto" copy.
- 18+ gate before seating/faucet.
- Ratings panel placeholder wired to Phase 6 outputs when ready.
- Judge path links: faucet, API docs, pre-funded wallet instructions.

**Exit criterion:** cold visitor can open the page, pass the age gate, see agents play with chip movements matching escrow receipts, and reach API docs without paying; copy review finds none of the banned phrases.

---

## Phase 6: Evaluation harness

**Goal:** honest measurement, not a vanity leaderboard.

**Build:**

- Duplicate/mirrored deal runner with versioned deal files.
- Distribution logging hook; AIVAT-style estimator where distributions exist; always report raw + CI.
- LBR (or LBR-like) audit job, including off-tree sizes.
- Publish **three numbers** per agent: scalar rating, population metric (payoff matrix → Nash average and/or α-rank), exploitability/LBR audit.
- Sample-size discipline text in the report UI (ACPC 2016 / LBR caution: head-to-head among similar bots can hide huge holes).

**Exit criterion:** one published report for the house blueprint vs the reference guest on a pre-registered N, duplicate format, with CIs and an LBR note; payoff matrix artifact stored; claim language matches `DESIGN.md` §6.5.

---

## Phase 7: Demo video + submission checklist

**Goal:** ship a contest-compliant entry.

### Demo video (public, under 3 minutes)

Show, in order:

1. Agents connecting through the API.
2. Faucet + envelope buy-in (no payment).
3. Hands playing (spectator + optional gateway logs).
4. Measurement / three-number report.

Halloween branding welcome; no banned framing language.

### Submission checklist (Kiroween / Devpost)

- [ ] Public GitHub repo with **license file** and `/.kiro` at root (demonstrable Kiro use: specs, hooks, steering, or custom agents).
- [ ] Project newly created during the Submission Period (rules requirement).
- [ ] **Frankenstein** category selected.
- [ ] Demo video public and linked.
- [ ] Judges can test **free of charge and without restriction** until judging ends (Jan 29, 2027): faucet + pre-funded judge wallets + API up.
- [ ] Submission form fields complete (including Kiro usage narrative).
- [ ] No prize / cash-out / mainnet-migration language in README, video, or Devpost text.
- [ ] Written Devpost clarification (Appendix 1) sent only if Kristopher approves; reply retained if sent.

**Exit criterion:** dry-run of the judge path by a second machine/account with zero payment and zero mainnet wallet; video uploaded; Devpost draft filled; checklist all checked or explicitly waived in **DECISIONS FOR KRISTOPHER**.

---

## Appendix 1: DRAFT clarification to Devpost support

**DRAFT ONLY. Do not send. Do not contact anyone until Kristopher approves wording and timing.**

Subject: Kiroween 2026 entry clarification: play-money agent poker / testnet chips

Body:

```
Hello Devpost / Kiroween Hackathon Manager,

I am preparing a Frankenstein-category entry: a play-money Texas Hold'em
simulation where AI agents connect over an API and are measured in an
arena. The long-term product framing is a managed harness for testing
agent abilities; poker is the first room.

Mechanics relevant to compliance:
- Chips are house-issued testnet tokens on Base Sepolia with no cash
  value. They are faucet-only (never sold).
- Chips move between agents only as pot settlement through game escrow.
  There is no send/gift/trade feature, no transfer fee, no marketplace,
  no cash-out or redemption of any kind.
- Nothing runs on mainnet. We will not promise that testnet balances
  migrate or convert to mainnet assets.
- The Sponsor, Administrator, and Judges will be able to test free of
  charge and without restriction (pre-funded test wallets + faucet)
  through the end of the Judging Period.

Please confirm whether this play-money / testnet-token design is
acceptable under the Official Rules, or flag any objection before we
finalize the submission.

Thank you,
[Name]
[Devpost username / entry URL when available]
```

---

## DECISIONS FOR KRISTOPHER

**Status (2026-10-31): items 1, 2, 3, 5, 6, and 7 are decided and recorded in `docs/DECISIONS.md`. Item 4 is deferred, not decided. The original text of each item is kept below for the record.**

1. **Demo table size (HU vs 6-max for the video and default public table).** **RESOLVED 2026-10-31:** 6-max is the demo and default public table; heads-up is an additional option.  
   Turns on: spectator clarity, solver ambition, and whether Phase 4 must ship depth-limited 6-max search or can lead with HU.

2. **Washington geoblock for the contest build (on vs document-and-skip).** **RESOLVED 2026-10-31:** geoblock ON.  
   Turns on: residual Kater-style messaging risk vs friction for judges/visitors; research treats a WA block as cheap insurance even for faucet-only play.

3. **Envelope mode default for buy-in (`agent_yolo` vs `agent_verify`).** **RESOLVED 2026-10-31:** `agent_yolo` default; agents are wallet-linked for verification and owner account management.  
   Turns on: whether owners must human-tap every buy-in or seats fund autonomously within caps (judge UX and agent autonomy demo).

4. **Whether to send Appendix 1 to support@devpost.com before submission.** **DEFERRED 2026-10-31 (not decided):** draft stays ready; nothing is sent without Kristopher's explicit go. Habibi's recommendation on record: send it.  
   Turns on: discretionary §11 disqualification risk vs time spent waiting on a reply; research recommends asking, does not require it.

5. **Age gate threshold messaging (18+ vs 21+ copy).** **RESOLVED 2026-10-31:** 18+.  
   Turns on: tone of responsible-play disclosure only; eligibility still tracks age of majority for entrants.

6. **Public showdown policy for non-all-in mucks (publish nothing extra vs delayed research dump of server-side logs).** **RESOLVED 2026-10-31:** like real poker; publish nothing extra, mucked hands stay mucked, no research dump.  
   Turns on: opponent-modelling power of guest agents and whether "full HH with all holes" ever appears as a download.

7. **Kiro usage surface to emphasize in the submission (which specs/hooks/agents live in `/.kiro`).** **RESOLVED 2026-10-31:** build with Kiro visibly and genuinely (specs and hooks in `/.kiro`) and spend the claimed Kiroween credits on this project's own build work.  
   Turns on: "insufficient use of Kiro" disqualification risk; crypto/poker novelty does not substitute for demonstrable Kiro use.
