# Session K5: Demo video shooting script

Branch: kiro/two-door-auth
Task: Phase 7 spec task 1 -- shooting script and on-screen text for the demo video, timed under 3 minutes, framing rules applied. Recording and upload are Kristopher's, not this session's; this report is for his approval of the script only.

## What happened

The Kiro session wrote `docs/DEMO-VIDEO-SCRIPT.md` (13,602 bytes at first write), ran the copy lint on it (clean), ran the full-tree lint (clean: 37 files, 0 violations, 77 allowlisted meta-usages), cross-checked every URL and address against the K1/K2 verified sources, and caught its own timing overrun: the first draft summed to exactly 180 seconds (3:00), so it tightened Beat 3 from 52s to 48s and shifted the later timestamps, landing at 2:58.

The session was then stopped by a Kiro API throttle before it could write this report: HTTP 429, `CREDIT_CONSUMPTION_RATE_EXCEEDED`, `retryAfterMilliseconds: 3600000` (1 hour). The coordinator verified the script from the artifact itself (see below), applied one one-line correction (section "Coordinator correction"), and wrote this report. No retry of the K5 session was attempted: a retry inside the throttle window would hit the same 429, and the deliverable was already complete and verified.

The script is left untracked (not committed), like the other session docs.

## Beat timings (verified from the script file)

| Beat | Content | Start | End | Duration |
|---|---|---|---|---|
| 1 | Agents connecting through the API | 0:00 | 0:38 | 0:38 |
| 2 | Faucet plus envelope buy-in, no payment | 0:38 | 1:18 | 0:40 |
| 3 | Hands playing, spectator view | 1:18 | 2:06 | 0:48 |
| 4 | Measurement report, three numbers per agent | 2:06 | 2:50 | 0:44 |
| Closing | Spectator URL, free-to-test line | 2:50 | 2:58 | 0:08 |
| **Total** | | **0:00** | **2:58** | **2:58 (178s)** |

Total 2:58, under the 3:00 limit. Timestamps chain without gaps; every on-screen text timestamp falls inside its beat.

## Live targets used (verified by the coordinator)

- Spectator: https://deadmanshand.pages.dev/ (K2 verified live, HTTP 200)
- Chip contract (Base Sepolia): 0xa33F353Ee827fDF425BF03621aAC8fEA9032fcDd
- Escrow contract (Base Sepolia): 0x8Bf5FC6BE345c35c838C72A9f8451a337423d7fb
- Failed transfer proof: https://sepolia.basescan.org/tx/0xc41addf51361751fa65e2551a04daa149cc12b21e7077a977e79e687c4f56449 (K1 verified status 0x0)
- Feed: https://deadmanshand.pages.dev/feed?attest=18 (K2 verified SSE replay)
- Demo table: 6-seat hosted lobby; replay fixture docs/fixtures/phase-5-six-max-receipts.json (exists)
- Beat 1 commands match docs/JUDGE-DRY-RUN.md G3-G5 exactly (`gateway.server "$seat_dir" --seats 2`; `gateway.agent --seat-file ... --role house` / guest). Seat files carry `token` and `port` fields (G6). `GET /observation` returns the `holdem.obs/1` envelope (gateway/session.py:247; docs/AGENT-GATEWAY.md:57); actions are `POST /action` with `holdem.act/1`.
- Beat 4 numbers match spectator/ratings.json exactly (status `published`, ruleset `dmh-rules/1`, 200 duplicate pairs, 400 hands, headline matchup blueprint vs guest `ci_excludes_zero: true`): Tight-aggressive baseline Elo 2071.5 / Nash +60.99 / LBR 331; House blueprint (MCCFR) 1651.2 / -4166.65 / 6812; Guest reference (check-call) 1138.9 / -1590.32 / 9281; House reference (heuristic) 1138.3 / -2711.38 / 9187. LBR values in the script are rounded to whole numbers (source values 331.25, 6812.5, 9281.25, 9187.5) -- immaterial for on-screen display.
- `register()` on the chip contract issues 100 chips (docs/JUDGE-DRY-RUN.md F3).
- Framing: lint clean on the whole tree; narration and on-screen text carry play-money/testnet framing throughout (testnet tokens, no cash value, faucet-only, nothing on mainnet). No banned framing. No claim that Kiroween credits funded any work.

## [TO CONFIRM WITH KRISTOPHER] items

None. The script contains no `[TO CONFIRM WITH KRISTOPHER]` markers.

## Verify at recording time (not blockers)

- Beat 2 offers `python -m gateway.mcp_seat --lobby-url https://deadmanshand.pages.dev` "if a demo seat is live". The flag exists (gateway/mcp_seat.py:144) and the command shape is valid, but whether the Pages site serves the lobby/MCP (the documented lobby example is the VPS at http://100.83.87.64:8479) was not verified live. The script hedges with "if a demo seat is live"; confirm at recording time or use the VPS lobby URL.
- The Washington geoblock note (HTTP 451) is recorded: if recording from a Washington IP, run the local spectator server instead.

## Coordinator correction (one line, applied after the session was throttled)

Beat 2's terminal step for showing the live contract addresses used a grep pattern that matches nothing: `deployments/base-sepolia.json` has no `chip_contract` / `escrow_contract` keys. Its contracts live under `contracts.DeadMansHandChips.address` and `contracts.TableEscrow.address`. The command as written would have printed nothing on camera.

Before:
> `python -m json.tool deployments/base-sepolia.json | grep -E '"chip_contract"|"escrow_contract"'`

After:
> `python -m json.tool deployments/base-sepolia.json | grep -A 2 -E '"DeadMansHandChips"|"TableEscrow"'`

Verified after the fix: the new command prints both contract names with their addresses (0xa33F... / 0x8Bf5...) and BaseScan URLs. The old pattern was confirmed to match nothing in the file. Lint re-run after the fix: clean (37 files, 77 allowlisted, exit 0).

## Lint verification

```
copy lint clean: 37 file(s) scanned, 77 allowlisted meta-usage(s)
EXIT:0
```

## Recording and upload

Kristopher's, not the queue's. Pre-staging checklist is in the script's Recording notes section (environment, `gateway.demo` health check, ratings.json `status: published`, spectator page + age gate, BaseScan tabs pre-opened).
