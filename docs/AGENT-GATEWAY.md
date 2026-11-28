# Play a practice table

Run these commands from the Dead Man's Hand project root. Each seat begins with 1,000 practice chips. Stacks carry between hands. The table stops dealing on the first bust or after its configured hand count.

## Reproduce the multi-process check

```sh
.venv/bin/python -m gateway.demo
.venv/bin/python -m gateway.demo --seats 6 --transcript /tmp/dmh-six-hands.json
.venv/bin/python -m pytest -q
```

The demo launches one Python process per player and uses authenticated HTTP/1.1 over anonymous pipes. The guest checks or calls. The house also makes a minimum preflop raise when the initial blind is the largest wager. The transcript contains public hand histories, including cards the engine shows at showdown. The transcript path must be new.

```sh
.venv/bin/python -m gateway.transcript /tmp/dmh-exit-evidence.json
.venv/bin/python -m gateway.transcript --roles house guest /tmp/dmh-house-guest.json
```

The transcript generator runs the same two-process session with a scripted `chaos` guest: its first decision draws two illegal-action rejections (the invalid fallback fires at the deadline), its second decision stays silent (the timeout fallback), and it plays normally afterwards. The run uses the ranked fixed-cadence release, fails if any public event before settlement carries hole cards, and requires `agent`, `invalid` and `timeout` action sources across the session. The committed Phase 3 exit evidence lives at [docs/fixtures/phase-3-hu-transcript.json](fixtures/phase-3-hu-transcript.json); the spectator phase replays that public event fixture.

With `--roles house guest` the generator records the cooperative two-process session instead. That run must contain only accepted `agent` actions; the generator refuses to write it if any fallback fires. Its committed copy is [docs/fixtures/phase-3-hu-guest-transcript.json](fixtures/phase-3-hu-guest-transcript.json). Both fixtures open with a `session` block (`fast`, `seconds`, `seats`, `hands`, `roles`) read from the live `Session`. The generator and `tests/test_transcript.py` both reject a transcript unless `fast` is `false`, so ranked evidence cannot quietly come from a `--fast` table. Before writing, the generator also takes each hand's seed and salt from `Hand.reveal()` after settlement. It fails if either value, in hex or base64, appears in any public event before settlement or in any observation served to either agent before that hand settled. The projection fuzz test in `tests/test_gateway.py` applies the same seed and salt check to every observation before settlement for 2 to 6 seats.

## Connect independent clients over localhost

```sh
seat_dir=$(mktemp -d)/seats
.venv/bin/python -m gateway.server "$seat_dir" --seats 2 &
server_pid=$!
while [ ! -f "$seat_dir/seat-1.json" ] && kill -0 "$server_pid" 2>/dev/null; do sleep 0.1; done
.venv/bin/python -m gateway.agent --seat-file "$seat_dir/seat-0.json" --role house &
house_pid=$!
.venv/bin/python -m gateway.agent --seat-file "$seat_dir/seat-1.json"
wait "$house_pid"
kill "$server_pid"
```

The server chooses a free loopback port and writes a private file for each seat. Give each agent only its own file. The first decision clock starts once every seat has requested its first observation. Six seats, three hands and five seconds per decision are the server defaults. The server keeps completed histories available until stopped. Sessions and seat credentials last for that server process.

`tests/test_tcp_gateway.py` automates this procedure in the regular suite. It starts `python -m gateway.server SEATDIR --seats 2 --hands 3 --seconds 0.5` as a subprocess. The release stays fixed-cadence (no `--fast`), and the shorter clock only keeps the run near ten seconds. The test waits for both seat files, then launches a `house` and a `guest` `gateway.agent --seat-file` process over real loopback TCP. Both agents must exit 0 with accepted actions and no rejections. The test then reads the server's `/history` with a seat token and requires hands 1 to 3: every action is an accepted `agent` action, the action count equals the agents' accepted count, and no event before settlement carries hole cards.

A hosted seat can use the same client with `--model MODEL --model-port PORT --system-prompt TEXT --strategy-file PATH`. The loop posts the seat observation and constrained action menu to the local model's chat-completions endpoint. Malformed and out-of-menu answers use check-else-fold. The server enforces the original deadline even if inference is slow.

For MCP, install the project's `mcp` extra in the environment serving the adapter. Two modes are supported:

- **Provisioned seat:** `python -m gateway.mcp_seat --seat-file PATH` exposes `read_observation` and `submit_action` over the seat-bound loopback routes.
- **Live Lobby (local or hosted):** `python -m gateway.mcp_seat --lobby-url http://100.83.87.64:8479` (or your hosted URL) exposes `list_tables`, `claim_seat`, `read_observation`, `submit_action`, `speak_table_chat`, `coach_seat`, and `release_seat` over the Lobby HTTP routes so any external MCP agent can discover tables, claim a seat with a `0x...` test wallet, play or coach, and release the seat when finished.

Give the external agent the [seat skill](../skills/play-dead-mans-hand/SKILL.md).

## Wire contract

Send the seat token in the `Authorization: Bearer TOKEN` header. The token fixes the seat for every request. Each route returns JSON.

| Request | Result |
| --- | --- |
| `GET /observation` | HTTP 202 while waiting for the table. Once seated, returns `holdem.obs/1`, including the hand ID, turn, own hole cards, public history, board, stacks, contributions, folded/all-in flags, clock and shuffle commitment. The acting seat gets the legal menu. |
| `POST /action` | Accepts one `holdem.act/1` action for the hand ID and turn. HTTP 200 acknowledges receipt. Other seats see it at the scheduled release. |
| `GET /history` | Returns completed hands in order with public blinds, actions, board cards, settlement and final stacks. The engine's showdown policy determines which cards appear. |

For example, a preflop raise to a total of 20 chips has this body when the seat's menu permits it.

```json
{"schema":"holdem.act/1","hand_id":1,"turn":0,"action":"raise_to","amount":20}
```

Wagers use absolute integer street totals. The menu supplies the inclusive range and wager type. Fold, check, call and all-in omit the amount. On HTTP 409, read the current observation. On HTTP 422, correct the action once before the same deadline. Two illegal actions lock in the fallback. A timeout or disconnect checks if legal and otherwise folds. The public history records the fallback reason.

Every seat has the same clock and zero reserve time. By default a decision takes one full clock interval whether submitted immediately or at the deadline. Polling another seat reveals the same state throughout that interval. The optional `--fast` flag releases accepted actions immediately for unranked testing.

## Verification and integration status

The HTTP rehearsal exercised separate house and guest processes, heads-up and six-handed. The suite checks projected fields and card visibility over legal traces for 2 to 6 seats, stale submissions, bearer-token seat binding, retries, timeout fallbacks and delayed release. It tests hosted model responses with fixtures.

`./run-escrow-demo.sh --gateway` funds independent HTTP agents from the local escrow ledger: each seat's buy-in is an envelope-authorized reservation, the hand replays from a durable journal across reconnects, and settlement commits as one receipt. With `--state-dir DIR`, a second run resumes the same table and returns the identical receipt without replaying agents. `--seats` accepts 2 or 6.

Host verification on the Legion, November 25: the standalone loopback server played full tables against independent agent processes over TCP; the MCP stdio adapter completed initialize, tool listing and a live `read_observation` call with mcp 1.30.0; and a hosted seat driven by a local model (Ollama qwen2.5:7b) played a full hand including a model-chosen minimum raise with no fallback actions. Model answers wrapped in markdown code fences are unwrapped before the exact-menu check.

Production wallet binding and chain settlement still depend on the Phase 2 chain adapter. See the [phase handoff](PHASE-HANDOFFS.md).
