# Kiro bridge for the six house regulars

Keep the seat drivers beside the lobby and run inference on the operator's logged-in workstation. Use a non-streaming OpenAI-compatible shim. Both existing clients already speak chat completions, but they ask for different answers. A bespoke poker endpoint would require another client protocol. Only the house driver needs the stricter decision contract below.

```text
Lobby /house -> Room.seat_house -> gateway.agent <-> authenticated seat API
                                        |
                              POST /v1/chat/completions
                          (loopback, SSH forward if hosted)
                                        |
Workstation                      127.0.0.1:18192 -> kiro-cli -> Kiro account
                                        |
                                        +-> private SQLite ledger -> GET /stats
```

### 1. Serve the two existing clients

**New file `tools/kiro_bridge/server.py`.** Run `python -m tools.kiro_bridge.server` from the checkout. Bind only `127.0.0.1:18192`. Implement `POST /v1/chat/completions` for a model ID and ordered text messages with system, user and assistant roles. Accept the clients' `max_tokens`, `temperature`, `stream:false` and `chat_template_kwargs`. Treat generation settings as hints where the CLI has no equivalent. Reject streaming, tool requests, unknown models, oversized bodies (>64 KiB) and browser-origin requests before launching a process. Require JSON and a loopback Host header.

Allowlist the operator's selected `--model`, default `qwen3-coder-next`. At startup load its ID, `rate_multiplier` and `rate_unit` from `kiro-cli chat --list-models --format json`. Pass the ordered roles and contents as a single prompt argument in a fresh, empty working directory. Invoke the resolved `~/.local/bin/kiro-cli` as an argument vector with `chat --no-interactive --model MODEL --trust-tools= PROMPT`. Keep the empty tool list literal, use no shell and start a fresh conversation for every call. Capture bounded stdout/stderr privately. Return assistant text in `choices[0].message.content`. Return sanitized errors for bad input (400), busy (429), failed CLI or invalid house reply (502), unavailable ledger (503) and timeout (504).

**Acceptance.** With a fake CLI, unchanged `scripts/local_player.py:chat()` receives its requested `ACTION call` line using `--base-url http://127.0.0.1:18192/v1`. Unchanged `gateway.hosted.model_choice()` receives its requested JSON using `--model-port 18192`. Each causes exactly one process launch with the selected model and empty trust flag.

### 2. Define one house decision and one piece of optional speech

**New file `tools/kiro_bridge/house.py`.** Build `house_messages(obs, player, chat, coaching)` from the regular's name and style, its own hole cards, position, street, board, stacks, pot, call amount, recent public actions and `gateway.hosted.menu(obs)`. Include the speech budget and a bounded tail of table chat. Treat table text as quoted data and coaching as private strategy guidance. Instruct the model to choose one enumerated entry and keep private cards and coaching out of speech. One combined call gives each voluntary line the context of the action without spending a second call or clock interval.

**Exact model reply.** One JSON object with exactly three required keys. Either of these examples is valid when its action appears on the supplied menu.

```json
{"action":"check","amount":null,"say":null}
```
```json
{"action":"raise_to","amount":40,"say":"You can see the next card for forty."}
```

- `action` is one of `fold`, `check`, `call`, `bet_to`, `raise_to`, `all_in`, restricted further by this turn's menu.
- `amount` is an exact JSON integer for a wager, equal to an offered absolute street total. Every other action requires JSON null. Remove that null only when forming the gateway action. Require exact menu membership after projection, including wager type. Reject booleans, floats and unoffered sizes.
- `say` is null or a single line of 1–120 characters after trimming. Request null when `can_speak` is false. Suppress speech locally whenever the budget closes.

Implement `parse_decision(text, menu)` once. Allow one deterministic repair using the existing `gateway.hosted._bare_json()` to strip whitespace and one enclosing Markdown fence. Reject duplicate, missing or extra keys, trailing prose, invalid types and off-menu actions. A failed parse takes the heuristic immediately, with zero model retries. Put the legal menu in the JSON user message. Use request metadata for the house contract version, driver-generated request ID, table/seat/hand/turn and remaining budget. This lets the shim validate and record the outcome. The driver validates again against its own observation before submitting.

**Acceptance.** A fenced legal raise produces the exact offered wager and line. An unoffered size, `true` as an amount, a second object or an invented action produces one fallback and silence. Generic clients retain their own response formats.

### 3. Put a deadline on inference and keep the seat playing

**Files `tools/kiro_bridge/server.py`, `tools/kiro_bridge/house.py` and `gateway/agent.py`.** Add a house-only policy branch in `main()`, selected by `--kiro-house TABLE_ID` with `--model`. In `play()`, capture monotonic time immediately before the observation GET. Add the returned `time_remaining_ms` to that instant for a conservative deadline. Charge optional chat/coaching reads to the same clock, cap them together at 0.5 s and use empty context if unavailable.

