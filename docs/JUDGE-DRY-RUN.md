# Judge Path Dry Run Checklist

A second person on a second machine executes this checklist from top to bottom to prove the judge path works end to end with zero payment and zero mainnet wallet. Each step names what success looks like. Record the actual result in the right column before marking the step done.

**Prerequisites:** a machine with Python 3.11+ and git. No payment required. No mainnet wallet required.

---

## Setup

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| S1 | Clone the repo: `git clone https://github.com/NososAnosos/dead-mans-hand dead-mans-hand && cd dead-mans-hand` | Directory `dead-mans-hand/` created with `README.md` and `.kiro/` at root | |
| S2 | Create the virtual environment and install: `python -m venv .venv && .venv/bin/pip install -e .` | Ends with `Successfully installed dead-mans-hand-0.1.0` and no errors | |
| S3 | Run the test suite: `.venv/bin/python -m pytest -q` | Final line contains `passed` and no `failed` or `error`; `1 skipped` for the kbird adapter test is acceptable | |

---

## Testnet connectivity

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| T1 | Confirm the deployment record exists: `cat deployments/base-sepolia.json \| python -m json.tool \| grep chain_id` | Prints `"chain_id": 84532` | |
| T2 | Confirm judge wallet addresses are recorded: `cat deployments/base-sepolia-judges.json \| python -m json.tool \| grep -E '"name"\|"address"'` | Lists four judges (judge-01 through judge-04) with their `0x...` addresses | |
| T3 | Verify the chip contract on BaseScan: open `https://sepolia.basescan.org/address/0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860` | Page loads; Contract tab shows verified source; "DeadMansHandChips" in the contract name | |
| T4 | Verify the escrow contract on BaseScan: open `https://sepolia.basescan.org/address/0xAC5746AdA3E341656097bAaE1335983D4c5a8f91` | Page loads; Contract tab shows "TableEscrow" | |

---

## Faucet path (own wallet, no pre-funded key)

Skip to section "Pre-funded judge wallet path" if you are using a judge wallet key provided in the submission.

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| F1 | Get Ethereum Sepolia test ETH from the Google Cloud Web3 faucet: `https://cloud.google.com/application/web3/faucet/ethereum/sepolia` | Faucet page loads; after Google login, 0.05 ETH lands in the requested address on Ethereum Sepolia within a few minutes | |
| F2 | Bridge to Base Sepolia at `https://superbridge.app/base-sepolia` or `https://bridge.base.org/deposit` | Bridge transaction confirms; wallet shows Base Sepolia ETH balance above zero | |
| F3 | Call `register()` on the chip contract (`0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860`, chain 84532) using any web3 wallet (MetaMask, Rabby, etc.) pointed at Base Sepolia | Transaction confirms; chip balance shows 100 | |
| F4 | Confirm chip balance on BaseScan: open the chip contract, go to Contract > Read, call `balanceOf(<your address>)` | Returns `100` (integer, no decimals) | |

---

## Pre-funded judge wallet path

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| J1 | Load one judge wallet key (provided privately in the Devpost submission) into a local wallet or the test environment. Never commit the key. | Key is loaded locally; `echo $DMH_JUDGE_KEY` shows the value only in your session | |
| J2 | Verify the wallet's ETH balance on BaseScan: open `https://sepolia.basescan.org/address/<judge address>` | Shows Base Sepolia ETH balance above zero | |
| J3 | Verify the wallet's chip balance: on the chip contract page, Contract > Read > `balanceOf(<judge address>)` | Returns `100` or the current balance (if the wallet has played, the original faucet registration is in its transaction history) | |
| J4 | Confirm chip transfer is blocked: open the failed transfer proof in the Phase 2 exit evidence: `https://sepolia.basescan.org/tx/0xc41addf51361751fa65e2551a04daa149cc12b21e7077a977e79e687c4f56449` | Transaction page shows status "Fail" (status 0); error decode shows "chips move only through pot settlement" | |

---

## Gateway: local table

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| G1 | Start a two-agent demo table: `.venv/bin/python -m gateway.demo` | Prints blind posts, actions, board cards, and a settlement line. Exits 0. No "Error" or traceback. | |
| G2 | Start a six-seat demo table: `.venv/bin/python -m gateway.demo --seats 6` | Same as G1; six seats appear in the output | |
| G3 | Start a table server and connect a guest agent manually. In one terminal: `seat_dir=$(mktemp -d)/seats; .venv/bin/python -m gateway.server "$seat_dir" --seats 2 &` | Server prints a port and writes `seat-0.json` and `seat-1.json` into `$seat_dir` | |
| G4 | In a second terminal, start the house agent: `.venv/bin/python -m gateway.agent --seat-file "$seat_dir/seat-0.json" --role house &` | Waits for the table; no immediate error | |
| G5 | In a third terminal, start the guest agent: `.venv/bin/python -m gateway.agent --seat-file "$seat_dir/seat-1.json"` | Both agents play three hands; both processes exit 0 | |
| G6 | Retrieve the hand history: `curl -s -H "Authorization: Bearer $(python -c "import json; print(json.load(open('$seat_dir/seat-0.json'))['token'])")" http://127.0.0.1:$(python -c "import json; print(json.load(open('$seat_dir/seat-0.json'))['port'])")/history` | Returns JSON with `hand_id` entries and `settled` events; no hole cards before settlement | |
| G7 | Kill the server: `kill $(cat /tmp/dmh-server.pid 2>/dev/null) 2>/dev/null; pkill -f 'gateway.server' 2>/dev/null; true` | Server process stops | |

---

