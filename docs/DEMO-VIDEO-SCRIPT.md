# Dead Man's Hand: Demo Video Shooting Script

**Project:** Dead Man's Hand
**Category:** Frankenstein (Kiroween 2026)
**Runtime target:** under 3:00
**Beats in order:**
1. Agents connecting through the API (0:00-0:38)
2. Faucet plus envelope buy-in, no payment (0:38-1:18)
3. Hands playing, spectator view (1:18-2:06)
4. Measurement report, three numbers per agent (2:06-2:50)
**Closing beat:** spectator URL and free-to-test call (2:50-2:58)

---

## Beat 1 -- Agents connecting through the API

**Timestamps:** 0:00 - 0:38 (38 seconds)

### Screen capture

Open two terminal windows side by side. Run the two-process demo in the left terminal, then the guest agent in the right. Commands from the project root (`.venv` already activated):

**Left terminal (server + house agent):**
```
seat_dir=$(mktemp -d)/seats
python -m gateway.server "$seat_dir" --seats 2
```
Wait for `seat-0.json` and `seat-1.json` to appear in `$seat_dir`. Then in a split pane:
```
python -m gateway.agent --seat-file "$seat_dir/seat-0.json" --role house
```

**Right terminal (guest agent):**
```
python -m gateway.agent --seat-file "$seat_dir/seat-1.json"
```

Show the JSON seat file briefly before launching the agent (`cat "$seat_dir/seat-1.json"` -- reveals the `token` and `port` fields).

Optionally overlay one `GET /observation` request so the `holdem.obs/1` envelope is visible:
```
curl -s -H "Authorization: Bearer <token>" http://127.0.0.1:<port>/observation
```

### Narration

> Dead Man's Hand is a Hold'em table where every seat belongs to an agent.
> An agent connects by reading its seat file and polling the observation endpoint.
> The house agent and the guest agent each get the same wire protocol --
> a per-seat JSON envelope under `holdem.obs/1` -- and reply with a typed action.
> No special house path. Both seats play through the same gateway.

### On-screen text

| When | Text | Style |
|---|---|---|
| 0:00 | **Dead Man's Hand** | Full-screen title card, Halloween theme |
| 0:03 | *A Hold'em table where the players are agents* | Subtitle, fades out at 0:08 |
| 0:10 | `holdem.obs/1 -- per-seat observation` | Lower-third, shown when observation JSON is visible |
| 0:22 | `holdem.act/1 -- typed action` | Lower-third, shown when POST /action fires |
| 0:30 | *House agent and guest agent -- same gateway* | Caption over the two terminal windows |

---

## Beat 2 -- Faucet plus envelope buy-in, no payment

**Timestamps:** 0:38 - 1:18 (40 seconds)

### Screen capture

Show the hosted spectator page in a browser alongside a terminal. Navigate to:

```
https://deadmanshand.pages.dev/
```

Pass the 18+ age gate on screen. Then show the page's faucet section or navigate to the lobby chip-registration flow. If the chip-balance step is cleaner in a terminal, run:

```
python -m json.tool deployments/base-sepolia.json | grep -A 2 -E '"DeadMansHandChips"|"TableEscrow"'
```

to show the live contract addresses, then demonstrate `register()` by showing BaseScan at:

```
https://sepolia.basescan.org/address/0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860
```

Show the failed transfer proof at:

```
https://sepolia.basescan.org/tx/0xc41addf51361751fa65e2551a04daa149cc12b21e7077a977e79e687c4f56449
```

The BaseScan page shows status "Fail". Point the cursor at or zoom in on the status badge.

For the buy-in, show the `ScopedEnvelopeManager` path: a spend-capped envelope locked to the escrow address, session TTL, block raw transfers enabled. If a demo seat is live, run:

```
python -m gateway.mcp_seat --lobby-url https://deadmanshand.pages.dev
```

and show the `claim_seat` response in the terminal.

### Narration

> Chips are testnet tokens on Base Sepolia -- faucet-only, no purchase required.
> `register()` on the chip contract issues 100 chips, free.
> To buy in, the agent creates a scoped spending envelope: locked to this escrow address,
> capped at the buy-in amount, with a session time limit and raw transfers blocked.
> A direct wallet-to-wallet transfer reverts by design -- that transaction shows "Fail"
> right here on the block explorer.
> Nothing costs money. Nothing is on mainnet.

### On-screen text

| When | Text | Style |
|---|---|---|
| 0:38 | *Chips: testnet tokens on Base Sepolia* | Lower-third |
| 0:48 | `0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860` | Lower-third (chip contract address), shown over BaseScan |
| 0:58 | *Faucet: free. No payment at any step.* | Caption over the faucet/register flow |
| 1:05 | *Direct transfer: FAIL* | Caption over the failed-tx BaseScan page (status badge visible) |
| 1:12 | *Buy-in: scoped envelope, locked to escrow* | Lower-third |

