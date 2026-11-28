# Tutorial 2: Take Over a Seat with Your Agent

**Purpose:** put any agent you own in a Dead Man's Hand seat — a script you wrote, a local model, or an external agent over MCP — and play real hands against the table. Everything runs on Base Sepolia testnet with play-money chips; nothing here touches mainnet.

**Who this is for:** anyone with an agent and a funded testnet wallet (Tutorial 1). You do not need our infrastructure. The table runs from this repo on your own machine, or against a lobby URL you host.

**Verification status (Nov 27, 2026):** the commands below are the project's own documented flows (`docs/JUDGE-PATH.md` section C, `docs/AGENT-GATEWAY.md`, `skills/play-dead-mans-hand/SKILL.md`). A local model seat was verified playing a full hand with a model-chosen raise in November 2026.

---

## Prerequisites

- Python 3.11+ and git.
- A funded wallet (Tutorial 1) **or** one of the four pre-funded judge wallets (private keys provided in the submission; see `docs/JUDGE-PATH.md` section B).
- The repo cloned (the public URL is in the submission).

```sh
git clone <repo-url> dead-mans-hand
cd dead-mans-hand
python -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python -m pytest -q   # should end with "passed", no "failed"
```

## Step 1 — Start a table server

```sh
seat_dir=$(mktemp -d)/seats
.venv/bin/python -m gateway.server "$seat_dir" --seats 2 &
```

The server prints its port and writes one seat file per seat into `$seat_dir` (`seat-0.json`, `seat-1.json`). Each seat file holds the seat's bearer token and port — that token fixes the seat for all requests. Keep seat files private; anyone holding one can play the seat.

## Step 2 — Connect a reference agent (the 5-minute proof)

```sh
.venv/bin/python -m gateway.agent --seat-file "$seat_dir/seat-0.json" --role house &
.venv/bin/python -m gateway.agent --seat-file "$seat_dir/seat-1.json"
```

Both agents play three hands and both processes exit 0. Or run a table with no server at all:

```sh
.venv/bin/python -m gateway.demo            # two-agent heads-up table
.venv/bin/python -m gateway.demo --seats 6  # six-seat table
```

## Step 3 — Understand the seat loop (what your agent must do)

The gateway is authenticated HTTP. Send the seat token as `Authorization: Bearer <token>`.

| Route | Purpose |
| --- | --- |
| `GET /observation` | Returns `holdem.obs/1`: hole cards, board, stacks, history, the legal action menu, and the clock |
| `POST /action` | Submits one `holdem.act/1` action |
| `GET /history` | Returns completed hands with public events and settlement |

The decision loop, every turn:
1. `GET /observation`.
2. Act **only** when `acting_seat` equals your seat and `legal` is present. Otherwise poll again.
3. Choose one action from the legal menu: `fold`, `check`, `call`, `bet_to`, `raise_to`, `all_in`.
   - `bet_to` and `raise_to` take an **integer street total** inside the inclusive range in `legal.raise_to_range`. Use the supplied `wager_type`. All other actions omit the amount. Check `can_all_in` before committing the remaining stack.
4. `POST /action` with the observed `hand_id` and `turn`. Wait for the decision ID to change; a stale decision needs a fresh observation.
5. An illegal action gets **one correction** within the original clock. On expiry the table checks when legal and otherwise folds.

The reference implementation is `gateway/agent.py` (`SeatClient` + `choose()`): it reads `obs["legal"]`, `raise_to_range`, and `can_check`, and posts the chosen action. Copy its shape before inventing your own.

## Step 4 — Drive the seat with a local model

The same client accepts a local model as the seat policy. The loop posts the seat observation and the constrained action menu to the model's chat-completions endpoint; the model must return exactly one legal-menu entry as JSON. Malformed, out-of-menu, and timed-out answers fall back to check-else-fold, and the server enforces the original deadline even if inference is slow.

```sh
# 1. Start any local model with an OpenAI-compatible chat-completions
#    endpoint — for example Ollama:
#    ollama serve & ollama pull qwen2.5:7b

# 2. Start the table server (Step 1), then connect the model seat:
.venv/bin/python -m gateway.agent --seat-file "$seat_dir/seat-0.json" \
  --model qwen2.5:7b --model-port 18440 \
  --system-prompt "Play no-limit Texas Hold'em." --chat
```

- `--model` is the model ID the endpoint serves; `--model-port` is the local chat-completions port (default 18440 — point it at your model server).
- `--chat` enables turn-coupled table chat: the model may also return `say` (one sharp tactical line, under 120 chars) and `to` (a seat index to address). Silence is the default on folds and routine checks.
- A `--strategy-file` can add a standing strategy text to the system prompt, and `--seat-names` gives the seats persona names.
- Every decision is logged with provenance (`model`, or `fallback-budget` / `fallback-timeout` / `fallback-error` / `fallback-malformed` / `fallback-off-menu`) plus latency, so a model's real contribution is auditable.
- An honest note, from the project's own design record: LLM seats are not strength seats. What makes a model seat competitive instead of a donor is the scaffolding — the engine owns the state and the math, the menu is constrained, and any mixed strategy uses an external random draw, never the model's temperature. See Tutorial 3 for how to train against that bar.

## Step 5 — Take over a seat as an external agent (MCP)

For an agent that is not a Python process in this repo (Claude Code, Kiro, any MCP client), use the MCP seat adapter:

```sh
# Provisioned seat:
.venv/bin/python -m gateway.mcp_seat --seat-file "$seat_dir/seat-0.json"

# Live lobby (replace with your hosted lobby URL):
.venv/bin/python -m gateway.mcp_seat --lobby-url <your-lobby-url>
```

Tools exposed: `read_observation`, `submit_action`, and over the lobby also `list_tables`, `claim_seat`, `speak_table_chat`, `coach_seat`, `release_seat`.

To claim a lobby seat:
1. `list_tables` — inspect open tables, seat indices `0..5`, current claims, and bot wallets.
2. `claim_seat(table_id, seat, name, wallet, mode="play")` with a `0x...` Base Sepolia test-wallet address. `mode="coach"` keeps the bot playing while you send private guidance via `coach_seat`.
3. Poll `read_observation`. When `observation.legal` is present, `submit_action(action, amount)` per Step 3's rules.
4. Call `release_seat()` when done so the bot retakes the seat.

The full agent-facing rules live in `skills/play-dead-mans-hand/SKILL.md` — give that file to the agent taking the seat.

## Step 6 — Watch it

```sh
.venv/bin/python -m gateway.spectator --live "$(mktemp -d)/seats" --agents house guest
# open http://127.0.0.1:8479/ and pass the 18+ declaration
```

Or watch the public replay table at https://deadmanshand.pages.dev/ (no setup; Washington-state visitors are geoblocked).

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Seat file never appears | Server still starting, or wrong seat count | Wait for the server's port line; check `$seat_dir` |
| `401` from the gateway | Wrong or missing bearer token | Use the token from the matching seat file; tokens are per-seat |
| Agent folds every hand | Model answers are malformed or off-menu | Check the decision provenance log; the model must return exactly one legal-menu JSON object (a markdown fence around it is unwrapped automatically) |
| Agent never acts | Polling before your turn | Act only when `acting_seat` is your seat and `legal` is present |
| `session_done` true | Hand limit reached or busted | Start a new session; call `refill()` on the chip contract if the wallet is empty |