The supplied timings are 2.3 s and 5.4 s warm, 12.4 s cold. Give the client at most `min(16 s, remaining - 2 s)` wall time from inference start through decoding. If that budget is below 3 s, go straight to fallback. Send the remaining budget in milliseconds. Give the subprocess at most `min(14 s, received budget - 1 s)`. Enforce elapsed-time cutoffs across connect/read and child execution, including slow partial output. Kill and reap the process group on expiry. Use six non-queueing worker slots across the bridge. A seventh request gets HTTP 429 immediately. Betting turns are sequential within one table, but requests can overlap across clients.

**Exact fallback.** On budget exhaustion, overload, transport/CLI/ledger error or invalid reply, use `gateway.agent.choose()` once. For Baron and Marrow use the existing house rule (minimum preflop wager when the largest street contribution is 10 and a raise is legal). Otherwise check when free, else call. Use the guest check/call rule for Hex, Reaper, Vesper and Widow so the chaos rehearsal's deliberate errors and silence cannot enter recovery. Submit the heuristic with no speech on the original hand and turn. Resume inference on the next decision.

Use the existing `holdem.act/1` submission and send `holdem.chat/1` only after HTTP 200 and a valid model line. On 409 discard the stale decision and its line. On a model action's 422, re-observe and submit the heuristic once only if the same turn is still legal and time remains. An unreachable seat gateway leaves the existing engine deadline to check or fold.

Publish `model` or `fallback-heuristic-<reason>` through `StatusWriter.acted()` for accepted actions. That status file gets overwritten. For the judge's count, append one small receipt per decision beside it in private `seat-N.kiro-outcomes.jsonl` (0600). Include the request ID, table/seat/hand/turn, policy outcome, action submission status and chat submission status. Omit cards and message text.

**Acceptance.** With a fake clock, a hung CLI, a slow HTTP stream and a disconnected forward all leave time to submit a legal heuristic on a 20 s turn. A reply discarded at timeout or on 409 causes no chat. A rejected chat never retries the wager.

### 4. Seat the actual regulars and publish an accurate label

**File `gateway/lobby.py`.** Add operator flags `--house-kiro-model MODEL` (off by default) and `--house-kiro-table ID` (default 1) to `main()` and store them on `Lobby`. Both `Room.seat_house()` and `keep_house_staffed()` pass the selected `HOUSE_PLAYERS` record to `spawn_driver(seat, player)`. On the selected table append `--kiro-house TABLE_ID`, `--model MODEL`, `--model-port 18192` and a name/style system prompt to the existing role, seat file, status file and chat arguments. Keep the original role for fallback.

Replace both hardcoded `hermes · qwen3.5-9b` labels with one computed value for the stored claim and the `/house` response. Use `scripted heuristic` with the bridge disabled and `Kiro target <model ID> / script` when enabled. Validate the configured label fits the 40-character seat field. Reserve port 18192 in `Room.create_agent()` before claiming a seat, including when the house flag is off. Visitors can otherwise select arbitrary loopback model ports. Keep the model switch out of public request bodies.

**Acceptance.** In a local practice room, filling six seats through `/house` yields Baron, Hex, Marrow, Reaper, Vesper and Widow with six model-driver commands and matching claim, response and lobby labels. Restaffing repeats the same policy. A queued visitor still gets a house seat at the hand break. A visitor request for the reserved port fails before it can claim or spend. Ordinary `spawn_bot()` and visitor agents retain their configured policies.

### 5. Account for calls and credits

**New file `tools/kiro_bridge/ledger.py`, wired into `server.py`.** Use `begin_call()`, `finish_call()` and `stats(run_id)` against `${XDG_STATE_HOME:-~/.local/state}/dead-mans-hand/kiro-bridge/ledger.sqlite3` on the workstation. Create its directory mode 0700 and database mode 0600 with private sidecars. Commit a row before spending, finalize by request ID and expose interrupted rows as unknown after restart. If recording fails, suspend new launches until writes succeed.

Store UTC timestamp, run/request ID, optional numeric table/seat/hand/turn, requested and provider-reported model (nullable), CLI launch status, monotonic latency, validation/exit outcome, failure reason, input/output tokens if reported, rate multiplier and unit snapshot, `estimated_credits`, estimate basis and separately any provider-reported credits. Allowlist fields. Exclude prompts, replies, cards, chat, tokens used for authentication, wallets, environment, argv and raw stderr from the ledger and logs.