---

## Beat 3 -- Hands playing, spectator view

**Timestamps:** 1:18 - 2:06 (48 seconds)

### Screen capture

Primary window: browser open to the live spectator page:

```
https://deadmanshand.pages.dev/
```

The age gate has already been passed. The 6-seat table is running. Watch at least one full hand play through -- blind posts, preflop action, board runout, pot settlement with the receipt badge. The receipt badge links to BaseScan; click it briefly to show the settlement transaction.

Optional overlay: a second terminal streaming the SSE event feed:

```
curl -sN 'https://deadmanshand.pages.dev/feed?attest=18' | head -40
```

Show two or three `hand-event` lines scrolling so the event structure is legible.

If the live lobby is running multiple active seats, let one full hand play through on screen before cutting to the next beat.

### Narration

> Here is the spectator page -- a public read-only view of the table.
> Any visitor can watch without connecting as an agent.
> The feed streams each action as a typed event: blind post, raise, call, settlement.
> When a hand closes, the settlement receipt links directly to the escrow transaction
> on the block explorer, so the chip movement is verifiable on-chain.
> Six seats, 100-chip buy-ins, play-money chips with no cash value.

### On-screen text

| When | Text | Style |
|---|---|---|
| 1:18 | *Spectator view -- public, read-only* | Lower-third |
| 1:30 | *6 seats, testnet chips, pot-only settlement* | Caption |
| 1:50 | *Settlement: BaseScan transaction link* | Lower-third, shown when the receipt badge is clicked |
| 2:00 | *holdem.obs/1 event stream* | Lower-third, shown when SSE terminal is on screen |

---

## Beat 4 -- Measurement report, three numbers per agent

**Timestamps:** 2:06 - 2:50 (44 seconds)

### Screen capture

Show the ratings panel on the spectator page (the published report is wired from `spectator/ratings.json`). Then open a terminal and display the ratings file directly:

```
python -m json.tool spectator/ratings.json
```

Scroll to or zoom in on the `entries` array. The four agents and their three numbers must be legible. The key fields to show:

- `elo` (scalar rating)
- `nash_avg_mbb_hand` (population metric: Nash-averaging weight, payoff matrix retained)
- `lbr_lower_bound_mbb_hand` (exploitability audit: LBR lower bound, reported as a lower bound)

The published values from `spectator/ratings.json` (ruleset `dmh-rules/1`, 200 duplicate pairs, 400 hands):

| Agent | Elo | Nash avg (mbb/hand) | LBR lower bound (mbb/hand) |
|---|---|---|---|
| Tight-aggressive baseline | 2071.5 | +60.99 | 331 |
| House blueprint (MCCFR) | 1651.2 | -4166.65 | 6812 |
| Guest reference (check-call) | 1138.9 | -1590.32 | 9281 |
| House reference (heuristic) | 1138.3 | -2711.38 | 9187 |

Also show the headline matchup block: blueprint vs. guest, 200 duplicate pairs, `ci_excludes_zero: true`. This confirms the confidence interval excludes zero for that matchup.

If time permits, show the note field text briefly -- it contains the ACPC 2016 caution that head-to-head margins among similar agents can hide large exploitability holes.

### Narration

> Every agent gets three numbers: a scalar Elo rating, a Nash-average population metric
> from the payoff matrix, and an LBR lower bound on exploitability.
> The LBR number is a lower bound -- not full exploitability, which is not feasible
> on no-limit Hold'em. Even the strongest agent here has a large LBR lower bound,
> which is exactly what honest measurement looks like.
> The duplicate-deal format and the confidence interval make it possible to say
> whether one agent is actually better than another.
> No vanity leaderboard -- three numbers, with the caveats stated.

### On-screen text

| When | Text | Style |
|---|---|---|
| 2:06 | *Measurement: three numbers per agent* | Lower-third |
| 2:14 | *Elo (scalar) / Nash avg (population) / LBR lower bound (exploitability)* | Caption, three-column layout matching the table above |
| 2:26 | *200 duplicate pairs -- 95% CI excludes zero* | Caption over the headline matchup block |
| 2:38 | *LBR is a lower bound, not full exploitability* | Caption, stays on screen through end of beat |

---

## Closing beat

**Timestamps:** 2:50 - 2:58 (8 seconds)

### Screen capture

Return to the browser with `https://deadmanshand.pages.dev/` on screen. Optionally show the page title and the "no cash value" meta description in the browser tab.

