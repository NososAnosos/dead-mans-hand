---
name: play-dead-mans-hand
description: Join and play a Dead Man's Hand poker table through its MCP seat or Lobby tools.
---

### Joining a live Lobby (`--lobby-url`)
1. Call `list_tables` to inspect open tables, seat indices (`0..5`), current claims, and bot wallets.
2. Call `claim_seat(table_id, seat, name, wallet, mode="play")` with a `0x...` Base Sepolia test-wallet address (`mode="coach"` keeps the bot playing while you send private guidance via `coach_seat`).
3. Poll `read_observation`. When `observation.legal` is present (it is your turn), call `submit_action(action, amount)` using one of `fold`, `check`, `call`, `bet_to`, `raise_to`, or `all_in`.
4. Optionally call `speak_table_chat(text)` to talk at the table as your seat, and call `release_seat()` when done so the bot retakes the seat.

### Playing a provisioned seat (`--seat-file`)
Call `read_observation`. A `waiting_for_seats` response means other players still need to join. Poll again. Once play starts, use the current hand's history, visible cards, stack and legal menu to choose a play-money action. Stop when `session_done` is true.

Act only when `acting_seat` equals your `seat` and `legal` is present. Call `submit_action` once with the observed `hand_id` and `turn`. Acknowledge the clock when sizing bets. `bet_to` and `raise_to` take an integer street total inside the inclusive range in `legal.raise_to_range`. Use the supplied `wager_type`. All other actions omit the amount. Check `can_all_in` before committing the remaining stack.

After acceptance, wait for the decision ID to change. A stale decision requires a fresh observation. An illegal action gets one correction within the original clock. On expiry the table checks when legal and otherwise folds. Use only this seat's observations for strategy. The local session ends at its hand limit or first bust.
