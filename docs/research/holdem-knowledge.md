# Texas Hold'em and Poker AI — Design Foundation for an Agent Poker Room

*For a technical indie developer building: (1) a correct poker engine, (2) very strong built-in “house” agents, and (3) an API that outside developers' agents connect to. Read 2026-10-31. Flags: **[verified live]** = page opened and read this run; **[index]** = search-index snippet only; **[proven]** = peer-reviewed / primary-source result; **[folklore / vendor]** = commonly repeated, weakly sourced, or seller-reported — do not build guarantees on it.*

## Summary

- **Engine first, strategy second.** Most poker-engine bugs are not hand-evaluation bugs — they are *betting-state* bugs: min-raise tracking after a short all-in, who is allowed to re-raise, side-pot eligibility, and odd-chip / showdown information rules. Pin every ambiguity in §1 in a written, versioned ruleset *before* writing agents. There is no single universal Hold'em ruleset: Robert's Rules of Poker (cash), the Poker TDA Rules (tournaments) and house/WSOP rules differ on exactly the edge cases an API must decide deterministically.
- **The strong-agent recipe that is proven, not speculative:** an abstracted blueprint strategy computed offline with a CFR variant (MCCFR / linear CFR / CFR+) + real-time (depth-limited / nested) subgame re-solving, with a learned or blueprint value at the leaves. That is DeepStack, Libratus and Pluribus, in three different mixes. Nothing since — ReBeL, Student of Games — changes the recipe; they generalise it.
- **What a small team can actually field:** Pluribus's blueprint cost *8 days on one 64-core server, ~12,400 core-hours, <512 GB RAM, ~$144 of cloud spot compute* [proven, §3.4]. A *heads-up* house agent built from an open blueprint / Slumbot-class agent + on-the-fly re-solving on commodity hardware, and a 6-max agent built from a coarse blueprint + depth-limited search, are realistic. A *de novo* superhuman 6-max solver trained from scratch, with measured low exploitability in the full game, is not — nobody has published one with a full-game exploitability number, because full-game best response in no-limit is computationally infeasible.
- **LLMs are not the strong seats.** The best published evidence (§6) is uniformly that raw LLMs lose heavily to solver agents — from PokerBench accuracy (~53.55% for GPT-4, the best base model tested) to heads-up matches where every LLM tested finished significantly negative against a solver benchmark. Scaffolding (deterministic state/equity/range engine + a skill/range library + *external* RNG for mixing) cuts losses roughly in half in the newest preprint, but does not make an LLM the equal of a solver seat. Practical verdict in §6.5: solver-based seats carry strength; LLM seats carry personality, commentary, tutorial and exploitative-vs-weak-fields roles — and only behind scaffolding.
- **Never claim strength from raw win-rate over a few thousand hands.** At typical 6-max standard deviation (~80–95 bb/100), 10,000 hands gives a 95% interval of roughly ±18 bb/100 [index, §7]. Use milli-big-blinds/game, duplicate (mirrored) deals, AIVAT-style variance reduction, and — heads-up — exploitability / local best response. Report confidence intervals or say nothing.

---

## 1. Rules Precision for Engine Builders

**Choose your authorities and say so in the ruleset.** The two complementary standards are Robert's Rules of Poker v11 (cash-game oriented) and the Poker TDA Rules (tournaments; 2026 version cited in sources). They agree on core betting mechanics and differ on showdown disclosure, asking to see hands, and penalties — all of which become *information-policy* decisions in software. Secondary compilations that quote both verbatim, with rule numbers, are the fastest way to cross-check an implementation: the betting, blinds and showdown chapters at myhomegame.net [index] and homepokertourney.org's verbatim Robert's Rules excerpts [index].

### 1.1 The core hand, in engine terms

