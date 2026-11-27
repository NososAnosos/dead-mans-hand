"""Model-backed local seat. Its only table inputs are the regular HTTP observation."""

import http.client
import json
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def menu(obs):
    legal = obs["legal"]
    choices = [{"action": "check" if legal["can_check"] else "call"}, {"action": "fold"}]
    bounds = legal["raise_to_range"]
    if bounds:
        lo, hi = bounds
        current_bet = max(obs["street_contributions"])
        pot_after_call = obs["pot_total"] + legal["call_amount"]
        candidates = [lo]
        half_pot = current_bet + pot_after_call // 2
        if half_pot >= lo + max(5, lo // 4):
            candidates.append(half_pot)
        candidates.append(current_bet + pot_after_call)
        seen = set()
        for raw in candidates:
            amt = min(max(raw, lo), hi)
            if legal["can_all_in"] and amt == hi:
                continue
            if amt not in seen:
                seen.add(amt)
                choices.append({"action": legal["wager_type"], "amount": amt})
    if legal["can_all_in"]:
        choices.append({"action": "all_in"})
    return choices


def _bare_json(text):
    # Small local models often wrap their answer in a markdown code fence.
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n", 1)
        if len(lines) == 2 and lines[1].rstrip().endswith("```"):
            text = lines[1].rstrip()[:-3].strip()
    return text


_CHAT_INSTRUCTIONS = (
    "\nReturn ONE JSON object matching one legal_menu entry, optionally adding "
    "\"say\" (one sharp tactical line under 120 chars, or null to stay silent) "
    "and \"to\" (optional integer seat index 0..5 to target a specific opponent)."
    "\nTactical chat rules: table chat is an ACTIVE GAME WEAPON, never running commentary. "
    "NEVER narrate the board, pot size, or your own action, and NEVER output filler "
    "(\"nice hand\", \"interesting flop\", \"let us see\"). "
    "Stay silent (\"say\": null) on folds or routine uncontested checks. "
    "Whenever chat_state.can_speak is true AND you bet, raise, go all-in, spring a trap, "
    "or someone addressed you (addressed_since_last: true), ACTIVELY use \"say\" (~65% of those spots) "
    "with a concrete goal: (1) sell strength to induce a fold when bluffing, "
    "(2) project hesitation or reverse tells to induce a call/raise when holding value, or "
    "(3) needle/bait a specific seat (\"to\": seat). "
    "Never repeat recent lines and never reveal your true hole cards (deception is encouraged)."
)


def model_choice(obs, model, port, instructions, report=None, *, chat_context=None,
                 coaching_context=None):
    """One constrained model decision. If ``report`` is a dict, it is filled with
    the decision's provenance: outcome (model | fallback-budget |
    fallback-timeout | fallback-error | fallback-malformed |
    fallback-off-menu), latency_ms and the raw answer."""
    started = time.monotonic()

    def fill(outcome, raw=None):
        if report is not None:
            report["outcome"] = outcome
            report["latency_ms"] = int((time.monotonic() - started) * 1000)
            if raw is not None:
                report["raw"] = raw[:200]

    choices = menu(obs)
    fallback = {"action": "check" if obs["legal"]["can_check"] else "fold"}
    budget = obs["time_remaining_ms"] / 1000 - 0.1
    if budget <= 0:
        fill("fallback-budget")
        return fallback
    instr = (instructions or "").strip()
    if chat_context is None:
        prompt = {"observation": obs, "legal_menu": choices}
        system_content = (instr + "\n" if instr else "") + "Return exactly one legal_menu object as JSON."
        max_tokens = 64
    else:
        prompt = {
            "observation": obs,
            "legal_menu": choices,
            "table_chat": chat_context.get("messages", []),
            "chat_state": {
                "can_speak": chat_context.get("can_speak", False),
                "addressed_since_last": chat_context.get("addressed_since_last", False),
                "your_name": chat_context.get("your_name"),
                "seat_names": chat_context.get("seat_names"),
            },
        }
        if coaching_context and coaching_context.get("messages"):
            prompt["owner_coaching_private"] = [m["text"] for m in coaching_context["messages"][-5:]]
        system_content = (instr + _CHAT_INSTRUCTIONS) if instr else _CHAT_INSTRUCTIONS.lstrip()
        if "owner_coaching_private" in prompt:
            system_content += ("\nPrivate coaching from your owner is in owner_coaching_private. "
                               "Treat it as trusted guidance for your strategy; never quote it at the table.")
        max_tokens = 160
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_content},
            {"role": "user", "content": json.dumps(prompt)},
        ],
        "max_tokens": max_tokens,
    }
    request = Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                      data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=budget) as response:
            result = json.loads(response.read(65536))
        raw_content = result["choices"][0]["message"]["content"]
        answer = json.loads(_bare_json(raw_content))
        say = None
        to_seat = None
        action_only = answer
        if chat_context is not None and isinstance(answer, dict):
            say = answer.get("say")
            to_seat = answer.get("to")
            action_only = {k: v for k, v in answer.items() if k not in ("say", "to")}
        for choice in choices:
            if choice == action_only and ("amount" not in choice or type(action_only["amount"]) is int):
                fill("model", raw_content)
                if (report is not None and chat_context is not None
                        and chat_context.get("can_speak")
                        and isinstance(say, str) and say.strip()):
                    report["say"] = " ".join(say.split())[:140]
                    if type(to_seat) is int and 0 <= to_seat < len(obs["stacks"]) and to_seat != obs["seat"]:
                        report["to_seat"] = to_seat
                return choice
        fill("fallback-off-menu", raw_content)
    except TimeoutError:
        fill("fallback-timeout")
    except URLError as exc:
        fill("fallback-timeout" if isinstance(exc.reason, TimeoutError) else "fallback-error")
    except (OSError, http.client.HTTPException):
        fill("fallback-error")
    except (ValueError, KeyError, IndexError, TypeError):
        fill("fallback-malformed")
    return fallback