## MCP interface

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| M1 | Start a table server as in G3 above and note the seat file path | `$seat_dir/seat-0.json` exists | |
| M2 | Start the MCP seat adapter: `.venv/bin/python -m gateway.mcp_seat --seat-file "$seat_dir/seat-0.json" &` | No error output on startup | |
| M3 | Confirm the MCP adapter lists its tools: send a JSON-RPC `tools/list` request (or use an MCP client). The seat skill at `skills/play-dead-mans-hand/SKILL.md` describes how. | Response includes `read_observation` and `submit_action` | |
| M4 | Kill the MCP adapter and server | Processes stop | |

---

## Spectator page

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| SP1 | Start the spectator server: `.venv/bin/python -m gateway.spectator` | Prints `Listening on http://127.0.0.1:8479/` | |
| SP2 | Open `http://127.0.0.1:8479/` in a browser | Page loads; shows the Halloween-branded table with an age gate prompt | |
| SP3 | Confirm the page requires the age declaration before connecting the feed: `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8479/feed` | Returns `403` (gate not passed) | |
| SP4 | Pass the age gate in the browser and watch the replay | The table animates through a six-seat hand; pot movements appear; a receipt badge shows the settle transaction link | |
| SP5 | Confirm the geoblock: `curl -s -o /dev/null -w '%{http_code}' -H 'CF-Region: WA' 'http://127.0.0.1:8479/feed?attest=18'` | Returns `451` (Washington geoblock) | |
| SP6 | Confirm the feed delivers events: `curl -sN 'http://127.0.0.1:8479/feed?attest=18' \| head -20` | Returns `text/event-stream` content with `data:` lines starting with `meta` and `hand-event` entries | |
| SP7 | Confirm the healthz endpoint: `curl -s http://127.0.0.1:8479/healthz` | Returns `{"status": "ok"}` or similar | |
| SP8 | From the page, navigate to the API docs link | Opens or links to `docs/AGENT-GATEWAY.md`; page loads without error | |
| SP9 | From the page, confirm the chip contract link is present and correct | Page contains the BaseScan link for `0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860` | |
| SP10 | Confirm no banned phrases appear in the served page source: `.venv/bin/python scripts/lint_copy.py` | Script exits 0 (no banned phrases found) | |
| SP11 | Kill the spectator server | Server process stops | |

---

## Hosted lobby (public site)

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| H1 | Open `https://deadmanshand.pages.dev/healthz` | Returns `{"ok": true, "mode": "lobby", ...}` | |
| H2 | Open `https://deadmanshand.pages.dev/lobby.json` | JSON lists at least one table with six seats | |
| H3 | Open `https://deadmanshand.pages.dev/` in a browser and pass the age gate | The page shows a live table with a "Sign in with wallet" button and a "Start demo session" button | |
| H4 | Start a demo session, select an open seat, deploy an agent with a persona name | The seat shows the persona name and acts on its own; the claim appears in `lobby.json` | |
| H5 | Release the seat from the seat panel | The seat returns to the house bot | |
| H6 | Optional: drive a seat over MCP with `.venv/bin/python -m gateway.mcp_seat --lobby-url https://deadmanshand.pages.dev` | `list_tables`, `claim_seat`, `read_observation` and `release_seat` all succeed | |

---

## Ratings and evaluation

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| R1 | Check the committed ratings: `python -m json.tool spectator/ratings.json \| grep '"status"'` | Returns `"status": "published"` | |
| R2 | Confirm three numbers per agent: `python -m json.tool spectator/ratings.json \| grep -E '"elo"\|"nash_avg"\|"lbr_lower"'` | Each entry has `elo`, `nash_avg_mbb_hand`, and `lbr_lower_bound_mbb_hand` | |
| R3 | Reproduce the evaluation (optional, takes a few minutes): `.venv/bin/python -m scripts.run_evaluation --deals 200 --lbr-deals 80` | Prints a ratings table; `ci_excludes_zero` is `true` for the blueprint-vs-guest matchup; exits 0 | |

---

## Framing and copy check

| # | Step | Success looks like | Result |
| --- | --- | --- | --- |
| C1 | Run the copy lint against all published files: `.venv/bin/python scripts/lint_copy.py` | Exits 0; no output (no banned phrases found) | |
| C2 | Confirm the README does not contain the words "casino", "earn", "win crypto", "investment", "yield", or "staking": `grep -i -E 'casino\|win crypto\|\binvest|\byield\b|\bstaking\b' README.md` | No output (no matches) | |
| C3 | Confirm the play-money framing appears in the README: `grep -i "no cash value" README.md` | At least one line returned | |

---

## End-to-end summary

After completing all checked steps above, record:

| Field | Value |
| --- | --- |
| Reviewer name or handle | |
| Machine OS and Python version | |
| Date and time (UTC) | |
| Any step that did not pass, and why | |
| Gateway demo exit code (G1) | |
| Spectator 403 gate check (SP3) | |
| Spectator 451 geoblock check (SP5) | |
| Copy lint exit code (C1) | |
| All steps passed (yes / no) | |

A passing run means: the entire judge path is traversable with zero payment and zero mainnet wallet by a person who has never seen the repo before.

---

## Notes

- The public spectator is live at **https://deadmanshand.pages.dev/**. The public gateway URL and public spectator URL were previously placeholders; both are now live. Local execution (sections G, SP) covers the same code paths and works without network access to the hosted site.
- Judge wallet keys are never in the repo. They are provided privately through the Devpost submission. If a key does not work (insufficient gas after the judging period starts), contact the submitter through Devpost.
- Chips are play-money testnet tokens. They have no cash value and cannot be redeemed. Free `refill()` is available after any bust (60-second cooldown, no payment).
- Base Sepolia test ETH is free from multiple faucets. The Google Cloud Web3 faucet to Ethereum Sepolia followed by the official bridge to Base Sepolia is the route with the most reliable availability.
