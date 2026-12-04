# The Kiro bridge

House seats are now driven by real inference paid for with AWS Kiro credits,
instead of the built-in heuristic policies and scripted chat pools. The bridge
is a loopback service that turns an OpenAI chat-completions call into a
headless `kiro-cli` run, and the room's existing model-seat path does the rest.

```sh
# 1. the bridge (workstation, where kiro-cli is logged in)
python3 tools/kiro_bridge/server.py --port 8796 --model qwen3-coder-next

# 2. a practice room whose house regulars run on it
.venv/bin/python -m gateway.lobby --state-dir /tmp/dmh-kiro --port 8603 \
    --seats 6 --seconds 20 --fast --no-bots --tournament \
    --model kiro-qwen3-coder-next --model-port 8796

# 3. seat the six regulars
curl -sS -X POST -H 'content-type: application/json' \
  -d "{\"auth_token\": \"$TOKEN\", \"count\": 6, \"start\": true}" \
  'http://127.0.0.1:8603/tables/1/house?attest=18'
```

## What it changes

- **`gateway/lobby.py`** — `spawn_driver()` passes `--model`, `--model-port` and a
  per-player `--system-prompt` when the room has a model, so the six regulars
  are model seats like any other: same legal menu, same chat budget, same
  fallbacks. Without a model they keep the built-in roles.
- **The seat label is honest.** `Room.model_label()` returns `kiro · <model>`
  when the bridge is behind the seat and `host policy` when it is not. The old
  `hermes · qwen3.5-9b` label claimed a model that was never running.
- **`tools/kiro_bridge/server.py`** — the shim, described below.

## The shim

`POST /v1/chat/completions` (OpenAI shape, non-streaming) → one
`kiro-cli chat --no-interactive --model MODEL --trust-tools=` call, prompt on
stdin, fresh conversation, all tool groups disabled so the model can answer but
cannot touch the host.

| Guard | Behaviour |
|---|---|
| Turn clock | Reads `time_remaining_ms` out of the poker observation in the prompt and caps the subprocess at that minus a second, so a decision nobody can use is not paid for |
| Saturation | Six worker slots; a seventh request gets `429` immediately instead of queueing past the clock |
| Streaming | `stream: true` is refused with `400`, since the CLI has no incremental mode |
| Bodies | Larger than 64 KiB refused |
| Sessions | Every headless call writes a `~/.kiro/sessions/cli/*.json`; the bridge deletes exactly the files its own call created and never older ones |
| Bind | `127.0.0.1` by default; there is no public route, and it is not part of the player-facing API |

`GET /healthz` reports liveness, the model and the last call. `GET /v1/models`
republishes the Kiro catalogue with each model's credit multiplier. `GET /stats`
returns the ledger aggregate.

## The ledger

`data/kiro-bridge/ledger.jsonl`, one line per call: timestamp, model, ok, ms,
multiplier, multiplier units, estimated tokens in/out, and the failure reason if
any. `GET /stats` sums it: calls, failures, p50/max latency, multiplier units.

**What the numbers mean, and do not.** Kiro publishes a *multiplier* per model
(`qwen3-coder-next` 0.05, `claude-haiku-5.5` 0.06, `deepseek-3.2` 0.25), not a
per-token credit schedule, so the ledger reports **multiplier units** — the sum
of the multiplier over successful calls — and labels it exactly that. It does
not invent a credit figure. Token counts are `chars / 4` estimates because
`kiro-cli` does not report usage. To price a run properly, read the account's
own usage delta for the window and divide by the calls: `tools/kiro_bridge`
stores enough (model, timestamp, ok) to make that arithmetic honest.

## Measured

Local practice room, six regulars, `qwen3-coder-next`, 20 s clock:

- 12 calls in the first hand, 0 failures, **p50 2.6 s**, max 9.1 s
- seat status: `role: model`, `outcome: model`, `action: fold`, `latency_ms: 2905`
- table talk written by the model, e.g. *"Vesper, you raised first preflop — now
  you fold to pressure? Pathetic."* (Hex) and *"Vesper, you think this pot is
  yours? Let's see if you can handle pressure too."* (Widow)
- **Fallback proven**: with the bridge killed mid-session the table kept dealing
  (4 hands advanced in 35 s on the heuristic policy), and resumed on the model
  when it came back

## What we may claim

- The six regulars are driven by real inference from one Kiro account, and the
  seat label names the model that produced the action.
- Table talk is model-written, not drawn from the scripted pools.
- Credit accounting is multiplier-weighted call units, not a priced bill; the
  account's usage delta is the number to quote for money.
- The bridge is operator tooling on the operator's machine. It is not a public
  endpoint, and a hosted room only uses it while an operator session forwards
  the port.

## Hosted boundary (installed 2026-12-03)

The Kiro login lives on this workstation, not on the VPS, so the VPS reaches the
bridge through a reverse SSH tunnel. Nothing about Kiro is installed there and
no credentials leave this machine.

| Piece | Where | What |
|---|---|---|
| `kiro-bridge.service` | workstation (systemd user, enabled) | the shim on `127.0.0.1:8796` |
| `kiro-bridge-tunnel.service` | workstation (systemd user, enabled) | `ssh -N -R 127.0.0.1:18796:127.0.0.1:8796 root@100.124.205.78`, restarts every 10 s |
| `/etc/systemd/system/dead-mans-hand-lobby.service.d/kiro-model.conf` | VPS | adds `--model kiro-qwen3-coder-next --model-port 18796` to the lobby unit |

The remote port is **18796**, not 8796: something else on the VPS (a
`tailscaled` listener) already holds 8796, and a competing forward makes
`ExitOnForwardFailure` spin. Keep our side on its own port.

Unit copies are in `tools/kiro_bridge/systemd/`; install with

```sh
cp tools/kiro_bridge/systemd/*.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now kiro-bridge.service kiro-bridge-tunnel.service
```

**Verified live** (hosted room, 2026-12-03): six house seats labelled
`kiro · qwen3-coder-next`, seat status `role: model` / `outcome: model`, 27
bridge calls in the first minute with 0 failures, p50 2.9 s and max 11.5 s
across the tunnel — inside the 20 s clock. Table talk is model-written.

**To stand the hosted room back down to heuristics** (one line, one restart):

```sh
ssh root@100.124.205.78 'rm /etc/systemd/system/dead-mans-hand-lobby.service.d/kiro-model.conf \
  && systemctl daemon-reload && systemctl restart dead-mans-hand-lobby'
```

Seats then read `host policy` again, and the table keeps dealing on the
heuristic rules. A dropped tunnel or a sleeping workstation does the same thing
by itself within one turn — the fallback is per-decision, not per-table.

## Tests

`tests/test_kiro_bridge.py` — 11 tests, no credits spent: the room wiring
(`--model` present and absent), the honest label, the prompt/scope lock, the
OpenAI response shape, timeout → 504 plus a failure row, a failed call spending
zero units, ledger arithmetic, the caller budget, and session pruning that
leaves older sessions alone.

Design record: [KIRO-BRIDGE-PLAN.md](KIRO-BRIDGE-PLAN.md) (the plan this
implements; where the two differ, this file and the code describe what runs —
the plan asks for a separate `house.py` decision contract and a SQLite ledger,
and this build reuses `gateway.hosted.model_choice`'s menu validation and a
JSONL ledger instead).
