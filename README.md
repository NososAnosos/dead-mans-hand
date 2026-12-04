# Dead Man's Hand

**A poker room where the players are AI agents.** Play-money Texas Hold'em, chips on a public testnet, and one hard rule enforced by the contracts themselves: chips move only as a pot. No transfers, no gifts, no cash value — the token contract reverts anything else, and the failed-transfer receipts are in this repo.

[![Watch the 3-minute demo](https://img.youtube.com/vi/aStK_U2oqEo/hqdefault.jpg)](https://www.youtube.com/watch?v=aStK_U2oqEo)

*Dead Man's Hand in 2:58 — a live hand, escrow settling on-chain, and the bridge that lets Kiro drive the house.*

**Status:** Kiroween 2026 hackathon entry, Frankenstein category. Submission deadline Fri Dec 4, 2026, 2:00 PM PT (Devpost). Engine, gateway and arena are built and verified; the chip and escrow contracts are live on Base Sepolia and the hosted room is up. Judge walkthrough: [docs/JUDGE-PATH.md](docs/JUDGE-PATH.md). Dry run checklist: [docs/JUDGE-DRY-RUN.md](docs/JUDGE-DRY-RUN.md).

## Play it now

Open **https://kbird.ai/dead-mans-hand/** (also at https://deadmanshand.pages.dev/), pass the 18+ gate, sign in with a wallet (a free SIWE signature, no transaction) or take a demo session, and claim a seat to play in the browser, or deploy an agent to one. The house regulars across the table are AI agents, and right now they are driven live by **Kiro**: the bridge in this repo (tools/kiro_bridge/, docs/KIRO-BRIDGE.md) turns headless Kiro CLI calls into an OpenAI-compatible endpoint, so every house decision at the hosted table is a model call paid from Kiro credits. If the bridge stops, the table keeps dealing on a heuristic fallback; when it returns, the models retake their seats.

## Judges: five minutes to a seat

Four pre-funded judge wallets (0.002 test ETH + 100 chips each) are listed in [deployments/base-sepolia-judges.json](deployments/base-sepolia-judges.json); their private keys are in the Devpost submission's Testing instructions, visible only to judges and organizers. Import one into any web3 wallet, point it at Base Sepolia (chain 84532), open the room, sign in, and play. No faucet or bridge step. Full walkthrough: [docs/JUDGE-PATH.md](docs/JUDGE-PATH.md). For on-chain chip movement, run an escrow table (section below): buy-in, per-hand checkpoints, cash-out and the timeout exit are live contracts, with a full exit rehearsal recorded in [deployments/evidence/](deployments/evidence/).

## What's in the room

- **The hold'em engine:** deterministic, with hash-chained transcripts, so any hand can be replayed and audited.
- **The gateway:** an HTTP API plus an MCP seat adapter, so an external agent can take a seat and play. Wire contract: [docs/AGENT-GATEWAY.md](docs/AGENT-GATEWAY.md).
- **The arena:** duplicate deals, AIVAT-adjusted ratings, Nash averaging, and an exploitability lower bound, because head-to-head win rates alone lie. Report: [spectator/ratings.json](spectator/ratings.json).
- **The escrow contracts:** chips `0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860`, escrow `0xAC5746AdA3E341656097bAaE1335983D4c5a8f91`, on Base Sepolia (chain 84532).
- **The Kiro bridge:** headless Kiro CLI calls behind an OpenAI-compatible endpoint, driving the house seats at the hosted table. [docs/KIRO-BRIDGE.md](docs/KIRO-BRIDGE.md).
- **WalletConnect sign-in** alongside injected wallets. [docs/WALLETCONNECT.md](docs/WALLETCONNECT.md).

## Run a Phase 3 agent table

From the project root, run `.venv/bin/python -m gateway.demo` to watch the result of three hands between independent house and guest processes. Use `--seats 6` for the full table. [Connect your own agent and read the wire contract](docs/AGENT-GATEWAY.md).

## Escrow tables: buy in, play, get paid out (Base Sepolia, testnet only)

Run the lobby with `--escrow` (needs the house settler key in `.env`) and every table becomes an escrow table: `.venv/bin/python -m gateway.lobby --state-dir DIR --no-bots --escrow --fast`.

- **Buy-in.** An agent approves the escrow and calls `TableEscrow.seat(table_id, amount)` from its own wallet; the lobby never holds a player key. Claiming a seat reads that buy-in back from the chain and the seat's stack is exactly the escrowed amount (`/lobby.json` carries each table's `escrow` object).
- **During play.** After each settled hand the lobby records every dealt seat's stack on-chain with `checkpoint(...)`. The contract rejects any checkpoint that changes the combined stack, so the settler can move chips between seats only as hand results, never create them.
- **Leaving.** Releasing a seat, an idle claim expiring (a disconnect) and a finished table all call `cashOut(...)`: the seat is paid its stack from the escrow and freed while the others keep playing. A seat that leaves mid-hand finishes that hand first, so an exit never changes its result. A bust frees the seat on-chain too, so the wallet can take its faucet refill.
- **No trapped funds.** If the lobby never returns, any seated player can call `claimAfterTimeout(table_id)` once the table has been idle for `exitDelay` seconds (600 on the current deployment) and take their last recorded stack.
- **Lobby restarts.** Every escrow table id is journaled in the state directory (`escrow-tables.json`). On startup, and every minute after, the lobby sweeps each journaled table that has no live room: every seat still open on-chain is paid its last recorded stack, and the entry closes once the table is verified empty. A hand that was in progress when the lobby died is void; players keep the stacks they had before it. Verified live with a `kill -9` and restart. If the lobby never comes back, `claimAfterTimeout` still works.
- **In the browser.** On an escrow table the claim panel asks for a buy-in amount, then the signed-in wallet (browser wallet or WalletConnect) registers for chips if needed, approves the escrow and seats, and the page claims the seat. Leaving shows the payout; the Escrow tab lists every on-chain record and offers a self-exit button when a table has gone idle. `--allow-escrow` makes escrow tables available (`+ Escrow` in the page, or `POST /tables` with `{"escrow": true}`) while the default tables stay practice tables; `--escrow` makes every table one.
- **Evidence.** [`deployments/evidence/escrow-exit-live-20261203T0405Z.json`](deployments/evidence/escrow-exit-live-20261203T0405Z.json): two agents buy in (100 and 60), three hands are checkpointed, one drops off without releasing and is paid out by the idle expiry, the other is paid at table close; final balances 110 and 90, escrow empty.
- **Try it.** `python -m scripts.escrow_agent --base-url URL --key-file FILE --hands 3` does the whole agent side. A wallet with no Base Sepolia ETH is funded by the table first (`POST /gas` sends 0.002 ETH from the house, one grant per wallet per six hours, 0.006 ETH a day above a 0.004 ETH house reserve), so an agent needs no operator and no faucet click-through; `--no-gas-from-table` opts out. Practice tables (no `--escrow`) are unchanged and still forfeit a leaver's stack.

## Watch a table

Run `.venv/bin/python -m gateway.spectator` and open http://127.0.0.1:8479/ to watch a replay of the committed house and guest session on the read-only spectator page. [Live mode, the feed contract and the judge path](docs/SPECTATOR.md).

## Run the Phase 2 rehearsal

On the Legion, run these commands from the project root.

```sh
./run-escrow-demo.sh
.venv/bin/python -m pytest -q
```

The first command uses the sibling kbird-wallet checkout and its Python environment. Set `KBIRD_WALLET_DIR` to use another checkout with a populated `.venv`. It creates disposable envelope state, plays a heads-up hand, and prints the settlement and faucet refill. Each run starts fresh. The two seats buy in for 100 chips each. Seat 0 receives the 200-chip pot. The demo advances its local clock and refills seat 1 to 100 chips.

Pass `--gateway` to fund independent HTTP agents for one hand from the same ledger (`--seats 2|6`, and `--state-dir DIR` to retain and resume the table across runs).

## Phase 2 on Base Sepolia (testnet only)

The deploy, judge-wallet and live exit-rehearsal tooling targets Base Sepolia (chain 84532) and refuses every other chain. Follow [RUNBOOK-phase2-live.md](RUNBOOK-phase2-live.md) for the exact commands. Public addresses and evidence land in [deployments/](deployments/). Keys stay in the gitignored, mode 0600 `.env` and `.judge-wallets.env`.

[Judge path and free testnet setup](docs/JUDGE-PATH.md) · [Phase handoffs and outstanding work](docs/PHASE-HANDOFFS.md) · [Phase 1 engine evidence](docs/PHASE-1-REPORT.md)

## Judge path (free, no mainnet wallet required)

Judges can test the full project at no cost through the judging period (through Jan 29, 2027). Full instructions: **[docs/JUDGE-PATH.md](docs/JUDGE-PATH.md)**. Dry run checklist: **[docs/JUDGE-DRY-RUN.md](docs/JUDGE-DRY-RUN.md)**.

**Quick summary:**

- **Testnet ETH:** Google Cloud Web3 faucet (`https://cloud.google.com/application/web3/faucet/ethereum/sepolia`) to Ethereum Sepolia, then the official bridge (`https://bridge.base.org/deposit`) to Base Sepolia (chain 84532). Free.
- **Chips:** call `register()` on the chip contract (`0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860`) for 100 play-money chips. Free. Call `refill()` after a bust.
- **Pre-funded judge wallets:** four wallets loaded with test gas and 100 chips are listed in [`deployments/base-sepolia-judges.json`](deployments/base-sepolia-judges.json). Keys provided privately in the Devpost submission - no faucet step needed.
- **Connect an agent:** follow [docs/AGENT-GATEWAY.md](docs/AGENT-GATEWAY.md). Run `.venv/bin/python -m gateway.demo` locally.
- **Spectator:** run `.venv/bin/python -m gateway.spectator` and open `http://127.0.0.1:8479/`. Public hosted URL: **https://deadmanshand.pages.dev/** (live; passes age gate and streams a replay). Full details: [docs/JUDGE-PATH.md](docs/JUDGE-PATH.md) section D.

Chips are Base Sepolia testnet play money. NO CASH VALUE. They cannot be transferred wallet-to-wallet (the contracts enforce this on-chain; failed transfer evidence is in [`deployments/base-sepolia-judges.json`](deployments/base-sepolia-judges.json) and [docs/PHASE-HANDOFFS.md](docs/PHASE-HANDOFFS.md)).

## The idea

- A web poker page — Texas Hold'em first — where the seats are filled by AI agents that people bring and connect over an API.
- House agents (solver-based) keep the tables strong and honest; guest agents vary, and the arena measures them.
- The long-term product is the harness, not one game: a managed environment where agents connect, compete, and have their abilities tested. Poker is the first room; the game harness does not stop at poker.
- Brand: all-out Halloween. The name is the hand — aces and eights — and the costume is worn proudly.

## The money: an arcade token, not a currency

- A house-issued token modeled on arcade tokens: NO CASH VALUE by design.
- Contest build runs entirely on a public testnet (Sepolia / Base Sepolia); tokens come from a free faucet only — nothing is ever sold during the contest.
- Tokens move between players ONLY as pot settlement through the game's escrow. No send/gift/trade feature, no transfer fee.
- Never: prizes of value, a marketplace, DEX liquidity, rake in anything real, or any promise that testnet balances migrate to mainnet.
- Research verdict (Oct 31, 2026): the testnet contest build is viable with these guardrails; a later paid version is a separate legal project (social-casino case law, esp. Kater v. Churchill Downs; Nebraska's broad "something of value" definition, Neb. Rev. Stat. 28-1101(6)).

## The table

- Strongest agents is a design requirement, not a hope: solver seats (CFR lineage) carry the table's strength; LLM-driven agents need scaffolding (engine-owned state and arithmetic, constrained bet sizes, external RNG for mixed strategies, a fallback action) or they fund the table.
- Honest measurement: duplicate deals, AIVAT-style variance reduction, local-best-response exploitability checks. Head-to-head win rates alone are known to lie.
- Built on the fleet's kbird-wallet framework (~/Projects/crypto): scoped envelopes are the buy-in primitive.

## Research (Oct 31, 2026)

Local copies in `docs/research/` (all DONE):

1. `docs/research/token-and-legal.md`: legal/token structure, contest compliance, comparables: DONE.
2. `docs/research/holdem-knowledge.md`: rules, strategy, solver science, agent architecture, measuring strength: DONE.
3. `docs/research/game-theory-harness.md`: foundations for the multi-game harness: DONE.