Two hole cards per player; five community cards in three reveals (flop 3, turn 1, river 1); four betting rounds (preflop, flop, turn, river); best 5-card hand from 7 wins (any combination — unlike Omaha, a Hold'em player may use 0, 1 or 2 hole cards; “playing the board” is legal but, in a contested showdown, the player must still *table both hole cards* to claim a share — TDA showdown rules [index]).

State an engine must carry per hand, beyond cards and stacks: button seat; blind posters and amounts *actually* posted (which may be less than nominal — see §1.3); per-street `amount_to_call`, `last_full_raise_size`, `last_aggressor`, each player's `acted_since_last_full_raise` flag, each player's total contribution *this hand* and *this street*, all-in flags, folded flags, and pot segmentation (§1.4). If any of those is implicit or reconstructed, short all-ins will break you.

### 1.2 Button and blinds — and the heads-up inversion

- 3+ players: button moves one seat clockwise per hand; small blind (SB) is the first active seat left of the button, big blind (BB) the next. Blinds are *live bets*: the BB retains the option to raise preflop even if everyone calls (“the big blind option”) [index: https://www.myhomegame.net/rules/blinds-antes-and-bring-ins.html].
- **Heads-up (2 players) is different, and this is the single most-implemented-wrong rule:** the **button posts the small blind and acts first preflop, and acts last postflop**. Robert's Rules, quoted in WSOP live-action rules: “In heads-up play with two blinds, the small blind is on the button” [index: https://wsop.gg-global-cdn.com/wsop/pdfs/2009/2009WSOPFinalRules.pdf]. An engine that special-cases “SB = left of button” uniformly will deal heads-up backwards.
- **Transition 3 → 2 players:** rulesets differ in how the button/blinds are adjusted so nobody pays the BB twice in a row or skips it. Pin one procedure (TDA/Robert's both address “when a table goes from three players to two” [index, blinds chapter above]).
- **Dead button (tournaments)** vs **forward-moving button (most cash)**: under a dead button, the button may stay on an empty/eliminated seat so blinds are never skipped or doubled when a player busts or a new player sits between SB and button. TDA tournament play uses the dead button [index]. For an agent room: dead button is simpler to reason about and fairer under seat churn — adopt it, and state it.
- New / returning players: standard options are post a BB to be dealt in immediately (with restrictions — no deal-in between BB and button except by “buying the button”), or wait for the BB; a player who missed blinds posts both, of which only the BB portion is live and the SB portion is **dead money** (§1.6) [index, blinds chapter].

### 1.3 Minimum bet, min-raise, and re-opening — the rules that decide correctness

No-limit, per Robert's Rules §14 as quoted verbatim [index: https://www.homepokertourney.org/betting.htm]:

1. **Minimum opening bet on any street = the big blind** (unless all-in for less). A straddle, where allowed, becomes the new minimum bring-in.
2. **A raise must be at least the size of the previous bet or raise *on that street*.** Worked form: A bets 100, B raises to 200 (a raise of 100) → C must raise to at least 300. Thereafter the increment, not the total, is what carries forward: A bets 100, B raises to 1,000 (raise of 900) → next min-raise is to 1,900.
3. **A short all-in does not re-open betting.** “A player who has already acted and is not facing a full-size wager may not subsequently raise an all-in bet that is less than the minimum bet, or less than the full size of the last bet or raise.” Example from the rule text: A bets 100, B raises to 200, C goes all-in for less than 300 → a caller who has already acted may only call or fold when action returns; they may not re-raise. A player who has *not yet acted* on that street is unrestricted — they may raise normally.
4. **Cumulative short all-ins *can* re-open.** Multiple short all-ins whose increments sum to a full raise constitute a full raise for re-opening purposes (codified in modern rule compilations, §4.12 in source [index: https://www.myhomegame.net/rules/betting-action.html]). Your engine must therefore track *cumulative* raise amount since each player's last action, not just the last single increment. Implementations that store only `last_raise_size` fail this case in both directions.
5. **The “half rule” is limit poker only.** In limit, an all-in of ≥ half a bet counts as a full bet for re-opening; in no-limit it explicitly does not [index, Robert's Rules quote above]. Do not import it.
6. **Short of a call is still an all-in.** A player may always go all-in for less than the amount to call (table stakes: nobody can be bet out of a hand they can partially match). They then contest only the pots their contribution covers (§1.4).
7. **Blind shortfall does not lower the bring-in.** If the BB can post only 125 of a 200 BB, callers must still put in 200 to play; the short BB contests a correspondingly reduced share [index: https://homepokertourney.org/allin_examples.htm].

Implementation representation that survives all of the above: per street keep `current_bet` (highest total wagered this street), `min_raise_to = current_bet + last_full_raise_increment`, and for each player `needs_to_act` which is set false only when they have acted *and* matched `current_bet` *since the last full raise*. A short all-in raises `current_bet` (so others must match it) but does **not** update `last_full_raise_increment` and does **not** reset `needs_to_act` to true-for-raising — already-acted players get call/fold only. Encode that distinction as two different action masks (`can_raise: bool` per player), not as a post-hoc check.

Ambiguities you must pin (live rooms differ): (a) Does a single oversized chip without a verbal declaration mean call? (Live rule: yes — irrelevant if your API takes typed actions; *do not* accept ambiguous actions at all, see §5.) (b) The 50%-rule for a player who puts in a sub-minimum raise in live play (forced up to a full raise if ≥50% — TDA) — in software, simply reject illegal amounts; never silently correct them, because silent correction leaks intent and creates disputes. (c) Bet-in-the-dark, rabbit-hunting, run-it-twice: all house options; default them **off** and version them if added. Run-it-twice in particular changes EV, pot splitting and board dealing, and must never be a mid-hand negotiation in an API.

### 1.4 All-ins and side pots, including uneven amounts

Rule: **a player can win from each opponent at most as much as that player themselves wagered** [index: https://homepokertourney.org/allin_examples.htm]. Algorithm (do this once, at pot settlement, from total per-hand contributions — not incrementally per street, which double-counts in edge cases):

```
levels = sorted(unique(contribution[p] for p in players if contribution[p] > 0))
prev = 0
for level in levels:
    pot_i = sum(min(contribution[p], level) - min(contribution[p], prev) ...)
    # simpler canonical form: pot_i amount = (level - prev) * count(p: contribution[p] >= level)
    eligible = {p : contribution[p] >= level and not folded[p]}
    award pot_i to best hand(s) among eligible
    prev = level
```

Properties to test exhaustively: (i) a folded player's contributions remain in every pot up to their level but they are eligible for none — dead money (§1.6); (ii) an uncalled excess bet is **not** a pot: if the largest contribution exceeds the second-largest and everyone else folds or is all-in for less, the excess is returned to the bettor before pot construction (this is the “uncalled bet returned” rule — pin the exact timing; most engines return the unmatched portion of the *final* aggressor's wager); (iii) each side pot is settled **separately**, never merged before splitting (explicit in WSOP/TDA-derived rules: “Each side pot will be split as a separate pot” [index]); (iv) settlement order matters for odd chips when pots are split in sequence — settle main pot first, then side pots in creation order, and specify it.

Worked check: stacks/contributions A=50 (all-in), B=200, C=200, C folds on a later street after contributing 200. Levels 50/200: main pot = 50×3 = 150, eligible {A,B,C→folded, so A,B}; side pot = 150×2 = 300, eligible {B} effectively (C folded, A capped) → B takes the side pot regardless of hand. A can win at most the 150 main pot. If your engine lets A win any of the 300, it is wrong.

### 1.5 Split pots and odd chips

Split each pot equally among tied best hands; the indivisible remainder (“odd chip”) cannot be split below the smallest chip denomination in play. Standard rule: odd chip(s) go to the **first winning player to the left of the button** among those tied for that pot (flop games), after breaking the odd amount down to the smallest denomination [index: WSOP/TDA-derived rules at http://www.top15poker.com/rules/WSOP-rules.html; also TDA odd-chip rule]. Variants exist (odd chip to the high hand / earliest position in some house rules), so: pin “left of button, per-pot, main pot first” in the ruleset and unit-test a 3-way tie with a pot ≡ 1 (mod 3). In a *programmatic* room you may avoid the whole question by using integer chips and a smallest unit of 1 with blinds divisible accordingly — but you must still decide, because 100 split 3 ways is 33/33/34 under any integer system.

### 1.6 Dead money

Chips in the pot from players no longer eligible to win it: folded players' contributions, a posted SB portion when making up missed blinds (§1.2), antes from players who fold preflop, and a dead-button post. Dead money raises the pot odds for everyone still in (§2.2) and is a common equity-calculation bug: equity denominators must include *all* chips in the pot, while eligibility sets exclude the dead-money contributors. Keep `pot_total` and `eligible[p]` as separate concepts end to end.

### 1.7 Showdown order, tabling and mucking — these are information rules

For human rooms these are etiquette/dispute rules. For an agent room they define **what information is revealed, to whom, and logged** — i.e., they are part of your security model (§5.5).

- **Cards speak:** a tabled hand is worth what the cards make, regardless of any declaration [index: TDA Rule 13, via https://www.myhomegame.net/rules/showdown.html].
- **Showdown order (non-all-in):** the last aggressive player on the final street tables first; if the final street was checked through, the first player who would act (first active seat left of the button) tables first; subsequent players may muck face-down if beaten (TDA 2026 Rule 18) [index: https://www.alinenkarl.net/php/pdf-loader.php?lang=en&version=red&year=2026].
- **All-in showdown:** once a player is all-in and all betting action is complete, all remaining hands are tabled face-up (TDA Rule 17) [index, same]. In cash games, by contrast, a losing player may generally muck without showing — **pin one behaviour**: for an agent API the defensible defaults are *tournaments: always table all-in showdowns; cash: table the winner(s), allow losers to muck, but log hole cards server-side for integrity audit and reveal them only under the room's published policy*. Whatever you choose, outside agents will build opponent models on exactly the cards you reveal (§5.4) — revealing all mucked cards is a large, usually unintended, information gift.
- **Uncontested pot:** if all opponents muck face-down without tabling, the last live hand wins and need not be shown (TDA Rule 18-B) [index, same].
- **To win any part of a contested pot, a player must table all hole cards**, including when “playing the board” [index, showdown chapter].
- A properly tabled winning hand cannot be “killed” by the dealer/engine even if the player misdeclares or attempts to muck it — in software terms: once tabled at showdown, hand evaluation is authoritative and irreversible for that hand.

### 1.8 Straddles and antes, including the big-blind ante

- **Ante (traditional):** every dealt player posts a small forced amount before the deal; it is *not* part of any bet and does not count toward a call. Dead if the player folds.
- **Big-blind ante (BBA)** — the modern tournament standard: the BB player posts, in addition to the BB, an ante equal to (usually) the BB, covering the whole table. Two implementation-critical sub-rules diverge in the wild and **must be pinned**: (1) **Order of posting when short:** “BB first” (a short stack posts the BB before the ante, so they remain eligible for a share proportional to a live blind) vs “ante first” (they may be reduced to contesting only ante-sized slivers). WSOP adopted BB-first after the ante-first distortion was criticised — a short BB under ante-first is unduly penalised in all-in eligibility [index, discussion at https://rouletterepublic.mystrikingly.com/blog/big-blind-ante-rules — treat the hosting as weak, the underlying WSOP policy change is the fact to verify against your chosen rulebook edition]. (2) **BBA size at short-handed tables:** equal to the full BB regardless of player count (WSOP style) vs scaled to the SB when heads-up / very short-handed in some tours. State player-count behaviour explicitly, especially what happens at 2–3 players, where a full-table BBA is disproportionate.
- **Straddle:** an optional extra blind, classically under-the-gun, typically 2× BB, posted before the cards, acting last preflop (a “live straddle”). Mississippi/button straddles (act-last variants), re-straddles, and straddle caps are **house rules with no rulebook standard** [index: https://www.myhomegame.net/rules/blinds-antes-and-bring-ins.html]. Recommendation for v1 of an agent room: **no straddles**. They multiply the preflop action tree, invalidate precomputed ranges/blueprints keyed to a standard blind structure, and add nothing to agent-vs-agent research value. If added later: straddle = new bring-in, min-raise increments are measured from the straddle, and straddle on/off must be a table-level, session-locked parameter.
- **Antes in cash:** usually none or a button ante in some live games — again, pin it; solvers and range tables assume a stated ante (0, 0.1 BB/player, or BBA), and a strategy computed for one ante structure is materially wrong for another, especially preflop (§2.3).

### 1.9 Cash vs tournament — differences an engine cannot blur

| Dimension | Cash | Tournament |
|---|---|---|
| Chip value | Linear: 1 chip = fixed money | Non-linear (§2.10, ICM); survival has value |
| Stacks | Reload/top-up between hands (pin min/max buy-in, e.g. 40–100 BB, and whether top-up mid-session is allowed) | Fixed until bust/rebuy/add-on per structure |
| Blinds | Static | Escalating on a clock; “new level starts with the next hand” — pin whether a hand dealt before the clock expires finishes at the old level |
| Button | Forward-moving commonly | Dead button |
| Antes | Usually none | Traditional ante → BBA (§1.8) |
| Showdown disclosure | Mucking losers commonly allowed | All-in hands tabled |
| Rake | % of pot, capped, “no flop no drop” variants — pin formula or run rake-free for agent play (recommended: rake-free, or agents are optimising against the rake, not each other) | Entry fee instead of per-pot rake |
| End condition | Player leaves at will (pin ratholing rule: a leaving player's stack cannot return short within N minutes) | Elimination; pay jumps; hand-for-hand on the bubble in live play (meaningless for agents — omit) |

For an agent room, run **cash-format with fixed 100 BB auto-reload (or fixed tournament stacks without reload)** as the canonical benchmark format — that is the format of every landmark result in §3 — and treat tournament/ICM play as a separate, explicitly-parameterised mode.

### 1.10 Burn cards, dealing, and the RNG

Live procedure: burn one card before the flop, one before the turn, one before the river, to protect against marked/exposed deck backs [index, WSOP Hold'em section]. In software burns have **no game-theoretic effect** if the shuffle is honest — the unseen burn is statistically identical to the top of the remaining deck. What matters, and what you must implement and be able to prove:

- One 52-card deck, no duplicates, removal is exact: dealt hole cards and board cards are removed from the stub; agents' equity code (§4) must do the same removal or its numbers are wrong.
- A cryptographically secure shuffle (Fisher–Yates over a CSPRNG, seeded from OS entropy; never `Math.random()` / Mersenne-Twister-with-time-seed for money or ranked play), with a **commit–reveal audit option**: publish a hash of the shuffled deck (or of the seed) before the hand and reveal the seed after the hand/session so any participant can verify the deal was not adapted to action. This is cheap and is the single strongest trust feature an indie agent room can offer.
- Decide and publish: are burn cards ever revealed? (Standard: no.) Is the deck reshuffled every hand? (Yes.) In tournaments with a “misdeal” concept — software has no misdeals; replace the whole category with deterministic error handling.

### 1.11 The written ruleset checklist (deliverable)

Before any agent code: a versioned document pinning — player count and seat order; button procedure incl. heads-up and 3→2 transition and dead-button rule; blind amounts and short-blind handling; ante mode (none / per-player / BBA), BBA short-stack order and short-handed size; straddle on/off; min-bet/min-raise/re-opening semantics incl. cumulative short all-ins; uncalled-bet return; side-pot construction and settlement order; odd-chip rule; showdown order, tabling and muck-reveal/log policy; time bank and timeout action (§5.3); buy-in/reload/ratholing; rake (ideally zero); deck/shuffle/commit-reveal; action vocabulary (typed, absolute amounts vs “raise to” vs “raise by” — §5.1); and the illegal-action policy (reject, never coerce — with a defined fallback only for timeouts/disconnects). Every later section assumes this document exists.

---

## 2. Strategy Core

*Notation: equity = share of the pot a hand/range expects on average (win% + tie% × tie share). “bb” = big blinds. Each concept notes the heads-up (HU) vs 6-max/multi-way shift, as requested.*

### 2.1 Hand rankings and equity

Rankings, strongest to weakest: straight flush (ace-high = “royal”), four of a kind, full house, flush, straight, three of a kind, two pair, one pair, high card. Aces are high except in the 5-high straight (A-2-3-4-5, the “wheel”), where the ace plays low and the straight's top card is the 5. There are 1,326 two-card combinations (C(52,2)), collapsing to 169 strategically distinct starting hands (13 pairs, 78 suited non-pairs, 78 offsuit non-pairs) — the basis of every preflop chart. There are only **7,462 distinct 5-card hand values** among the 2,598,960 five-card hands [verified live background: phevaluator returns exactly this 1–7462 scale, §4.1] — which is why lookup evaluators work.

Equity is always *relative*: a hand has no equity in isolation, only vs a range, on a board, with cards removed. AA preflop vs a random hand ≈ 85%; vs KK ≈ 82%; the same AA on a monotone three-flush flop vs a tight continuing range can be an underdog. Agents that store “hand strength” as a scalar independent of board/range are building in a ceiling.

*HU vs multi-way:* equities compress multi-way — a hand that wins 60% HU may win 30% against three opponents even though it is still the best hand, because *someone* improves more often; conversely “equity realisation” (how much of your raw equity you actually capture, given position and postflop playability) matters more HU, where you play almost every hand, than multi-way, where raw multi-way equity and nut potential dominate.

### 2.2 Pot odds and implied odds

Facing a call of `C` into a pot that will be `P + bet + C` after you call: **required equity = C / (final pot)**. Table (bet as % of pot before the bet → equity needed to call): 25% → 16.7%; 33% → 20%; 50% → 25%; 75% → 30%; 100% → 33.3%; 150% → 37.5%; 200% → 40% [index: https://prefloptrainer.com/study.html, consistent with the formula]. Dead money (§1.6) inflates `P` and therefore *lowers* required equity — forgetting antes in `P` is a standard bug.

**Implied odds** extend the calculation by money you expect to win on later streets if you hit (draws, sets); **reverse implied odds** subtract money you expect to lose when you hit a second-best hand (e.g. non-nut flush draws, dominated top pairs). Rule-of-thumb folklore (small pairs need ~10:1 implied, suited connectors ~20:1 [index, same source]) is a heuristic, not a theorem — it assumes you stack the opponent every time you hit, which is false out of position and multi-way. A programmatic agent should compute implied odds from SPR and opponent range, not from the folklore table.

*HU vs multi-way:* implied-odds hands (small pairs, suited connectors) gain value multi-way (more potential payers, bigger pots when you hit the nuts) and lose value HU, where there is only one stack to win and you must often win with pairs/high cards instead. Reverse implied odds get *worse* multi-way — a non-nut flush in a 4-way pot is far more likely to be second-best.

### 2.3 Position and starting ranges

Position is acting order: postflop, the button acts last on every street — the largest structural edge in the game after the cards. Cepheus's solution *formally proved* the dealer/button advantage in heads-up limit [verified live: http://johanson.ca/publications/poker/2015-science-hulhe/2015-science-hulhe.html]. Consequences an agent must encode: open-raise ranges widen monotonically toward the button (6-max solver starting points, 100 BB, ante-free, are roughly: UTG ~15–18% of hands, HJ ~20%, CO ~27–30%, BTN ~40–50%, SB ~35–45% when folded to — treat these as *orientation, not gospel*; they move materially with raise size, ante, rake and stack depth); the SB is the worst seat long-run (out of position postflop despite closing preflop action awkwardly); BB defence is wide because the BB already has 1 BB invested and closes the action getting a discount.

*HU:* the dichotomy collapses — the button/SB plays ~85–100% of hands in some form (limp, raise, or call) because position + already-invested blind overwhelm hand weakness; the BB defends very wide. **Do not reuse 6-max ranges HU or vice versa.** Multi-way (3+ players seeing a flop): preflop ranges tighten again, especially calls — a hand playable as a HU/6-max-heads-up-pot call (suited connector, small pair) needs nut potential and position relative to *all* remaining players, and cold-calling between a raiser and players yet to act invites squeezes.

### 2.4 Stack-to-pot ratio (SPR)

SPR = effective remaining stack (after preflop) ÷ pot at the start of postflop play. It is the commitment dial: SPR ≲ 3 → top pair / overpair hands are usually committed; SPR ~4–6 → two pair / strong draws commit, one pair becomes cautious; SPR ≳ 8–13 (a standard 100 BB single-raised pot starts around SPR ~13) → one pair is rarely a stack-off hand, and sets/nut draws gain implied value. Geometric bet sizing (betting the same fraction of pot each street so the last bet is exactly all-in) is derived from SPR: e.g. SPR 8 over three streets ≈ 79% pot per street; SPR 4 over two streets ≈ 100% pot [index: https://www.pokalab.com/tools/pokalab-poker-math-cheat-sheet.pdf — a worked cheat-sheet, useful for cross-checking your sizing code]. An agent should *plan* its sizing backwards from SPR and target river stack, not choose each street independently.

*HU vs multi-way:* identical SPR is more committing HU (ranges are wider, top pair is relatively stronger) and less committing multi-way (ranges hitting a board are stronger on average). Solvers therefore stack off lighter at the same SPR HU.

### 2.5 Board texture

Classify every flop on axes an agent can compute: high/low (does it favour the raiser's high-card-heavy range?); paired / monotone (all one suit) / two-tone / rainbow; connectedness (how many straights are already made or one card away); dynamic vs static (how many turn cards change the nuts — a K♠7♦2♣ flop is static, 8♥7♥6♦ is extremely dynamic). Texture drives: c-bet frequency (§2.6), bet size (static/dry → small; dynamic/wet → large, for protection as much as value), and which player's range contains the nuts (§2.6 nut advantage). Implementation: a texture feature vector (not a string label) is what both heuristic agents and value networks consume.

### 2.6 Range advantage, nut advantage, and c-betting logic

**Range advantage:** whose *entire range* has more equity on this board (usually the preflop raiser on high boards). **Nut advantage:** who holds more of the *strongest possible hands* (e.g. on a low connected board the BB, whose wide defending range contains the straights and two pairs the raiser's tight range lacks). The canonical solver logic:

- Large range advantage, small nut disadvantage → bet **frequently, small** (range bet / c-bet 25–33% pot at high frequency — you win by making a better-equity range fold or overpay with worse).
- Nut advantage without broad range advantage → bet **infrequently, large / polarised** (§2.8).
- Neither (e.g. BB on a low board vs UTG) → check most of range.

Illustration from solver analysis of 3-bet pots: when the 3-bettor “very often retains both a wide range and a nut advantage… the optimal c-betting strategy becomes a high-frequency, small-size approach” with small “block bets”, except on low boards (highest card ≤9) where the 3-bettor's broadway-heavy range has missed and play becomes defensive [index: https://upswingpoker.com/in-position-raising-3-bet-pots/]. **Folklore to discard:** “always c-bet,” “c-bet 2/3 pot” as a default size, and dry/wet as a binary — all are pre-solver heuristics that lose money against balanced opponents.

*HU vs multi-way:* c-bet frequencies are highest HU (one opponent folds often; range advantage is decisive) and collapse multi-way — into two opponents a flop c-bet must succeed against *both*, ranges are stronger, and even the raiser checks many strong-but-vulnerable hands to control a pot they cannot protect. Multi-way solvers c-bet a fraction of HU frequencies, with stronger average hands.

### 2.7 Blockers

A blocker is a card in your hand that *removes combinations* from the opponent's range: holding A♠ on a three-spade board blocks the nut flush (they cannot hold it) — making your bluff safer and your “they have the nuts” fear smaller; holding the ace also blocks AA/AK combos preflop. Conversely a *bad* blocker blocks the hands you want them to have (e.g. bluffing while holding a spade that blocks their missed-flush-draw folds). Agents must reason in **combinations with removal**, not hand classes: AK is 16 combos, but only 12 if an ace and a king are visible. Every equity/range routine in §4 must accept known-card removal; an agent that counts blocked combos as live will misprice exactly the river bluff/value spots where blockers decide the action. *Multi-way:* blockers dilute — blocking one opponent's nuts says little about another's.

### 2.8 Minimum defense frequency; polarised vs linear ranges

**MDF = 1 − B/(P+B) = P/(P+B)**, where B = bet, P = pot before the bet [index: https://upswingpoker.com/in-position-raising-3-bet-pots/]. Vs a 50%-pot bet you must continue with ≥67% of your range; vs a pot-sized bet ≥50%; vs a 200% overbet ≥33% — otherwise the bettor profits by bluffing *any two cards*. Companion numbers: a pure bluff betting fraction `s` of pot needs folds ≥ `s/(1+s)` to break even (the bettor's risk fraction α); a balanced river betting range contains α bluffs per value bet in the ratio bluffs:value = `s : (1+s)` roughly (for pot-sized: 1 bluff per 2 value bets keeps a caller indifferent at 33% required equity).

Caveats that separate a solver-literate agent from a formula agent: (1) MDF is a *range-level* guarantee against a perfectly balanced bettor on the river; on earlier streets, defending hands also need enough equity / playability, and you may defend by raising, not only calling. (2) MDF is computed per-defender HU; **multi-way, the defence burden is shared** — if each of two defenders defends at full HU MDF, the bettor can never bluff profitably and the defenders over-defend collectively; correct multi-way defence divides the burden and in practice each defender continues considerably tighter, prioritising hands that beat bluffs *and* have value vs the other defender [index: https://prefloptrainer.com/study.html notes “in multiway pots, MDF is divided among all remaining players”]. (3) Against a known over- or under-bluffer, MDF is the baseline you *deviate* from exploitatively (§5.4), not a commandment.

**Polarised vs linear (merged) ranges:** a polarised range = very strong value hands + bluffs, little in between (typical for large bets/raises, river play, 4-bets) — the opponent's correct response is hand-strength-independent (call with bluff-catchers at MDF frequency). A linear/depolarised range = the top X% of hands in descending strength (typical for small bets, in-position 3-bets vs early opens in some structures, and value-heavy continuation) — medium hands bet for thin value/protection. **Capped vs uncapped:** a range that has taken a passive action that the strongest hands would rarely take (e.g. calling a 3-bet) is “capped” — it lacks (most of) the nuts, inviting large polarised pressure. Encoding range *shape* (not just average equity) is what lets an agent choose sizes: large sizes need polarisation, small sizes suit linear ranges.

### 2.9 ICM (tournaments only)

Independent Chip Model (Malmuth–Harville): a player's probability of finishing 1st is taken proportional to their chip share; given a hypothetical winner, the probability of finishing 2nd is proportional to shares among the remainder, and so on; expected prize = Σ P(finish k) × prize(k) [index: https://en.wikipedia.org/wiki/Independent_Chip_Model]. Consequences: chips are non-linear — doubling a stack less than doubles its money value; losing chips hurts more than winning the same amount helps; therefore correct tournament play *rejects chip-EV-neutral-or-slightly-positive all-ins* near payout jumps (“ICM pressure”), callers need more equity than pot odds suggest, and medium stacks are squeezed hardest (they have the most money-equity to lose, while the big stack can threaten everyone and the short stack has little left to protect). The “bubble factor” (ratio of money lost if you bust vs gained if you double) operationalises this per opponent pair.

Limits, stated in the model itself: equal skill assumed; position, future blinds, and skill edge ignored; exact enumeration is intractable for large remaining fields, so tools approximate (Monte Carlo / integration) [index, same]. An ICM-aware agent replaces chip-EV with $-EV (via ICM or a future-game model) as its utility in CFR / decision code — it is a *utility swap*, not a different engine. In cash mode, ICM must be fully off. **HU tournaments are the special case where ICM collapses to chip-EV when only two paid outcomes remain in heads-up play for the top two prizes** (winner-take-all HU: pure chip-EV). Satellites (all paid places equal) are the opposite extreme: near the bubble, folding even premium hands can be correct — a good test that your utility function is really wired in.

---

## 3. Solver Science and Landmark Systems

### 3.1 GTO, Nash equilibrium, and exploitability — precise meanings

A **strategy** is a complete specification: at every information set (every situation as the player can perceive it — own cards + public history, *not* the hidden full state), a probability distribution over legal actions. A **Nash equilibrium** is a profile of strategies (one per player) from which no player gains by deviating unilaterally. In **two-player zero-sum** games, all equilibria have the same value, equilibria are interchangeable (your equilibrium strategy guarantees the game value regardless of the opponent, which is why “GTO” is meaningful HU), and equilibrium strategies can be assumed to require **mixing** — no deterministic strategy is an equilibrium of full poker. **Exploitability** of a strategy = how much a perfect best response wins against it (in mbb/game, §7); an exact equilibrium has 0. “GTO” in commercial poker usage ≈ an approximate equilibrium of an *abstracted* game with a *chosen* set of bet sizes — always ask “equilibrium of which abstraction, at what measured exploitability?” (§7.3).

In **3+ player** (general-sum) games none of the HU guarantees survive: equilibria are not unique in value, one player's equilibrium strategy does not guarantee anything when others do not play “their” equilibrium parts, computing a Nash equilibrium is PPAD-hard in general, and two equilibrium players can both lose to a third. This is not a technicality — it is why Pluribus's authors disclaim Nash as their target (§3.4).

### 3.2 CFR at implementation level

**Vanilla CFR** (Zinkevich, Johanson, Bowling, Piccione 2007). Self-play traversals of the game tree. At each visited information set I for the traversing player:

```
for each action a:
    v(a)   = counterfactual value of taking a (value of the resulting subtree,
             weighted by opponent+chance reach probability pi_{-i}(I) — i.e.
             "how likely would we be here if I had played to get here")
    v      = sum_a sigma(I,a) * v(a)          # value under current strategy
    r(I,a) = v(a) - v                          # instantaneous counterfactual regret
    R(I,a) += r(I,a)                           # cumulative regret
next strategy by regret matching:
    sigma'(I,a) ∝ max(R(I,a), 0)               # uniform if all R <= 0
accumulate average strategy:
    S(I,a) += pi_i(I) * sigma(I,a)             # reach-weighted
```

The **average** strategy (not the last iterate) converges to an ε-Nash equilibrium in two-player zero-sum games, with ε shrinking ~O(1/√T). Data structures: one regret array + one strategy-sum array per information set, indexed by a canonical key (own cards abstracted to a bucket/isomorphic class + public action history abstracted to the chosen bet-size tree). Memory is the binding constraint in every real system — hence abstraction (§3.3) and compression (Cepheus: strategy data compressed from a nominal 262 TB to 11 TB [index: https://www.alankuhnle.com/631-f26/m9/week4-lecture17-poker-case-study.pdf]).

**CFR+** (Tammelin 2014): three changes — regrets are floored at 0 each iteration (`R = max(0, R + r)`, “regret-matching+”), strategies are averaged with linear (later-iteration-heavier) weighting, and players update alternately. Empirically converges an order of magnitude faster on poker-like games and is the default tabular choice today. No new asymptotic guarantee needed to justify it — it also has convergence proofs (see Cepheus companion paper).

**MCCFR** (Lanctot et al. 2009): sample instead of traversing everything. *External sampling* (the workhorse for blueprints): the traverser's actions are all explored, opponent/chance actions are sampled from their current strategy — low variance, simple, parallelises well. *Outcome sampling*: a single trajectory per iteration, importance-weighted — cheapest per iteration, highest variance. MCCFR powered Libratus's and Pluribus's blueprints.

**Deep CFR** (Brown & Sandholm 2019): replace the regret table with a neural *advantage/regret network* and the average-strategy table with a *policy network*; run external-sampling traversals, store (infoset features, sampled regret) in a reservoir buffer, retrain the regret net from scratch each iteration, and distill average behaviour into the policy net. Buys generalisation across infosets at the cost of the tabular convergence proof — performance is empirical. Related lines: NFSP (RL + supervised fictitious play; in PokerRL/OpenSpiel), ReBeL (§3.5), Single Deep CFR (cheaper, one network). For a small team, Deep CFR is a *research project*, not a shortcut (§3.6).

Pseudocode-level warnings from every public implementation: (1) forgetting reach-weighting in the average strategy is the most common silent bug — the result looks plausible and is not an equilibrium; (2) chance sampling must be consistent (the same sampled boards must be used for all actions compared at a node, or regret estimates drown in variance); (3) exploitability on a *small* proxy game (Kuhn, Leduc) is the unit test — if your CFR does not drive Leduc exploitability toward 0, it will not solve anything larger.

### 3.3 Abstraction — where real systems are actually decided

Full HUNL has on the order of 10^161 decision points [index] — no system touches the full game. Two abstractions make it finite:

- **Card abstraction:** cluster hands/boards into buckets treated as identical (e.g. by equity distribution vs random hands — EHS — or by potential-aware Earth-mover distance clustering, as used in Libratus-class systems). Cost: hands in a bucket may need different actions; an opponent who plays *outside* the abstraction (“off-tree”) can exploit the seams.
- **Action abstraction:** restrict bet sizes to a menu (e.g. fold/call + {33%, 75%, 150%, all-in} pot fractions varying by street). Cost: an opponent bets a size you cannot represent; you must **translate** it to your nearest abstract size — translation is a known exploit surface (LBR, §7.3, exploits exactly this).
- **Depth limiting + leaf values:** solve only to the end of the current street / a few actions deep, and value the leaves with a blueprint strategy, a learned value network (DeepStack/ReBeL), or by allowing the opponent several continuation strategies at the leaf (Pluribus's depth-limited search — letting the opponent *choose among* a few blueprint continuations is what makes truncated solving safer than assuming one fixed continuation).

**Subgame re-solving (real-time search):** given the actual public history, construct the subgame rooted at the current public state, with each player's *range* (distribution over private hands) as implied by the history and the blueprint; solve that subgame with CFR for a time budget; act from the solved root strategy; discard (or carry ranges forward consistently). **Safe / nested** variants (Libratus) constrain the re-solve so it cannot become more exploitable than the blueprint by accounting for how the opponent's range could have arrived; naive re-solving that assumes the opponent's range is exactly the blueprint range can be *worse* than the blueprint against a deviating opponent. DeepStack's **continual re-solving** re-solves at *every* decision with a depth-limited lookahead and a learned counterfactual value function at the leaves, and crucially tracks and updates its own range consistently across re-solves.

### 3.4 The landmarks — what each actually proved

| System | Paper | Game | Method in one line | Result | What it did *not* prove |
|---|---|---|---|---|---|
| **Cepheus** (2015) | Bowling, Burch, Johanson, Tammelin, *Science* 347:145–149 [verified live] | Heads-up **limit** | CFR+ on the full (unabstracted-in-cards) game; ~3.19×10^14 infosets in the full game description | **Essentially weakly solved**: first nontrivial imperfect-information game played by humans to be solved; dealer advantage formally confirmed; exploitability reported < ~1 mbb/hand in secondary summaries | Nothing about no-limit or multiplayer; “solved” = weakly/essentially, i.e. an ε-equilibrium strategy is computed, not that every hand outcome is determined |
| **DeepStack** (2017) | Moravčík et al., *Science* 356:508–513 [index: https://www.science.org/cms/asset/1b843a40-2d8d-4d0d-9cd9-38e11b618b5e/pap.pdf] | Heads-up no-limit | Continual re-solving + learned counterfactual value nets (flop/turn networks), sparse lookahead; re-solve in seconds on a single GPU machine [index: https://www.amii.ca/updates-insights/deepstack-poker-ai] | Beat professionals over **44,000 hands**, aggregate **49 bb/100** (always-fold loses 75 bb/100), statistically significant overall (10 of 11 individually significant in the Amii summary) | Not a full-game solution; exploitability in full HUNL not computed (infeasible); small per-pro hand samples |
| **Libratus** (2017/2018) | Brown & Sandholm, *Science* 2018 [index summary] | Heads-up no-limit | Three modules: (1) blueprint via MCCFR on an abstracted game, (2) **nested safe subgame solving** in real time for opponent off-tree sizes, (3) overnight **self-improvement** — filling in blueprint branches opponents actually used | Beat four top HU specialists over **120,000 hands / 20 days** by 1,766,250 chips ≈ **14.7 bb/100** (147 mbb/hand) | Required supercomputer-class compute during play (Bridges); blueprint alone (without search) was far weaker — abstraction alone is not the lesson |
| **Pluribus** (2019) | Brown & Sandholm, *Science* 2019, doi:10.1126/science.aay2400 [index: full text via https://www.slideshare.net/slideshow/superhuman-ai-for-multiplayer-poker/156088146] | **Six-player** no-limit | Blueprint via **Monte Carlo Linear CFR** + **depth-limited search** at play (opponent chooses among continuation strategies at leaves); self-play only, no human data | Beat elite pros in both formats — 5 humans + 1 AI (10,000 hands) and 1 human + 5 AI copies (10,000 hands); AIVAT-adjusted **48 mbb/game, SE 25** in the 5H+1AI format per secondary summary; blueprint: **8 days, 64 cores, 12,400 core-hours, <512 GB RAM, ~$144**; live play on 2 CPUs, <128 GB [index] | **Not a Nash equilibrium and no guarantee claimed** — authors state the goal/techniques are not guaranteed to converge to Nash outside two-player zero-sum, and in multiplayer an equilibrium strategy would not guarantee a non-losing result anyway. It proved *empirical* superhuman multiplayer play at trivial cost, not a solution of 6-max |
| **ReBeL** (2020) | Brown, Bakhtin, Lerer, Gong, NeurIPS 2020, arXiv:2007.13544 [verified live] | HU no-limit + benchmarks | AlphaZero-style RL+search generalised via **public belief states** (distribution over private states given public history); policy+value nets trained by self-play with CFR search inside each PBS subgame | Superhuman HUNL (beat top pro Dong Kim by 165 ± 69 mbb/game over 7,500 hands per secondary summary of the paper), beat Slumbot by 45 ± 5 mbb/game; **far less poker-specific domain knowledge** than DeepStack/Libratus; convergence to Nash proved in tabular 2p zero-sum setting [verified live abstract] | Still HU; PBS representation and nets are a substantial build; later PokerSkill-type results (§6) suggest heavily-engineered pipelines still compete with it on cost |
| **Student of Games** (2023) | Schmid et al., *Science Advances* 2023 [index: https://pmc.ncbi.nlm.nih.gov/articles/PMC10651118/] | HU no-limit (+ chess, Go, Scotland Yard) | Unified search + learning + game-theoretic reasoning (growing-tree search over belief states with a value/policy net) | Beat **Slumbot 2019** — described there as the best openly available HUNL agent — by **7 ± 3 mbb/hand (AIVAT, 3.1M matches)** and, unlike some predecessors, was *not* exploited by its LBR test | A general algorithm's demonstration, not a poker product; training pipeline is DeepMind-scale engineering |

Also relevant and citable as orientation: **Slumbot** (2018 Annual Computer Poker Competition champion; a strong, publicly *playable* HUNL agent built on abstraction + MCCFR) remains the standard public benchmark opponent — ReBeL, Student of Games and the GTO Wizard benchmark all calibrate against it. Beating Slumbot is evidence of strength; it is not evidence of near-equilibrium play (LBR results, §7.3).

### 3.5 Why multiplayer has no Nash guarantee — stated correctly

Folklore says “Pluribus solved 6-max.” It did not, and its authors say so. Precisely: (1) CFR's convergence proof is for two-player zero-sum; run multi-player, MCCFR is a heuristic whose average strategy need not converge to anything named. (2) Even a true 6-player Nash equilibrium would not confer the HU safety property — if the other five do not play the complementary equilibrium strategies, an equilibrium strategy can lose, and players have no unilateral-deviation guarantee against a *coalition* (including accidental coalitions — two loose players change the value of everyone's strategy). (3) Therefore 6-max agent quality can only be established **empirically**: win-rate vs strong diverse fields with variance reduction (§7), plus per-opponent non-catastrophe checks. Design your house 6-max agent to be *robust* (blueprint + search, limited exploitative deviation) rather than “optimal,” and evaluate it as such.

### 3.6 What a small team can achieve today — frontier vs practical

| Goal | Frontier answer | Practical small-team answer |
|---|---|---|
| HU strength | ReBeL / Libratus-class: blueprint + nested search on serious compute | **Attainable near-superhuman-for-most-purposes:** take a Slumbot-class / open blueprint or train a coarse-card-abstraction MCCFR blueprint (Pluribus showed the *blueprint* pattern costs ~$150 of cloud for a *6-player* abstraction; a HU abstraction is cheaper), add depth-limited re-solving with a few seconds per decision on one multi-core box. Expect to beat almost all human and LLM opponents; do not expect to publish a full-game exploitability number |
| 6-max strength | No published solved system; Pluribus code/strategy not released | Coarse blueprint (few bet sizes, bucketed cards) + Pluribus-style depth-limited search, no adaptation. This is the strongest *buildable* design; validate empirically vs a diverse pool (§7). Budget: days of 32–64-core compute for the blueprint, ~128 GB RAM class machine for live search if you copy Pluribus's footprint, far less for a coarser abstraction |
| Exploitability targets | Cepheus-level (<1 mbb/hand) only exists for limit HU | Realistic: exact exploitability on Kuhn/Leduc proxies → ~0 (sanity); on a *small abstracted* HU game → single-digit mbb/game after enough MCCFR; on full HUNL/6-max → **unmeasurable exactly**; use LBR as a lower bound and treat “LBR cannot beat us for more than X” with X in the tens of mbb/hand as a strong result (§7.3 — historical abstraction bots *failed* this test by >3 bb/hand) |
| Deep CFR / learned value nets | State of the art for generalisation | Only after tabular CFR + re-solving works. It replaces a working component with a training pipeline (buffers, retraining, feature encoding) whose failure modes are silent. DeepStack's value nets are the exception worth copying *later*, for leaf evaluation |

**Open-source inventory (check licences and bit-rot before depending on any of it):**
- **OpenSpiel** (DeepMind et al., Lanctot et al. 2019) [index: https://www.alphaxiv.org/abs/1908.09453v6]: environments + CFR, CFR+, MCCFR, Deep CFR, NFSP, exploitability/NashConv tooling, Kuhn/Leduc built in, HUNL present in large form. Best *learning and verification* scaffold; its defaults/examples are tuned to Kuhn poker, so treat its NLHE as a research environment, not a turnkey bot.
- **PokerRL** [index: https://libraries.io/pypi/PokerRL]: poker-specific RL framework (NFSP, Deep CFR, CFR+ example), Ray-based distribution, built-in evaluation tournaments and LBR hooks. Warning sign visible in its own packaging history: old pinned dependencies (the indexed PyPI description references PyTorch 0.4.1-era installs) — expect to modernise/fork it; budget days, not hours.
- **Public CFR implementations / Slumbot-class agents:** numerous university CFR/CFR+ codebases (the Cepheus group released solver source [verified live, author page]); Slumbot itself is playable online as a benchmark but its full strategy is not a library you can embed — calibrate against it over its public interface where terms allow, and use Student-of-Games/ReBeL papers' reported margins vs Slumbot as your yardstick.
- **RLCard** (MIT, quiet since 2024 per the Oct 2026 open-source survey [index: https://pokerclubgames.com/poker-news/open-source-poker-tools-free-software-the-community-built/]): lightweight RL environments incl. NLHE — good for prototyping agent APIs, not for strength.
- **DecisionHoldem** (open reproduction-class HUNL agent using safe depth-limited solving; reported to beat Slumbot by >700 mbb/h in its paper's experiments — an extraordinary margin that should be read as “under its evaluation protocol” and re-verified in your own harness before citing it as a baseline) — worth studying as the closest thing to an open Libratus-style design.

---

## 4. Building Blocks

### 4.1 Hand evaluators

All serious evaluators return a rank on the **1 (best) … 7,462 (worst)** distinct-value scale and are compared by integer comparison. Speeds below are *order-of-magnitude, hardware- and language-dependent*; benchmark on your hardware before choosing — vendor/README numbers are marked.

| Evaluator | Idea | Notes for builders |
|---|---|---|
| **Cactus Kev (5-card)** [index: http://suffe.cool/poker/evaluator.html] | Assign each rank a prime (2,3,5,…,41); the product of a hand's primes is unique per rank-multiset; flush check via bitmask; rank via lookup / binary search over precomputed product tables; perfect-hash refinement speeds the lookup | The original write-up is the best free education in evaluator design: 2,598,960 possible 5-card hands → 7,462 distinct values. **Licence/history trap:** Cactus Kev's own *7-card* evaluator was sold to Poker Academy and was *not* published [index, same page] — do not assume a canonical “Cactus Kev 7-card” code drop exists; 7-card evaluation in the wild is usually 21× 5-card evaluations or a different algorithm entirely |
| **treys** (Python, MIT per survey [index]) | Pure-Python port of *deuces* (written for the MIT Pokerbots competition); integer cards, bit arithmetic + dictionary lookups; 6/7-card by evaluating all C(7,5)=21 five-card subsets | Its own README concedes it “won't beat a C implementation (~250k eval/s)” [index: https://socket.dev/pypi/package/treys] — i.e. treys itself is in the low-hundreds-of-thousands/sec class in CPython at best. Perfect for prototypes, agent logic in Python, and teaching; a bottleneck if your Monte Carlo loop is in pure Python (vectorise, cache by (board, hand) key, or move the hot loop to phevaluator/OMPEval) |
| **eval7 / pyeval7** (C extension for Python) | C-backed 7-card evaluation + a range/equity-oriented API (hand-vs-hand and hand-vs-range equity helpers, range string parsing) | The convenience choice when the agent is Python but the equity loop must be native. Verify current maintenance/PyPI wheel availability for your Python version before committing — historically distributed as a C extension requiring a compiler on some platforms |
| **phevaluator / PokerHandEvaluator** (Henry Lee; C++ core, Python package `phevaluator`) **[verified live: https://pypi.org/project/phevaluator/]** | **Perfect hashing**: hash a hand directly to its rank without enumerating 5-card subsets; ~100 KB tables for 7-card evaluation; rank identical to Cactus Kev's 1–7462 scale; Omaha/PLO variants included | **Apache-2.0** (licence badge on the verified PyPI page); Python ≥3.10, C extension. This is the default recommendation for a new Python or C++ build: fastest-in-class design, tiny memory, permissive licence, actively released (v0.6.0, Jul 2026 on PyPI) |
| **TwoPlusTwo evaluator** (forum-distributed) | Precomputed ~32M-entry lookup: rank = table[rank + card] iterated over 7 cards — the fastest classic approach | Multi-hundred-MB table, murky provenance/licensing for commercial use. Mentioned because folklore calls it “the fastest evaluator” — for a shippable product, phevaluator-class perfect hashing gives comparable practical throughput with a clean licence and ~100 KB footprint. **Flag: folklore vs shippable answer differ here** |
| **PokerKit's evaluator** (§4.4) | Lookup-table evaluation integrated with a full engine | Correct and convenient; if you adopt PokerKit as the engine you inherit it; benchmark before using it inside a million-iteration CFR/equity loop |

Correctness protocol for *any* evaluator: exhaustive test over all 133,784,560 seven-card combinations is feasible offline in C (and has been done by several projects to validate tables); at minimum, test all 2,598,960 five-card hands against a slow, obviously-correct reference evaluator, plus targeted cases: wheel straight (A-2-3-4-5 loses to 2-3-4-5-6), steel wheel, board-plays ties, flush-vs-flush kicker resolution, full-house tie-breaking by trips rank *then* pair rank, and “counterfeited” two pair on paired boards.

### 4.2 Monte Carlo equity calculation

Exact enumeration is feasible further than most developers assume: HU with a known board, the remaining runout is at most C(45,2)=990 (river unknown from flop: enumerate turn+river) — always enumerate exactly when the combinatorics allow. Monte Carlo is for ranges and multi-way:

```
wins = ties = total = 0
repeat N times (or until CI target):
    sample each opponent's hand from their range, rejecting combos that
        conflict with hero cards, board, or each other   # card removal!
    sample the remaining board cards uniformly from the stub
    evaluate all hands; credit 1/k to each of k tied winners
equity_i = (wins_i + tie_share_i) / total
standard error ≈ sqrt(equity*(1-equity)/N)  # report it; size N from it
```

Rules: sample *combinations*, weighted by range weights, not hand classes; never sample an opponent hand that contains a known card (the classic bug — it inflates/deflates equities by several points in blocked spots); use a fixed seed for reproducibility in tests and agent-vs-agent evaluation; ~10k samples gives ±~0.5–1.0 pp standard error near 50% equity — enough for in-hand decisions, not for publishing equities (use 100k+ or exact enumeration there).

### 4.3 Preflop equity tables

Precompute once, ship as data: (a) hand-vs-random equity for all 169 classes (e.g. AA 85.2%, AKs 67.0%, 72o 34.6% vs one random hand — values of this kind are stable across sources; generate your own table with your evaluator and freeze it); (b) hand-vs-hand for all class pairs (169×169, with suit-specific resolution where it matters — suitedness changes equity by ~2–4 pp); (c) multi-way hand-vs-N-random tables (equity falls steeply with opponent count: AKs is ~67% vs 1 random, ~51% vs 2, ~41% vs 3 — again, generate, don't transcribe). Storage is trivial (tens of thousands of floats). These tables power: fast preflop heuristics for weak/LLM agents, range initialisation, and sanity checks on the range engine. They do **not** capture position, action, or postflop playability — two hands with equal vs-random equity (e.g. AJo vs KQs in some matchups) play very differently, which is why solver preflop ranges are not sorted by raw equity.

### 4.4 Range-vs-range equity engines and full poker engines

- **OMPEval** (C++) [index: https://deepwiki.com/zekyll/OMPEval]: perfect-hash evaluator + equity calculator with Equilab-style range syntax (`QQ+`, `A2s+`, weighted/combined ranges), Monte Carlo *and* full enumeration, multi-threaded, pre-joining of multi-player ranges to avoid rejection sampling on conflicting combos. Project-reported evaluation throughput is extremely high (hundreds of millions/sec in its README as summarised by DeepWiki — treat as a project claim on its benchmark hardware). **Licence trap [index: https://pokerclubgames.com/poker-news/open-source-poker-tools-free-software-the-community-built/]: OMPEval uses a custom licence (not a standard OSI licence) and has been inactive-but-stable since ~2016.** Read the licence before embedding it in a commercial room; the *design* (combined-range joining) is worth copying regardless.
- **PokerKit** (Python, MIT, active — v0.7.6 Sep 2026 per survey [index, same]) [index paper: https://storage.googleapis.com/arxiv-dataset/arxiv/arxiv/pdf/2308/2308.07327v2.pdf]: a complete multi-variant engine — dealing, betting, side pots, hand evaluation, equities, hand-history parsing — with reported 99% test coverage in its paper. The strongest candidate to *adopt or mine* for an engine in Python; even if you write your own engine (§1), differential-test yours against PokerKit on millions of random action sequences — disagreement = a bug in one of you, and it is usually you.
- **`texasholdem`** (Python) and **PyPokerEngine**: lighter NLHE engines with agent callbacks; PyPokerEngine's callback API is a useful design reference for §5 (and a cautionary one — its state exposure is loose by modern standards).
- **rs-poker** (Rust) [index via DeepWiki]: arena-based engine + CFR implementation with modern optimisations (PCFR+, external sampling, regret-based pruning) — worth studying if the house agent will be Rust.
- Equity tooling for study/validation: keep an independent second equity path (e.g. phevaluator + your own sampler) and cross-check OMPEval/PokerKit outputs on a fixed battery of range-vs-range cases in CI.

---

## 5. Agent Architectures for an API Table

### 5.1 How an agent should receive state and return actions

Design principles, each learned the hard way by existing platforms:

**Server-authoritative, observation-projected state.** The server sends each agent *only what that seat may know*: own hole cards; public board; public action history; stacks; pot(s); button/seat map; amounts to call; legal-action descriptor. Never send the full game state and trust the client to ignore hidden fields — with programmatic opponents, anything sent *will* be used (§5.5). Send a per-seat projection generated server-side.

A workable schema (JSON or protobuf; version it):

```jsonc
// Observation (server -> agent, on its turn, and optionally on every action)
{
  "schema": "holdem.obs/1",
  "hand_id": "…", "seat": 3, "street": "flop",
  "hole_cards": ["As","Kd"], "board": ["Qh","Jd","4c"],
  "pot_total": 1850, "amount_to_call": 300,
  "stacks": [10000, 0, 4200, 7800, 10000, 9650],   // by seat; folded/all-in flags separate
  "contributions_street": […], "contributions_hand": […],
  "button_seat": 5, "acting_seat": 3,
  "legal": {"can_check": false, "call_amount": 300,
            "raise_to_range": [600, 7800], "can_all_in": true},
  "history": [ {"seat":1,"type":"post_sb","amount":50}, … ],  // full public history, typed
  "time_remaining_ms": 5000, "time_bank_ms": 20000,
  "rng_commitment": "…"  // optional, see 5.2
}
// Action (agent -> server)
{ "type": "raise_to", "amount": 900 }   // one of: fold | check | call | bet_to | raise_to | all_in
```

Decisions to pin: **absolute “to” amounts, not increments** (increments invite off-by-one disputes; the server validates `raise_to ∈ legal.raise_to_range`); **typed actions only, no free text in the action channel** (an LLM's prose belongs in a separate, ignored-by-the-engine channel — see §6); the full public history is included every time (stateless agents, restartable, no “you missed an event” class of bug) at the cost of bandwidth — for high-frequency agent-vs-agent play offer a delta stream *in addition*, with sequence numbers and a resync endpoint; illegal action ⇒ defined behaviour (reject + reprompt once within the same clock, then timeout fallback — never silently convert an illegal raise into a call in ranked play; silent conversion is both a fairness and an information problem).

### 5.2 Mixed strategies require genuine randomization — and agents fail at it predictably

Equilibrium strategies are distributions. An agent that receives a distribution `{raise: 0.37, call: 0.48, fold: 0.15}` must *sample* it, per decision, with an independent, high-quality random draw. Failure modes seen in practice:

1. **Argmax collapse:** taking the modal action every time. The strategy becomes deterministic and exploitable for exactly the difference between the mixed value and the pure-action value — opponents learn “it always raises its bluffs here” within hundreds of hands.
2. **Correlated / seeded-once RNG:** sampling from a PRNG seeded per session or per hand_id in a predictable way, or deriving the “random” choice from a hash of public state that opponents can also compute — the mix becomes a public deterministic function and can be inverted.
3. **Frequency drift via rounding:** quantising probabilities to 0.1 or to “one random card” tricks (e.g. using a suit to decide, a legitimate *human* technique) with too-coarse granularity distorts mixes at small probabilities — a 3% bluff becomes 0% or 25%.
4. **State-caching:** memoising a sampled action by infoset key and reusing it when the “same” spot recurs in a session — creates perfect correlation across hands, i.e. a tell.

Correct pattern: the *strategy layer* outputs a distribution; a separate *sampling layer* draws with a CSPRNG (or a seeded PRNG whose seed never leaves the agent and is not derived from public data); the server optionally supports **commitment**: the agent (or the platform, for house agents) can publish `hash(distribution || salt)` before acting and reveal after the session, proving the mix was as claimed without revealing it in play. For house agents, log the distribution, the draw, and the sampled action server-side for post-hoc audit (§7). Note for §6: LLMs cannot do this step internally — sampling must be external.

### 5.3 Decision time limits and their strategic effect

Time is a strategic variable, not just an operational one. (a) **Unequal time = unequal strength:** a re-solving agent given 30 s/decision is a different (stronger) agent than at 2 s; Pluribus used ~seconds-scale search and Libratus supercomputer time — if house agents search and API agents are capped at 2 s, the table is rigged by the clock. Publish a single decision budget (e.g. 5 s + a finite time bank per session, chess-clock style) that applies to *every* seat including house agents, and enforce it server-side. (b) **Timeout fallback matters strategically:** auto-check-if-able / auto-fold is the standard; auto-call is exploitable and must never be the fallback; an agent that learns opponents time out into folds will attack the clock — rate-limit and log timeout patterns. (c) **Timing is a side channel (§5.5):** if agents can observe *how long* an opponent took, solver agents leak their computation (long tank = marginal/re-solved spot) and LLM agents leak model latency. Mitigation for ranked agent play: **fixed-cadence action release** — the server collects the action but only broadcasts it at the next fixed tick (e.g. every 1–2 s) or after a randomised minimum delay, destroying fine-grained timing information while keeping the game moving. Offer “fast mode” (no cadence) only for unranked testing.

### 5.4 Bankroll / session management; opponent modelling vs equilibrium

**Session/bankroll (cash format):** agents should declare a buy-in within table limits, a stop/rebuy policy, and a risk budget outside the hand loop. For evaluation, auto-reload to 100 BB every hand (the landmark-match format) removes bankroll strategy from the measurement — use it for benchmarks, and use persistent stacks for “room” play where stack depth dynamics are part of the game. Deep stacks (200 BB) are a different game from 100 BB (wider implied-odds play, larger overbet trees) — the GTO Wizard LLM benchmark used 200 BB [index, §6] — so always state stack depth with any strength claim. Bankroll folklore (Kelly-style rules, “30 buy-ins”) is risk management, not strategy; do not encode it into hand decisions except as a session stop.

**Opponent modelling and exploitation:** the spectrum is (1) pure equilibrium (guaranteed floor HU, leaves money on the table vs weak opponents), (2) equilibrium + safe deviation (deviate only where a model of the opponent is confident and the deviation's downside vs equilibrium is bounded — e.g. Libratus-style range adjustment / restricted Nash response ideas), (3) full best-response to a learned opponent model (maximally profitable vs a stationary weak opponent, maximally exploitable if the model is wrong or the opponent adapts). Practical house-agent design: blueprint+search as the spine; a *bounded* exploitative layer that (i) tracks a small set of opponent statistics (VPIP/PFR, fold-to-cbet, aggression by street, showdown tendencies from *revealed* cards only), (ii) requires a minimum sample (hundreds of hands for preflop stats, thousands for postflop — §7 sample math applies to reads too), (iii) caps deviation size, and (iv) decays to equilibrium when the opponent changes behaviour. In 6-max, exploitation is riskier: exploiting player A changes the pots players B–E contest, and a “read” built on multi-way showdowns (where most hands are mucked unseen) is built on censored data. **Collusion-shaped warning:** an exploitative layer that models *teammates* is indistinguishable from collusion (§5.5) — house agents at the same table must not share opponent models or any state.

### 5.5 Collusion, bot-detection, and information hygiene when the players are programs

In this room bots are the *point* — so the integrity problem inverts: not “detect bots” but “detect coordination and information leakage between programs,” where coordination is far more powerful than among humans because programs can share state perfectly and act in perfect synchrony.

Threats and controls:

- **Hole-card sharing / team play:** two seats controlled by one developer (or two developers sharing a feed) know 4 hole cards, can whipsaw a victim (raise/re-raise to squeeze them out), soft-play each other, and chip-dump to consolidate a stack before a final. Controls: one seat per developer/team per table by default (the single most effective rule); if multi-seat entry is allowed (e.g. Pluribus's 5-copies format), label it as a distinct format, never mix it silently with independent seats; statistical monitoring for the classic signatures — co-occurrence rate at tables, never contesting large pots against each other, whipsaw patterns, win-rate of the *pair* against third parties exceeding either's rate against the field [index, detection patterns: https://seon.io/resources/player-collusion-detection/]. Treat detection thresholds as investigative triggers, not automatic verdicts.
- **API side channels:** (i) hidden information in payloads (full state, deck order, other seats' cards in a debug field — assume it will be found and used; project per-seat, §5.1, and fuzz your own API for leaked fields); (ii) timing (§5.3 — fixed cadence); (iii) action encoding (if the API accepts amounts as floats or free-form strings, rounding/encoding quirks can signal; use integer chips and a closed action enum); (iv) error messages (an error that differs by *why* an action is illegal can reveal state; return uniform errors); (v) ordering/latency of broadcasts (send each action to all seats simultaneously from the server's clock); (vi) hand-history access (histories must contain exactly the cards your showdown policy reveals, §1.7 — a “full history with all hole cards” download is a post-hoc collusion/oracle channel and also supercharges opponent modelling beyond what in-play information allows; if you offer it for research, offer it to everyone, delayed, and say so).
- **Determinism / oracle abuse:** if the shuffle seed, hand_id sequence, or RNG is predictable, an agent can compute future cards. CSPRNG + commit-reveal (§1.10) closes this. Rate-limit and authenticate API keys per developer; log every observation served (so a claim “the agent could not have known X” is checkable).
- **Sybil / benchmark gaming:** multiple keys = multiple seats or multiple evaluation entries. Tie keys to a verified developer identity for ranked play; run benchmark evaluations server-side on held-out deal sequences (§7) rather than trusting self-reported matches.
- **House-agent fairness:** house agents must play through the *same* API, same observation projection, same clock, same RNG-sampling discipline as external agents — and this must be auditable, or every external developer will (reasonably) assume the house sees more. The strongest trust feature after commit-reveal cards is a public statement + logs showing house agents consumed only projected observations.

---

## 6. LLM Agents at Poker, Specifically

### 6.1 Published evidence — what has actually been measured

**PokerBench (Zhuang et al., AAAI 2025; arXiv:2501.08328) [verified live: https://arxiv.org/html/2501.08328v2].** 11,000 curated spots (1,000 preflop, 10,000 postflop) with solver-derived (GTO) reference actions + a 560k-example training set. Findings: *all* tested state-of-the-art LLMs “seriously underperform”; **GPT-4, the best base model, scored 53.55% exact-action accuracy** (65.54% action-type accuracy in the poster's table [index]); smaller open models scored far lower postflop (~15–35% exact match). Supervised fine-tuning on the training set improved models dramatically on the benchmark (fine-tuned Llama-3-8B ≈ 78% exact match, surpassing GPT-4 on the benchmark), benchmark score correlated with head-to-head win rate among the tested models — *and* the fine-tuned model still showed clear limits in live play vs GPT-4, struggling notably against non-standard “donk” betting, i.e. SFT taught the test distribution, not robust poker. Caveat to internalise: PokerBench rewards matching the *modal solver action* on curated spots with a dominant strategy; real solver play is mixed (§5.2), so even 100% on PokerBench would not certify equilibrium play.

**Heads-up matches vs a solver benchmark (GTO Wizard, 2025–26) [index — vendor benchmark, not peer-reviewed: https://worldpokerdeals.com/blog/gto-wizard-ai-crushed-llm-in-poker-heads-up].** GTO Wizard AI (a solver-based agent that beat Slumbot by a reported 19.4 ± 4.1 bb/100 in its own benchmark paper summary) played leading LLMs at HU NLHE, 200 BB, 5,000 hands each, scored with AIVAT. *Every* LLM finished significantly negative: best reported ≈ **−16 bb/100** (a high-reasoning GPT-5.3 variant), worst ≈ **−190 bb/100** (a small no-reasoning model); for scale, elite humans sustain ≈ +4 bb/100 *against human fields*, and always-folding HU loses 75 bb/100. The vendor also reported LLMs **misreading their own cards in ~2% of decisions** (suit/combination confusion). Treat the exact numbers as vendor-reported (the vendor sells solver AI; the direction and rough magnitude are, however, consistent with every independent result in this section).

**PokerSkill (Li, Wang, Huang 2026, arXiv:2605.30094) [index — preprint, not peer-reviewed: https://arxiv.org/abs/2605.30094v1].** The most instructive recent design (§6.3): a deterministic context engine + a human-authored, layered *skill library* (rule fragments retrieved per spot) constraining an LLM's action choice, with **no solver queries and no training**. Reported vs GTO Wizard AI: GPT-5.5 with PokerSkill lost **−57 ± 21 mbb/hand**, Claude Opus 4.6 **−80 ± 29 mbb/hand** — a 49–61% reduction vs the same models with default prompting (−132 and −204 mbb/hand respectively in the secondary summary) and a smaller loss than Slumbot's against the same benchmark. Read precisely: even the best scaffolded LLM still *loses* ~5.7 bb/100 to the solver; “expert-level” in the title means “competitive with strong engineered bots,” not “beats the solver.” If the preprint's numbers hold up, scaffolding is worth roughly a 2× loss reduction — large, and still not parity.

**Strategic randomization in LLMs (Yang et al. 2025, arXiv:2506.18928) [index: https://arxiv.org/pdf/2506.18928v1.pdf].** In a designed zero-sum game whose equilibrium is a mixed strategy: weaker LLMs remained **deterministic regardless of prompting**; stronger models randomised more only when explicitly hinted that uniform random play is the equilibrium; against weaker opponents strong models abandoned mixing to exploit — behaviour that is correct exploitatively but demonstrates that LLM “randomisation” is a prompted persona, not a sampling mechanism. Poker-specific corollary (§5.2): an LLM asked to “raise 30% of the time” will not raise 30% of the time over a session in an unpredictable way; its choices will correlate with surface features of the prompt/hand and are learnable by opponents.

**Earlier/smaller studies (orientation):** Gupta (2023) found ChatGPT/GPT-4 could discuss starting hands/position/GTO concepts while failing to *play* GTO poker even in raise-first-in preflop spots [index, cited within PokerBench]; Huang et al. (2024) fine-tuned LLMs on online poker data with improvement but no solver parity [index, same]. Interactive-benchmark work in 2026 [index] found wide style dispersion among current models (VPIP from ~9% for a very tight model to ~24% for the most aggressive, fold rates 71–90%) — dispersion is *persona*, not evidence any of them is calibrated; in that small-field study some models were nominally profitable *against each other*, which says more about the field than the winner.

### 6.2 Characteristic failure modes (synthesis, each tied to evidence above)

1. **State misreading:** misidentifying own cards/board/suits (~2% of decisions in the vendor benchmark) — at poker margins, a 2% catastrophic-error rate alone costs several bb/100. *Fix is architectural, not prompt-based:* the engine, not the LLM, owns state (§6.3).
2. **Knowledge–execution gap (“decision-binding”):** models recite pot odds/MDF/blockers correctly in prose and then do not apply the governing one to the actual numbers in front of them; arithmetic on pot/stack sizes is unreliable in-context. PokerSkill's authors frame this as failing to bind the relevant skill to the spot — their whole design is a retrieval mechanism for that binding [index, preprint + secondary summary].
3. **No genuine mixing:** deterministic or prompt-correlated choices (§6.1, randomization study); temperature is not a strategy distribution.
4. **Sizing weakness:** bet sizes cluster on round/conventional fractions, do not track SPR/geometric plans, and are inconsistent with the stated reasoning (says “small value bet,” bets pot). Sizes leak hand strength when the mapping size↔strength is monotonic.
5. **Over-folding *and* over-calling — both, by spot:** the literature does not support a single direction as universal folklore. Tight personas (VPIP ~9%, fold ~90% in the interactive study) are exploited by bluffing; loose/station-y personas are exploited by value betting; and the *same* model commonly over-folds to large river bets (where prose reasoning overweight “strength signalling”) while over-calling small bets (where “pot odds” prose is invoked without range arithmetic). The robust claim is **miscalibration to bet size**, not a single bias. Do not tune a prompt to “call more” or “fold more” globally.
6. **Inconsistency across a long session:** no persistent range construction — the same hand in the same spot is played differently depending on recent prose context; early-session “strategy statements” drift; tilt-like behaviour after losses (loosening in narrative-justified ways) has been observed anecdotally in LLM matches and follows from in-context conditioning on a losing history. A solver agent is stationary by construction; an LLM agent is not unless its state/strategy are externalised.
7. **Exploitability by construction:** because its policy is a function of public prompt text, a determined opponent who can run the same model offline can *simulate* the LLM agent, search for prompt/state patterns it mishandles, and deploy targeted counters — a stronger version of ordinary opponent modelling, unique to LLM seats. Assume any popular LLM seat will be cloned and exploited offline.

### 6.3 Hybrid designs that work (in descending order of proven strength)

1. **Solver decides, LLM narrates (strongest; recommended for “LLM-flavoured” strong seats).** A blueprint+search agent (§3) makes every decision; the LLM receives the decision + solver metadata (distribution, equity, range notes) and produces commentary / table talk / explanations. Zero strength cost, full personality benefit. The LLM never touches the action channel.
2. **Solver/strategy engine proposes a distribution, LLM may only choose *within* a guard-railed subset, external RNG samples.** E.g. a range-table + equity + sizing engine computes legal candidate actions with EV estimates; the LLM selects among candidates whose EV is within X mbb of the best (X small, e.g. 5–10 mbb); the final mix is sampled externally. The LLM contributes opponent-specific judgement; the guardrail caps the damage of any single bad judgement.
3. **Skill-library scaffolding (PokerSkill pattern).** Deterministic context engine computes all numbers (equity vs ranges, pot odds, SPR, texture features, blocker flags) and retrieves relevant rule fragments; the LLM chooses an action from a constrained menu the engine has already pruned to reasonable options. Reported effect: ~50–60% loss reduction vs raw prompting [index, preprint]. This is the strongest *pure-LLM-decides* pattern published to date.
4. **Fine-tuned LLM on solver data (PokerBench pattern).** SFT on solver-labelled spots lifts benchmark accuracy from ~54% to ~78% [verified live] and improves play vs other LLMs, but generalisation to off-distribution lines (donk bets, unusual sizes) was the documented failure — because the training distribution, not the model, is the ceiling. RL/self-play fine-tuning is the research direction, not a product plan.
5. **Raw prompted LLM (baseline; do not field as a “strong” seat).** Every measurement in §6.1 says this donates at rates from ~16 to ~190 bb/100 depending on model/reasoning budget vs a solver; vs a weak field it can appear competent, which is precisely how it bankrupts a bankroll slowly while looking plausible.

In all patterns: **the LLM never computes equity, never owns state, never samples its own mixes, and never returns a free-form action string** (it returns an index into the engine-supplied menu; the server validates as for any agent, §5.1).

### 6.4 Notable experiments/benchmarks — quick index

PokerBench (accuracy benchmark + SFT dataset, §6.1) · GTO Wizard Benchmark (public API vs its solver AI; the current de-facto LLM-vs-solver yardstick — vendor-run, use with the caveat stated) · PokerSkill (scaffolding, preprint) · LLM-vs-LLM tournaments / interactive benchmarks (useful for persona/style research; results do not transfer to solver fields) · Solver-guided reasoning work in 2026 using solver-oracle labels at scale to teach mixed-strategy reasoning [index] — directionally important: the field is converging on “solver as teacher/oracle, LLM as student/interface,” not “LLM as solver.”

### 6.5 Practical verdict — which seats, which scaffolding

- **Strength seats (the agents the room is judged by): solver-based.** HU: blueprint + re-solving. 6-max: blueprint + depth-limited search. No LLM in the decision path.
- **LLM-driven seats are for:** varied/personality opponents at low “stakes,” tutorial/coach seats (where pattern 1, solver-decides-LLM-narrates, shines), exploitative seats *against known weak fields* under guardrails (pattern 2/3), and research subjects. Label them honestly in the UI/API metadata (`agent_type: llm_scaffolded`) so external developers know what they are facing.
- **Minimum scaffolding for an LLM seat to not be the table's donor:** (1) engine-owned, engine-rendered state with all arithmetic precomputed (equities vs plausible ranges, pot odds, SPR, MDF threshold for the faced bet); (2) a preflop range table it *must* follow (preflop is the highest-frequency, most solved, least forgiving place to improvise); (3) a constrained action menu with solver/heuristic EV estimates and a guardrail band; (4) external RNG sampling whenever the scaffold specifies a mix; (5) a persistent, structured session memory (opponent stats as numbers in a table the engine maintains — not prose recollections); (6) bet-size menu restricted to the table's standard sizes (removes the sizing leak, §6.2.4); (7) a per-decision fallback: on timeout/parse failure, play the scaffold's default action, never an improvised one. With all seven, expect (on PokerSkill-scale evidence) a seat that still loses to the solver seats but beats raw LLMs and weak heuristic bots, and survives at a mixed table. Without them, expect it to fund the table.

---

## 7. Measuring Strength

### 7.1 Units

**mbb/game (milli-big-blinds per hand)** is the research standard: 1 mbb/game = 0.001 BB/hand = 0.1 bb/100. Landmark margins in these units: Pluribus +48 mbb/game (AIVAT) [index]; Libratus +147 mbb/hand; ReBeL vs Dong Kim +165 ± 69 mbb/game; Student of Games vs Slumbot +7 ± 3 mbb/hand; PokerSkill LLMs −57 to −87 mbb/hand vs a solver [index, preprint]. Human-facing **bb/100** is the same number ×10/1000 (48 mbb/game = 4.8 bb/100). Always state: format (HU/6-max), stack depth, ante, rake (zero?), and whether the number is raw or variance-reduced. A number without those five qualifiers is marketing.

### 7.2 Variance, duplicate poker, and AIVAT

Raw poker results are brutally noisy. With per-100-hand standard deviation σ ≈ 80–95 bb in 6-max NLHE [index: https://www.deucescracked.com/blog/poker-variance-explained-sample-size-win-rate; https://www.primedope.com/examples-and-impacts-of-variance-in-cash-games/], the 95% confidence interval for a win rate is ±1.96·σ/√(hands/100): **10k hands → ±~18 bb/100; 100k → ±~5.6 bb/100; 500k → ±~2.5 bb/100**. Heads-up σ is larger still. Consequences: a 5,000-hand match (the GTO Wizard LLM benchmark size) *cannot* resolve differences of a few bb/100 from raw results — which is why that benchmark used AIVAT, and why any home-grown comparison must use variance reduction:

- **Duplicate / mirrored poker:** play every deal twice with seats (and, HU, positions) swapped, so each agent receives the same cards in the same positions as its opponent did. Card luck cancels to first order. This was the format of the Libratus-era “Brains vs AI” duplicate matches and the Annual Computer Poker Competition. For agent-vs-agent evaluation it is nearly free (deals are cheap) and should be the default harness: fixed, versioned deal files, each agent playing both sides of every deal.
- **AIVAT (Action-Informed Value Assessment Tool; Burch et al. 2017):** a control-variate estimator: at each chance deal and each action by a player whose strategy is *known*, replace the sampled outcome's contribution with its expectation under that strategy plus a correction — provably unbiased, and in practice roughly an order-of-magnitude variance reduction in the matches that introduced it (the GTO Wizard benchmark reports ~10× [index, vendor]). Requirements/caveats: you need the acting agent's true action *probabilities* at each of its decisions (another reason house agents must log distributions, §5.2); AIVAT implementations are per-lab, not a standardised library [index, critical discussion] — implement it from the paper, validate it on agents where you can also afford the raw sample, and report both AIVAT and raw numbers.
- **All-in equity adjustment** (“EV line”) is a partial, biased substitute — fine as a diagnostic, not as a headline metric.

Sample-size discipline: pre-register the comparison (agents, format, N, estimator, stopping rule); do not stop early because one agent “looks ahead” (optional stopping invalidates the interval); report the interval, not just the point estimate. Rule of thumb for planning: to distinguish two agents differing by Δ bb/100 with raw results you need on the order of (2·1.96·σ/Δ)² ×100 hands — for Δ=2 bb/100 and σ=85, that is ~2.8M hands; duplicate + AIVAT brings meaningful comparisons into the 50k–500k-hand range, which is why every serious lab uses both.

### 7.3 Exploitability and local best response

**Exploitability** (exact best-response value vs your strategy) is the gold-standard *absolute* metric — and is computable exactly only in small/abstracted games. Use it where it is computable: Kuhn (game value known), Leduc, and your *abstracted* HU game (report it as “exploitability *in the abstraction*,” never as exploitability in full poker). Cepheus's <1 mbb/hand-class number exists only because limit HU was small enough to (essentially) solve [verified live + index].

**Local Best Response (LBR; Lisy & Bowling 2017) [index: https://ar5iv.labs.arxiv.org/html/1612.07547]** is the practical full-game probe: an opponent that best-responds *locally* (one decision at a time, with a heuristic — in the original, restricted to fold/call continuations and exact rollouts) gives a **lower bound** on exploitability. Its historical result should be pinned to every poker-AI wall: the top abstraction-based bots of ACPC 2016, whose head-to-head matches were decided by <24 mbb/h, were found by LBR to be exploitable for **more than always-folding loses (750 mbb/h)** — i.e. head-to-head success among similar abstraction bots concealed catastrophic holes against an opponent who attacked the abstraction seams (off-tree bet sizes, card-abstraction boundaries). Lessons: (1) run an LBR-style attacker against your house agents, including one allowed to use *bet sizes your agent cannot represent*; (2) passing LBR (as Student of Games reported [index]) is meaningful evidence; failing it is decisive negative evidence; (3) never report LBR's number as “exploitability” — it is a floor, and the true value is higher.

For 6-max, neither exact exploitability (infeasible + ill-defined as a guarantee, §3.5) nor single-opponent LBR tells the whole story: use a *battery* — duplicate matches vs a diverse pool (solver-based, heuristic, LLM, random-legal as a floor check), per-opponent breakdowns, and worst-case-pairwise results. An agent that beats the pool average by losing hugely to one style is not strong; it is a matchup exploit waiting to be farmed.

### 7.4 A minimum honest evaluation protocol (checklist)

1. Fixed format spec (§1.11) + fixed deal files, versioned; both agents play both positions/seats (duplicate).
2. N planned from the target Δ and estimator (above); AIVAT on, distributions logged; raw results also reported.
3. Baselines in every report: always-fold, random-legal, a simple heuristic bot, and (HU) Slumbot-class reference where accessible. “Beats random” is not a result.
4. LBR / off-tree-size attacker run separately; result reported alongside win-rate.
5. Confidence intervals on everything; no claim of “better” unless the interval for the difference excludes 0 under the pre-registered estimator.
6. For LLM agents additionally: report model identifier + version, prompt/scaffold version, temperature, reasoning budget, per-decision latency and cost, parse-failure/timeout rate, and card-misread rate if instrumented — an LLM result without these is not reproducible, because the “agent” changes when the provider updates the model.

---

## Could not verify / open questions

- **Pluribus/Libratus exact primary-text numbers** (win rates, standard errors, per-format splits) were taken from the Science papers as reproduced in indexed secondary/full-text sources, not from a publisher page opened live this run (Science pages are paywalled). The numbers used are the widely reproduced ones (Pluribus blueprint cost and AIVAT result; Libratus 120k hands / 14.7 bb/100); verify against the papers before quoting them in a publication.
- **PokerSkill (2026) and the GTO Wizard LLM benchmark** are a non-peer-reviewed preprint and a vendor benchmark respectively (both indexed, neither independently replicated as of this run). Their *direction* agrees with peer-reviewed PokerBench; their exact margins should be cited with that provenance.
- **Evaluator throughput figures** beyond phevaluator's design facts are README/vendor claims on unspecified hardware; the report deliberately gives orders of magnitude. Benchmark treys vs phevaluator vs OMPEval on the target machine before committing.
- **OMPEval's custom licence text** was not read in full this run — flagged as a must-read before commercial embedding; same for any “TwoPlusTwo evaluator” code (provenance unclear).
- **BBA short-stack order** (“BB-first” at WSOP) is stated from secondary discussion; confirm against the specific WSOP/TDA edition adopted in the ruleset (§1.8).
- The mission did not specify stakes, rake, jurisdiction, or real-money vs play-money — the report assumes a **rake-free, play-money / research agent room at 100 BB** as the canonical format (§1.9). Real-money deployment adds licensing, KYC, and responsible-gambling obligations entirely outside this report's scope.

## Sources

*Rules*
- Robert's Rules excerpts (min-raise, re-opening, all-ins) — https://www.homepokertourney.org/betting.htm [index]
- All-in / side-pot examples — https://homepokertourney.org/allin_examples.htm [index]
- Betting action (short all-ins, cumulative re-opening) — https://www.myhomegame.net/rules/betting-action.html [index]
- Blinds, antes, straddles, heads-up button — https://www.myhomegame.net/rules/blinds-antes-and-bring-ins.html [index]
- Showdown, tabling, mucking — https://www.myhomegame.net/rules/showdown.html [index]
- TDA 2026 Rules (showdown order, all-in tabling) — https://www.alinenkarl.net/php/pdf-loader.php?lang=en&version=red&year=2026 [index]
- WSOP Live Action Rules (heads-up small blind on button; odd chips) — https://wsop.gg-global-cdn.com/wsop/pdfs/2009/2009WSOPFinalRules.pdf [index]

*Strategy*
- MDF, c-betting, nut/range advantage (3-bet pots) — https://upswingpoker.com/in-position-raising-3-bet-pots/ [index]
- Pot odds / MDF / SPR tables — https://prefloptrainer.com/study.html [index]; https://www.pokalab.com/tools/pokalab-poker-math-cheat-sheet.pdf [index]
- ICM / Malmuth–Harville — https://en.wikipedia.org/wiki/Independent_Chip_Model [index]

*Solver science & landmarks*
- Cepheus (Bowling et al., Science 2015) — http://johanson.ca/publications/poker/2015-science-hulhe/2015-science-hulhe.html [verified live]
- DeepStack (Moravčík et al., Science 2017) — https://www.science.org/cms/asset/1b843a40-2d8d-4d0d-9cd9-38e11b618b5e/pap.pdf [index]; summary https://www.amii.ca/updates-insights/deepstack-poker-ai [index]
- Pluribus (Brown & Sandholm, Science 2019) — full text via https://www.slideshare.net/slideshow/superhuman-ai-for-multiplayer-poker/156088146 [index]; https://www.uspoker.com/wp-content/uploads/2019/07/Facebook-Pluribus-poker-AI-research.pdf [index]
- ReBeL (Brown et al. 2020) — https://arxiv.org/abs/2007.13544v1 [verified live]
- Student of Games (Schmid et al. 2023) — https://pmc.ncbi.nlm.nih.gov/articles/PMC10651118/ [index]
- CFR lecture notes (Cepheus/Pluribus compute figures) — https://www.alankuhnle.com/631-f26/m9/week4-lecture17-poker-case-study.pdf [index]
- OpenSpiel (Lanctot et al. 2019) — https://www.alphaxiv.org/abs/1908.09453v6 [index]
- PokerRL — https://libraries.io/pypi/PokerRL [index]
- Local Best Response (Lisy & Bowling 2017) — https://ar5iv.labs.arxiv.org/html/1612.07547 [index]

*Building blocks*
- Cactus Kev evaluator — http://suffe.cool/poker/evaluator.html [index]
- phevaluator (PokerHandEvaluator, Apache-2.0) — https://pypi.org/project/phevaluator/ [verified live]
- treys — https://socket.dev/pypi/package/treys [index]
- OMPEval — https://deepwiki.com/zekyll/OMPEval [index]
- Open-source tools survey (licences/status: PokerKit MIT, OMPEval custom, RLCard MIT) — https://pokerclubgames.com/poker-news/open-source-poker-tools-free-software-the-community-built/ [index]
- PokerKit paper — https://storage.googleapis.com/arxiv-dataset/arxiv/arxiv/pdf/2308/2308.07327v2.pdf [index]

*LLM agents*
- PokerBench (Zhuang et al. 2025) — https://arxiv.org/html/2501.08328v2 [verified live]
- PokerSkill (Li et al. 2026, preprint) — https://arxiv.org/abs/2605.30094v1 [index]
- GTO Wizard LLM benchmark (vendor) — https://worldpokerdeals.com/blog/gto-wizard-ai-crushed-llm-in-poker-heads-up [index]
- Strategic randomization in LLMs — https://arxiv.org/pdf/2506.18928v1.pdf [index]

*Measurement & integrity*
- Variance / sample sizes — https://www.deucescracked.com/blog/poker-variance-explained-sample-size-win-rate [index]; https://www.primedope.com/examples-and-impacts-of-variance-in-cash-games/ [index]
- Collusion patterns & detection — https://seon.io/resources/player-collusion-detection/ [index]