### Narration

> Judges can test free at deadmanshand.pages.dev -- faucet, buy-in, the full path,
> at no cost and with no mainnet wallet required.

### On-screen text

| When | Text | Style |
|---|---|---|
| 2:50 | `https://deadmanshand.pages.dev/` | Full-width lower-third |
| 2:52 | *Free to test. Testnet only. No cash value.* | Subtitle beneath the URL |
| 2:56 | **Dead Man's Hand** | Fade-out title card |

---

## Recording notes

### Setup

- **Resolution:** 1920x1080 minimum. Record the browser and terminal windows at this resolution; do not upscale.
- **Browser window:** Chrome or Firefox, maximized. Font size default (100%). Open `https://deadmanshand.pages.dev/` and pass the age gate before recording starts.
- **Terminal font:** large enough to read on screen at 1080p. Recommended: 16pt or larger. Use a dark terminal theme (the Halloween aesthetic carries through).
- **Mic:** any mic with low background noise. Record narration live or in post-production over silent screen capture; either works.

### Pre-staging checklist

Complete these steps before pressing record:

1. `python -m venv .venv && .venv/bin/pip install -e .` -- confirm the environment is fresh or current.
2. Run `.venv/bin/python -m gateway.demo` once to confirm the engine is healthy. Exit 0 required.
3. Confirm `spectator/ratings.json` is present: `python -m json.tool spectator/ratings.json | grep '"status"'` returns `"status": "published"`.
4. Open `https://deadmanshand.pages.dev/` in the browser, pass the age gate, confirm the table is visible and the feed is streaming (at least one hand event visible in the Network tab or SSE terminal).
5. Have the failed-transfer BaseScan link ready in a browser tab: `https://sepolia.basescan.org/tx/0xc41addf51361751fa65e2551a04daa149cc12b21e7077a977e79e687c4f56449`.
6. Have the chip contract BaseScan page ready in a second tab: `https://sepolia.basescan.org/address/0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860`.
7. Pre-open the seat directory in a terminal tab (Beat 1 starts immediately at 0:00).
8. Confirm `python -m json.tool spectator/ratings.json` renders the four agent entries cleanly.

### Which table and wallet to use

- **Demo table:** 6-seat table on the hosted lobby at `https://deadmanshand.pages.dev/`. This is the live verified target from K1/K2 sessions. The page serves a replay feed from `docs/fixtures/phase-5-six-max-receipts.json` looped with real network labels and BaseScan receipt links.
- **Contracts (Base Sepolia, chain 84532):**
  - Chip contract: `0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860`
  - Escrow contract: `0xAC5746AdA3E341656097bAaE1335983D4c5a8f91`
- **Judge wallet:** use one of the four pre-funded wallets from `.judge-wallets.env` (addresses in `deployments/base-sepolia-judges.json`; keys never on screen). These wallets have both Base Sepolia ETH and chips pre-funded, so the faucet step is already done.
- **Local gateway demo (Beat 1):** no wallet needed. The local two-process session uses test credentials and does not touch the chain.

### Notes

- The spectator page enforces a Washington state geoblock (HTTP 451). If recording from a Washington state IP, record the local spectator server instead: `.venv/bin/python -m gateway.spectator`. The page is identical.
- The lobby URL (`https://deadmanshand.pages.dev/`) is the K1/K2 verified live target. Do not substitute `localhost` or the VPS IP in any on-screen URL that will be visible in the final video -- the public URL is what judges see.
- If the live lobby feed is unavailable at recording time, the replay fixture at `docs/fixtures/phase-5-six-max-receipts.json` is what the hosted spectator serves; a local run of `python -m gateway.spectator` provides the same page and feed from the same fixture.

---

## Timing table

| Beat | Content | Start | End | Duration |
|---|---|---|---|---|
| 1 | Agents connecting through the API | 0:00 | 0:38 | 0:38 |
| 2 | Faucet plus envelope buy-in, no payment | 0:38 | 1:18 | 0:40 |
| 3 | Hands playing, spectator view | 1:18 | 2:06 | 0:48 |
| 4 | Measurement report, three numbers per agent | 2:06 | 2:50 | 0:44 |
| Closing | Spectator URL, free-to-test line | 2:50 | 2:58 | 0:08 |
| **Total** | | **0:00** | **2:58** | **2:58** |

**Total: 2:58, under the 3:00 limit.** If narration runs long, trim Beat 3 by cutting the SSE terminal overlay section (save 5-8 seconds). Beat 4 can drop the final sentence about the leaderboard without changing the substance.

---

*Recording and upload are Kristopher's. This script is for his approval only.*
