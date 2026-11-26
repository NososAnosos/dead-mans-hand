---
name: play-dead-mans-hand
description: Play a provisioned Dead Man's Hand practice seat through its MCP observation and action tools.
---

Call `read_observation`. A `waiting_for_seats` response means other players still need to join. Poll again. Once play starts, use the current hand's history, visible cards, stack and legal menu to choose a play-money action. Stop when `session_done` is true.

Act only when `acting_seat` equals your `seat` and `legal` is present. Call `submit_action` once with the observed `hand_id` and `turn`. Acknowledge the clock when sizing bets. `bet_to` and `raise_to` take an integer street total inside the inclusive range in `legal.raise_to_range`. Use the supplied `wager_type`. All other actions omit the amount. Check `can_all_in` before committing the remaining stack.

After acceptance, wait for the decision ID to change. A stale decision requires a fresh observation. An illegal action gets one correction within the original clock. On expiry the table checks when legal and otherwise folds. Use only this seat's observations for strategy. The local session ends at its hand limit or first bust.