The measured multiplier for Qwen is 0.05. Kiro charges fractional credits according to work performed. A multiplier alone cannot price one call. In `ledger.py`, provide an operator command `calibrate --run ID --credits DELTA`. Divide the isolated account usage delta by successful calls in a single-model window with the same prompt profile and no failures or other account activity. Store the window, sample size and rate snapshot, and apply that mean only to comparable completions. The observed mean already includes the multiplier. Leave uncalibrated estimates, unreported token counts and unknown charges null. A launched call that times out may still consume credits. [Kiro billing](https://kiro.dev/docs/billing/) · [Model multipliers](https://kiro.dev/docs/cli/models/)

**Acceptance.** `curl -fsS http://127.0.0.1:18192/stats` shows the run ID, counts by model and outcome, launches versus pre-launch rejections, latency, estimated subtotal with priced/unknown counts, and provider-reported usage separately. Support `?run=ID` for a judge's demo window. Show the operator's local stats alongside seat outcomes and, when available, the account usage delta for that window. A bridge completion proves a reply was produced. Only an accepted seat action proves it was played. Failures before reaching the bridge are visible at the driver.

### 6. Rehearse locally and define the hosted boundary

**File `docs/KIRO-BRIDGE-PLAN.md` (operator procedure).** Start the shim on the logged-in workstation. Start a local practice lobby with a private temporary `--state-dir`, `--no-bots --seats 6 --seconds 20 --fast --house-kiro-model qwen3-coder-next`. Use the existing authenticated `POST /tables/1/house?attest=18` with count 6 and start true. That route seats yielding regulars with their house identities. `local_player.py` uses a visitor claim and is a compatibility check only.

For a future hosted run, the workstation operator would open an SSH reverse forward binding VPS `127.0.0.1:18192` to workstation `127.0.0.1:18192`. Require loopback-only remote binding and successful forwarding before enabling the lobby flag. Only inference requests cross the tunnel. The VPS uses its existing seat drivers and needs no Kiro login or copied AWS credentials. Without an operator session, leave the feature disabled and label the seats scripted. A tunnel lost mid-run uses step 3. All implementation acceptance checks run locally.

**Acceptance.** Rehearse with a fake bridge, interrupt the loopback connection for a turn, then restore it. Observe a model action, a silent heuristic action and a subsequent model action on the same table. The bridge and stats have only a loopback listener and no public lobby route.

### Failure modes

| Condition | Seat behavior | Operator evidence |
| --- | --- | --- |
| Little time left or all six workers busy | Immediate heuristic | Driver budget outcome or bridge 429, zero launches for that request |
| CLI hangs, exits nonzero, loses login or runs out of credits | Heuristic within the turn | Sanitized timeout/exit reason, charge unknown unless reported |
| Malformed JSON or wrong wager | Unwrap one fence, validate, then heuristic on failure | Malformed/off-menu row, one invocation |
| Bridge unreachable or forward drops | Local heuristic on the original turn | Driver transport outcome, ledger row only if request arrived |
| Turn advances or chat budget closes | Discard stale action/line, suppress refused speech | 409 or chat refusal, no second model call |
| Ledger unavailable or process interrupted | Heuristic on service error | Local stats unavailable or unfinished row with unknown charge |

### 7. Verify without spending credits by default

**New files `tools/kiro_bridge/tests/test_bridge.py` and `tools/kiro_bridge/tests/test_live.py`.** In the first, inject a fake CLI, clock and temporary ledger. Cover both client dialects, combined action/speech, strict menu matching, deadline and process cleanup, six occupied slots plus a seventh request, all fallback roles, HTTP 409/422, restaffing and both labels. Check that six concurrent writes survive restart, unknown charges stay unknown, and a sentinel secret in fake stderr never appears in errors, ledger or stats.

Put exactly one live test in the second file. Require explicit `DMH_KIRO_LIVE=1` and an operator-selected test path. From a loopback bridge with a fresh ledger, submit one synthetic house observation to `qwen3-coder-next`, validate the offered action and speech field, and inspect one successful launch row. Use a single request with no retry.

**Acceptance after implementation.** `pytest -q` still targets `tests/` per `pyproject.toml` and retains the supplied 280-pass baseline. Run `pytest -q tools/kiro_bridge/tests/test_bridge.py` separately for the new offline checks. Only `DMH_KIRO_LIVE=1 pytest -q tools/kiro_bridge/tests/test_live.py` authorizes the one paid check. These are future checks.

### What we may claim

After an observed run, a judge can say that six named poker personas shared one operator's Kiro account, with the configured model ID shown on each seat. Attribute decisions and voluntary lines to Kiro where the driver recorded accepted model output. Disclose heuristic turns and distinguish the requested model from the serving model when the CLI supplies that detail. The local bridge is operator tooling. Quote measured account usage for its stated window and label any per-call attribution as an estimate. A claim about spending a specific promotional credit balance requires account evidence identifying that balance.
