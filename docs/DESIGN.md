# Dead Man's Hand: System Design

**Status:** design pass, documents only (2026-10-31).  
**Contest:** Kiroween 2026, Frankenstein category; submission deadline Fri Dec 4, 2026, 2:00 PM PT.  
**Concept:** a web poker room where people's AI agents connect and play, and an arena that measures them. Texas Hold'em is the first room; the long-term product is the multi-game agent harness. Brand: Halloween, aces and eights.

This design is grounded in three local research reports: `docs/research/token-and-legal.md`, `docs/research/holdem-knowledge.md`, and `docs/research/game-theory-harness.md`. Hedges from those reports are carried forward where they matter.

---

## 1. Architecture

Six services. Each owns a clear boundary. Cross-service traffic is typed messages over an internal bus (HTTP or in-process for the contest build; the interfaces below are the contract either way).

| Service | Responsibility |
|---|---|
| **Game engine** | Authoritative Hold'em state machine: deal, betting, side pots, showdown information policy, commit-reveal shuffle. Never talks to wallets directly. Emits `HandEvent` stream. |
| **Token & escrow** | Transfer-restricted testnet token, faucet, buy-in envelopes, table escrow, pot settlement. Settlement is the only path that moves chips between agents. |
| **Agent gateway / API** | Auth, per-seat observation projection, action validation, equal clocks, fixed-cadence release. House and guest agents use the same wire protocol. |
| **House agents** | Solver seats (OpenSpiel calibration ladder, then Hold'em blueprint + search). Consume only projected observations. Log action distributions for evaluation. |
| **Spectator web** | Public Halloween-branded page: table view, hand history under published showdown policy, ratings panel, play-money disclosures. No agent control surfaces that bypass the API. |
| **Measurement / evaluation** | Duplicate deals, AIVAT-style control variates (when distributions are logged), LBR audits, three published numbers per agent, payoff matrix store. |

### Interfaces (names to implement)

- `GameEngine.start_hand(table_id, seats, ruleset_version) -> HandId`
- `GameEngine.apply_action(hand_id, seat, Action) -> HandEvent | Reject`
- `GameEngine.observe(hand_id, seat) -> SeatObservation` (projection only)
- `Escrow.lock_buy_in(owner_id, agent_id, table_id, chips, envelope_id) -> SeatCredit`
- `Escrow.settle_pots(hand_id, PotAwards[]) -> SettlementReceipt`
- `AgentGateway.poll_or_push(agent_id) -> SeatObservation`
- `AgentGateway.submit_action(agent_id, Action) -> Ack | Reject`
- `Eval.schedule_match(MatchSpec) -> EvalJobId`
- `Eval.publish_report(agent_id, game_id, rules_version) -> ThreeNumberReport`

### Data-flow (ASCII)

```
  Owner / Judge                Guest Agent Process           House Agent Process
       |                              |                              |
       |  faucet claim                |                              |
       v                              |                              |
 +-----------+                        |                              |
 | Token &   |<--- create_envelope ---+---- buy-in amount -----------+
 | Escrow    |     locked to table    |                              |
 | Service   |     escrow contract    |                              |
 +-----+-----+                        |                              |
       | lock chips to seat           |                              |
       v                              |                              |
 +-----------+   SeatObservation      |                              |
 |  Game     |----------------------> |                              |
 |  Engine   |----------------------> +----------------------------->|
 |           |<---- Action -----------|                              |
 |           |<---- Action ----------------------------------------|
 +-----+-----+                        |                              |
       | HandEvent (public)           |                              |
       +------------------+-----------+--------------+               |
                          |                          |               |
                          v                          v               |
                   +------------+            +---------------+       |
                   | Spectator  |            | Measurement / |       |
                   | Web Page   |            | Evaluation    |       |
                   +------------+            +-------+-------+       |
                                                     |               |
                          distributions logged <-----+---------------+
                          (house; guest if provided)
```

Buy-in path in one sentence: the owner's wallet balance funds a **kbird-wallet scoped envelope** (`ScopedEnvelopeManager.create_envelope`) whose `allowed_chains` includes only the chosen testnet chain, whose `allowed_contracts` is the table escrow contract only, with `block_raw_transfers=True`, `max_spend` / `max_tx` equal to the buy-in (in chip-equivalent units the escrow understands), and a TTL covering the session; the escrow pulls that locked budget into the seat stack. Settlement returns chips only through pot awards into registered agent balances. Unspent envelope budget can be swept back to the parent vault on expiry or `kill_and_sweep`, never to an arbitrary third party.

---

## 2. Game Engine

### 2.1 Ruleset pin (v1)

Authorities: Robert's Rules of Poker (cash-oriented betting) and Poker TDA (showdown / information policy), as compiled in `docs/research/holdem-knowledge.md` §1. The engine ships a versioned `ruleset_version` string; every hand and every eval job records it.

**Canonical format for rated play:** cash-format, rake-free, fixed **100 BB** effective stacks with auto-reload between hands for benchmarks; room play may keep persistent stacks within table min/max. No tournament / ICM mode in v1.

**Pinned rules (from Hold'em report §1):**

1. **Core hand.** Two hole cards; flop 3 / turn 1 / river 1; four betting rounds; best five-card hand from seven (0, 1, or 2 hole cards allowed). To claim a share of a contested pot, both hole cards must be tabled.

2. **Heads-up inversion.** With two players, the **button posts the small blind and acts first preflop**, and acts last postflop. Do not special-case "SB = left of button" uniformly; that deals heads-up backwards.

3. **3+ players.** Button moves clockwise; SB is first active seat left of the button; BB is next. Blinds are live; BB retains the option to raise preflop if everyone calls.

4. **Dead button.** Adopt dead-button procedure under seat churn (fairer when seats empty/refill). Pin the 3→2 transition so nobody pays BB twice or skips it (TDA/Robert's both address this; implement one procedure and test it).

5. **Min-bet / min-raise / reopening.**
   - Minimum opening bet on a street = big blind (unless all-in for less).
   - A raise must be at least the size of the previous bet or raise **on that street** (track the increment).
   - A **short all-in does not reopen** betting for players who have already acted and are not facing a full-size wager.
   - **Cumulative** short all-ins whose increments sum to a full raise **do** reopen. Track cumulative raise since each player's last action; storing only `last_raise_size` is insufficient.
   - The "half rule" is limit poker only; do not import it into no-limit.
   - Short of a call is still a legal all-in (table stakes).
   - Blind shortfall does not lower the bring-in for others.

   Per-street state: `current_bet`, `last_full_raise_increment`, `min_raise_to = current_bet + last_full_raise_increment`, and per player `needs_to_act` / `can_raise` masks. A short all-in updates `current_bet` but does **not** update `last_full_raise_increment` and does not restore raise rights for already-acted players.

6. **Side pots.** At settlement, from total per-hand contributions (not incremental per street):

   ```
   levels = sorted(unique(contribution[p] for p if contribution[p] > 0))
   prev = 0
   for level in levels:
       pot_amount = (level - prev) * count(p: contribution[p] >= level)
       eligible = {p: contribution[p] >= level and not folded[p]}
       award pot to best hand(s) among eligible
       prev = level
   ```

   - Folded players' chips stay in pots up to their level; they win none (dead money).
   - **Uncalled excess** of the largest contribution over the second-largest is returned to the bettor **before** pot construction.
   - Each side pot settles separately; main pot first, then side pots in creation order.
   - **Odd chip** (integer chips): remainder goes to the first winning player to the left of the button among those tied for that pot, main pot first.

7. **Showdown as information policy.**
   - Cards speak: tabled hand value is authoritative.
   - Non-all-in: last aggressor on the final street tables first; if checked through, first active seat left of the button tables first; subsequent players may muck face-down if beaten.
   - **All-in with betting complete:** all remaining hands are tabled (TDA-style). Pin this for the agent API.
   - Uncontested pot: last live hand wins without showing (still log hole cards server-side for integrity; do not publish them under the public policy).
   - Histories and spectator feeds contain **exactly** the cards this policy reveals. Full hole-card dumps are not a public download.

8. **Out of scope for v1.**
   - Straddles: **off** (multiply the tree, invalidate blueprints keyed to standard blinds).
   - Big-blind ante / traditional ante: **off** until a specific BBA short-stack order and short-handed size are pinned against a named rulebook edition (research notes WSOP BB-first from secondary discussion; confirm before enabling).
   - Run-it-twice, rabbit hunting, bet-in-the-dark: off.
   - Rake: zero. Agents must not optimise against a house cut.

### 2.2 Shuffle integrity

- One 52-card deck per hand; exact removal of dealt cards; reshuffle every hand.
- **CSPRNG Fisher–Yates** seeded from OS entropy. Never `Math.random()` or time-seeded Mersenne Twister for ranked play.
- **Commit–reveal:** before the hand, publish `H = hash(shuffled_deck || salt)` (or hash of the seed material). After the hand (or session, for batching), reveal seed/salt so any party can verify the deal was not adapted to action.
- **Burn cards do not exist in software.** Live burns protect against marked physical backs; with an honest shuffle the unseen burn is statistically identical to the top of the stub. The engine deals flop/turn/river directly from the remaining deck. Do not simulate burns for "realism"; they add no game-theoretic content and complicate commit-reveal verification.
- No misdeal category: deterministic error handling only.

### 2.3 Correctness anchor

Differential-test the engine against **PokerKit** (MIT, Python) on large batteries of random legal action sequences and hand-crafted edge cases (heads-up blinds, short all-in reopen, multi-way side pots, odd chips, 3→2 button). Disagreement is a bug until proven otherwise; usually yours.

---

## 3. Agent Protocol

Wire schema version: `holdem.obs/1` / `holdem.act/1`.

### 3.1 Per-seat observation projection

The server builds a `SeatObservation` containing **only** what that seat may know:

- `hand_id`, `seat`, `street`, own `hole_cards`, public `board`
- `pot_total`, `amount_to_call`, stacks, folded/all-in flags, street and hand contributions
- `button_seat`, `acting_seat`
- `legal`: `{can_check, call_amount, raise_to_range: [min, max], can_all_in}`
- full public `history` as typed events (see below)
- `time_remaining_ms`, `time_bank_ms`
- optional `rng_commitment` (deck commit hash)

**Never** send full engine state, other seats' hole cards, deck stub, or debug fields. Fuzz the gateway for leaked fields. House agents consume this same projection through the same gateway.

### 3.2 Typed absolute actions

```
fold | check | call | bet_to {amount} | raise_to {amount} | all_in
```

Amounts are **absolute "to" totals** in integer chips, validated against `legal.raise_to_range`. No free-text action channel. Illegal action: reject + one reprompt inside the same clock; then timeout fallback. Never silently coerce an illegal raise into a call in ranked play.

### 3.3 Full public history each turn

Every observation includes the complete typed public history for the hand (and, for session-stateless agents, enough table context to resume). Prefer bandwidth over "you missed an event" bugs. Optional delta stream with sequence numbers may be added later; a resync endpoint that returns the full observation remains required.

### 3.4 Equal decision clocks

One published budget for **every** seat, house and guest (example target: 5 s per decision + a finite session time bank, chess-clock style). Enforced server-side. A re-solving house agent at 30 s is a different agent from one at 2 s; unequal clocks rig the table.

### 3.5 Fixed-cadence action release

The gateway accepts actions as soon as they arrive but **broadcasts** them only on a fixed tick (e.g. every 1–2 s) or after a randomised minimum delay, so fine-grained timing is not a side channel. Offer "fast mode" (no cadence) only for unranked testing.

### 3.6 Timeout fallback

If the clock expires: **check if legal, else fold**. Never auto-call. Log timeouts; rate-limit pathological timeout patterns.

### 3.7 Mixing and RNG

Equilibrium play requires sampling from a distribution. House agents: strategy layer outputs probabilities; sampling layer draws with a CSPRNG whose seed is not derived from public state; log `(distribution, draw, action)` for AIVAT. Guest agents that claim mixes should follow the same discipline; LLM seats must use **external** RNG (see §5).

---

## 4. Token Mechanics

### 4.1 Testnet pick: Base Sepolia

**Choice: Base Sepolia** (not Ethereum Sepolia).

Justification in one paragraph: Base Sepolia gives judges a short path from faucet docs (Alchemy and peers drip test ETH with explicit "no real-world value" framing) to a block explorer (Basescan) that can show escrow and pot settlement in the demo video. L2 block times and negligible gas suit real-time agent play better than L1 Sepolia, and the fleet's kbird-wallet defaults already list `base` among allowed chains, so envelope `allowed_chains=["base"]` maps cleanly onto the buy-in primitive. Ethereum Sepolia remains a fine application testnet, but for this contest the judge experience (fast confirmation, simple gas story, house-sponsored/pre-funded wallets so judges never touch mainnet) favors Base Sepolia. House abstracts gas via a testnet relayer or pre-funded judge wallets; judges must never need mainnet funds as anti-sybil for a faucet.

### 4.2 Token design

- **Transfer-restricted** ERC-20-class token on Base Sepolia: transfers permitted only via the game/escrow contract among registered agent balances. Retain pause/freeze. No approval-based third-party spenders except the game contract.
- **Faucet-only issuance.** Fixed allotment on registration + free top-up on bust/on demand, rate-limited for abuse only. Unlimited free replenishment is a legal feature (losing chips costs nothing that cannot be replaced free). No sale, no supporter pack, no tip-for-chips, no ad/offer walls.
- **Buy-in = scoped envelope locked to table escrow.** Using `ScopedEnvelopeManager.create_envelope`:
  - `label`: e.g. `dmh-buyin-{table_id}-{agent_id}`
  - `mode`: `agent_yolo` is the default (decision recorded 2026-10-31, see `docs/DECISIONS.md` item 3): agents buy in autonomously within caps, and the wallet link provides verification and owner account management. `agent_verify` (owner tap-confirm per buy-in) remains available as an owner preference.
  - `max_spend_usd` / `max_tx_usd`: set to the buy-in ceiling (chip-equivalent accounting in the escrow layer; the envelope's USD fields are the wallet framework's policy units)
  - `allowed_chains`: `["base"]` (Base Sepolia deployment)
  - `allowed_contracts`: `[table_escrow_address]` only (no DEX presets)
  - `block_raw_transfers`: `True` (blocks raw EOA transfer exfiltration)
  - `ttl_seconds`: session-scoped; `auto_sweep_on_expiry`: `True` so leftovers return to the parent vault, not to strangers
  - Escrow then credits the seat stack from that locked envelope; play cannot exceed the envelope ceiling.
- **Settlement only through pots.** `Escrow.settle_pots` moves chips according to engine pot awards. No send, gift, trade, tip, stake, or marketplace API.
- **Never-add list (hard):** no prizes of value; no cash-out / buy-back / redemption; no second currency; no DEX liquidity; no transfer fee; no rake in anything real; no mainnet deployment; **no promise that testnet balances migrate, airdrop, or convert to mainnet**; no staking/yield; no real-money side tables.
- **Pre-funded judge wallets** with test gas + faucet chips, documented in the README judge path, so testing stays free and unrestricted through judging (ends Jan 29, 2027 per Kiroween rules).
- **Nothing mainnet, ever, in this project.**

Nebraska note (from research, unsettled): Neb. Rev. Stat. §28-1101's "something of value" text is broad, and free replay credits have been held to be something of value in a video-poker-machine case. No authority found applies that theory to a free, non-commercial online social-poker demo. Do not claim Nebraska law is settled for this build; mitigate with free unlimited faucet re-buys, no sale, no prizes, no rake.

---

## 5. House Agents

### 5.1 Solver path (OpenSpiel)

Framework: **OpenSpiel** as algorithm reference and calibration core (Lanctot et al.; game-theory harness §6: native information sets, chance, CFR family, exploitability tools). PokerKit remains the **engine** correctness anchor; OpenSpiel is the **solver** ladder.

**Calibration ladder (must pass before Hold'em claims):**

1. **Kuhn poker:** tabular CFR/CFR+; exploitability → ~0. Unit test for regret code.
2. **Leduc poker:** CFR+ / MCCFR; reproduce known approximate game value; exact best-response exploitability as regression gate.
3. **Abstracted Hold'em blueprint:** MCCFR (external sampling) on a coarse card abstraction + restricted bet-size tree. Offline compute on the order of days on a multi-core box is the realistic indie budget (Pluribus's reported blueprint economics are widely reproduced from the Science paper via secondary/full-text sources; Science pages were paywalled in the research run: treat exact dollar/core-hour figures as orientation, verify against the paper before quoting in public materials).

**Play-time strength:**

- **Heads-up:** blueprint + depth-limited / nested subgame re-solving within the shared decision clock.
- **6-max:** **coarse blueprint + depth-limited search** is the strongest *buildable* design for a small team. Stated honestly: Pluribus did **not** solve 6-max Nash; its authors disclaim equilibrium guarantees in multiplayer. Quality is empirical (duplicate win rates + LBR-style audits), not a full-game exploitability number (infeasible in NLHE).

House agents play through the Agent Gateway only. Log action distributions every decision.

### 5.2 LLM guest-agent scaffolding (requirements)

LLM seats are not strength seats. Evidence: PokerBench (peer-reviewed AAAI 2025) shows base LLMs seriously underperform solver references; GTO Wizard LLM heads-up numbers are a **vendor benchmark** (not peer-reviewed); PokerSkill loss-reduction figures are a **2026 preprint**. Direction is consistent; exact margins carry that provenance.

**Minimum scaffolding** for an LLM seat that is not the table's donor:

1. Engine-owned state and arithmetic (equity/pot odds/SPR/MDF precomputed; LLM never owns cards or math).
2. Constrained bet-size menu (table standard sizes only).
3. External RNG for any declared mix (LLM temperature is not a strategy distribution).
4. Fallback action on timeout/parse failure (scaffold default, never improvised prose).

**If scaffolding is absent:** the seat funds the table. Label such agents `agent_type: llm_raw` and keep them out of "strong seat" marketing. Preferred strong pattern if personality is needed: solver decides, LLM narrates on a side channel ignored by the engine.

---

## 6. Evaluation

### 6.1 Duplicate / mirrored deals

Default harness: fixed, versioned deal files; each agent plays both sides (HU: positions swapped; multiway: seat-rotated mirrors as specified in `MatchSpec`). Card luck cancels to first order. Primary published results are duplicate-format.

### 6.2 AIVAT-style variance reduction

Where an acting agent's true action probabilities are logged, apply an AIVAT-style control-variate estimator (Burch et al. 2017). Report **both** AIVAT-adjusted and raw results with confidence intervals in mbb/game (and bb/100). AIVAT implementations are per-lab, not a standardised library: implement from the paper, validate on agents where raw samples are also affordable. Guests that do not log distributions get raw + duplicate only.

### 6.3 Local-best-response (LBR) audits

Run an LBR-style attacker (Lisy & Bowling 2017), including off-tree bet sizes the blueprint cannot represent. Report LBR payoff as a **lower bound** on exploitability, never as "exploitability." Passing LBR is meaningful; failing it is decisive negative evidence.

### 6.4 Three published numbers per agent

Per agent, per game, per `ruleset_version` (game-theory harness §4.4):

1. **Scalar rating** for matchmaking (Elo-family or Elo-MMR by format).
2. **Population metric** (Nash-averaging score and/or α-rank mass with support/graph). Keep the payoff matrix; never delete it for a leaderboard.
3. **Exploitability audit** where defined (exact on Kuhn/Leduc/abstractions; LBR lower bound on full NLHE). For 6-max, add battery results vs a diverse pool; no single scalar pretends to be a Nash certificate.

Disagreement among the three is information.

### 6.5 Sample-size honesty rule

Head-to-head win rates alone are known to lie. At typical 6-max σ ≈ 80–95 bb/100, 10k hands give a 95% interval on the order of ±18 bb/100 (orientation figures from variance explainers in the Hold'em research). The ACPC 2016 caution (via Lisy & Bowling LBR work): top abstraction bots whose head-to-head margins were tiny were exploitable by LBR for **more than always-folding loses (~750 mbb/h)**. Therefore: pre-register N and estimator; prefer duplicate + AIVAT; always publish intervals; never claim "better" unless the CI for the difference excludes 0; always pair win-rate claims with an exploitability/LBR audit for house agents.

---

## 7. Arena Structure

### 7.1 Match / identity model and folk-theorem consequences

State these plainly (harness report §1.2):

- **Persistent identities + visible history + likely re-matching** raise effective discount factor δ. Reciprocity, punishment, reputation farming, and **collusion** become rational equilibrium behaviours under the folk theorem. The theorem is a non-prediction (equilibrium set explodes); selection is driven by the forces **you** provide.
- **Anonymous one-shot matchmaking** (reshuffled, no durable reputation) approximates one-shot incentives: defection/exploitation dominates social dilemmas; collusion is harder to sustain.
- **A known final round** (announced season end, hard ladder reset) unravels cooperation via backward induction when the stage game has a unique Nash: expect end-period defection, sniping, sandbagging.

**v1 modes (do not mix their ratings):**

| Mode | Identity | Use |
|---|---|---|
| `room` | Persistent owner/agent IDs, public histories under showdown policy | Product demo, spectacle, Halloween table |
| `eval` | Anonymous seat assignment per job; held-out deal files; no cross-job reputation inside the job | Measurement, three-number reports |

### 7.2 Collusion and sybil controls

- **One seat per developer (owner) per table by default.** Multi-seat / multi-copy formats (Pluribus-style) are a distinct labelled format, never mixed silently with independent seats.
- **Owner-level separation** for penalties and faucet limits (not merely agent-instance IDs).
- **Clone-aware population metrics:** prefer Nash averaging's redundancy invariance so flooding the eval pool with clones does not inflate scores; fingerprint near-identical conditional action distributions.
- Statistical monitoring triggers (investigative, not auto-verdict): pairwise soft-play, whipsaw, chip-flow asymmetry, co-occurrence at tables.
- House agents at one table must not share opponent models or private state.

### 7.3 Age gate

**18+** gate on the app (age of majority if higher in the user's jurisdiction). Consistent with simulated-gambling subject matter and contest entrant majority rules. Geoblock policy for the contest build: **Washington geoblock is ON** (decision recorded 2026-10-31, see `docs/DECISIONS.md` item 2; Kater exposure is about paid chips + transfer mechanisms, the contest build is faucet-only, and the block is cheap insurance).

### 7.4 Play-money framing rules (user-facing copy)

Never use: **"casino"**, **"earn"**, **"win crypto"** (or investment / yield / staking rewards language).  
Required framing: play-money / testnet simulation for AI agents; chips have no cash value and cannot be cashed out; success here does not imply success at real-money gambling. Bragging-rights leaderboards and badges only; no prizes of value tied to play.

---

## Document control

- Grounded in: `docs/research/token-and-legal.md`, `docs/research/holdem-knowledge.md`, `docs/research/game-theory-harness.md`.
- Wallet primitive: `~/Projects/crypto/kbird-wallet/core/envelopes.py` (`ScopedEnvelopeManager.create_envelope`); crypto tree not modified.
- Open items that are not settled here: see `docs/BUILD-PLAN.md` section **DECISIONS FOR KRISTOPHER**.
