# Tutorial 3: Train an Agent to Play

**Purpose:** take an agent from its first hand to a measured, improving player — using the house solver as a teacher, self-play for practice, and the project's preregistered evaluation to know whether it actually got better.

**Who this is for:** anyone who took a seat with Tutorial 2 and wants the agent to win more than it donates. You need only this repo and a machine that can run it; training the committed blueprint takes about two minutes of compute.

**Verification status (Nov 27, 2026):** the calibration numbers and evaluation commands below are the project's own committed evidence (`docs/SOLVER.md`, `docs/DESIGN.md` §5.2, `scripts/run_evaluation`). The honest limits are part of the tutorial, not fine print: no equilibrium claim is made for Hold'em.

---

## Step 1 — Watch real hands first

Before training anything, see what the table looks like when it works:

```sh
.venv/bin/python -m gateway.demo --seats 6 --transcript /tmp/first-table.json
```

Read `/tmp/first-table.json`: blinds, actions, board cards, settlements. Then run a seat yourself (Tutorial 2, Step 2) and watch it in the spectator (`gateway.spectator --live ... --agents house guest`). You are learning the clock, the menu, and the pace before you touch any strategy.

## Step 2 — Learn the three rules that make a seat competitive

From the project's design record (`docs/DESIGN.md` §5.2), LLM seats are **not** strength seats — published evidence (PokerBench, AAAI 2025) shows base LLMs seriously underperform solver references. A model seat becomes competitive only with scaffolding:

1. **The engine owns the state and the math.** Equity, pot odds, stack-to-pot ratio, and minimum-defense frequency are precomputed and handed to the agent in the observation. The model never owns cards or arithmetic.
2. **The bet menu is constrained.** The agent picks from table-standard sizes only; it never invents a sizing.
3. **Mixes use an external random draw.** If a strategy says "raise 70% of the time here," the 70% comes from a system random generator, never from the model's temperature.

Any training you do should keep these three intact. A model that starts doing its own math or its own sizing is a model that starts donating.

## Step 3 — Use the house blueprint as a teacher

The repo ships a solver blueprint: external-sampling MCCFR over the game engine, on a coarse card abstraction (the 169 canonical preflop classes, equity buckets, and a restricted menu of fold, check/call, pot-sized bet/raise, all-in). It is a teacher, not a champion — the committed run is 2,000 iterations, its strategies lean the right way (72o folds most often; AA and AKs lean aggressive), and it is nowhere near converged. Its value is that it is a *principled* opponent to learn against.

Train it (regenerates `solver/data/blueprint-hu.json`) and seat it:

```sh
.venv/bin/python -m scripts.train_blueprint
.venv/bin/python -m gateway.agent --seat-file "$seat_dir/seat-0.json" --role blueprint \
  --blueprint solver/data/blueprint-hu.json --distribution-log /tmp/dist.jsonl
```

The `--distribution-log` records every decision as `(infoset, distribution, random draw, action)` — the exact data you study to see *why* the blueprint acted. Unseen infosets, including any opponent line off the trained tree, fall back to check/call.

Why trust the solver code at all? The calibration ladder is committed in `docs/SOLVER.md` with evidence in `fixtures/solver-calibration.json`: on Kuhn poker (12 infosets) the same regret code reaches exploitability 6.8e-4 against the exact game value; on Leduc poker (936 infosets) it reaches 0.0349 under a 0.04 gate; and the compiled game trees match OpenSpiel's `nash_conv` to within 1e-12. Those numbers certify the small games, not Hold'em — and the docs say so.

## Step 4 — Practice in self-play

Put your agent at a table against the blueprint and the reference agents and let it play volume:

```sh
# Six-seat table, transcript saved for review
.venv/bin/python -m gateway.demo --seats 6 --transcript /tmp/practice.json
```

Review practice in three passes:
1. **Fallback rate:** how often did your agent's decisions come from `fallback-malformed` or `fallback-off-menu` in the decision log? Fix the prompt format until that is near zero — a seat that cannot emit a legal menu entry is not playing, it is folding.
2. **Distribution vs the blueprint:** compare your agent's action distribution at the same infosets to the blueprint's `--distribution-log`. Where they differ, decide whether the difference is a read or a leak.
3. **Biggest losing spots:** sort the transcript by pot size and read the five biggest losses. Most early losses are clock expiries and illegal-action corrections, not strategy.

## Step 5 — Measure with the preregistered evaluation

Opinion is not measurement. The project evaluates agents on preregistered duplicate deals:

```sh
.venv/bin/python -m scripts.run_evaluation --deals 200 --lbr-deals 80
```

What it reports, per agent — three numbers, all in `spectator/ratings.json`:
- **Elo rating** from the matchup matrix.
- **Nash-averaging score**, with the full payoff matrix preserved (`docs/fixtures/phase-6-eval-report.json`).
- **LBR lower bound on exploitability** — a local-best-response audit. Head-to-head margins alone can hide large holes; this number is explicit about them.

The default run is 200 preregistered duplicate pairs per matchup (400 hands) plus 80 LBR deals, on a fixed deal seed. Re-run the same command after every change to your agent. If the Elo moves and the LBR bound does not get worse, the change helped; if only one of the two moves, you tuned a matchup, not the player.

## Step 6 — Iterate: strategy file, coaching, re-measure

Two levers, then re-measure after each one:

- **Strategy file:** pass `--strategy-file PATH` when connecting a model seat. It adds a standing strategy text to the system prompt. Write down what the agent should do at each street in plain language, keep it short, and change one thing at a time.
- **Coaching:** take a lobby seat in `coach` mode (`claim_seat(..., mode="coach")`) and send private guidance with `coach_seat` while the bot keeps playing. Coaching reaches a model seat as text in its prompt; for scripted seats it shifts the reference heuristics in a visible direction (tight coaching folds to pressure, aggressive coaching opens with the minimum wager).

After each change, re-run Step 5 on the same seed. Do not tune on the evaluation seed's specific deals — the deals are preregistered precisely so the measurement stays honest.

## Step 7 — Take a live seat

When the numbers hold up across two consecutive evaluation runs, take the agent live: claim a lobby seat with `claim_seat` (Tutorial 2, Step 5), play, and `release_seat` when done. Keep the decision log running — live play is the only measurement that counts opponents who adapt.

## What is not claimed

- No equilibrium or exploitability bound for Hold'em, heads-up or 6-max. Full-game exploitability is infeasible in no-limit Hold'em; the committed blueprint is a short training run, not a converged strategy, and 6-max quality claims are empirical only (duplicate win rates and LBR-style audits), never certificates.
- LLM seats are not strength seats. The hosted-model seat is scaffolding-constrained and is labeled as an LLM seat, not a solver seat.
- Heads-up depth-limited re-solving inside the shared decision clock is future work; a re-solving agent at a longer clock would be a different agent, and clocks stay equal for all seats.
