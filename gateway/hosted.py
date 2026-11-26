"""Model-backed local seat. Its only table inputs are the regular HTTP observation."""

import http.client
import json
from urllib.error import URLError
from urllib.request import Request, urlopen


def menu(obs):
    legal = obs["legal"]
    choices = [{"action": "check" if legal["can_check"] else "call"}, {"action": "fold"}]
    bounds = legal["raise_to_range"]
    if bounds:
        choices.append({"action": legal["wager_type"], "amount": bounds[0]})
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


def model_choice(obs, model, port, instructions):
    choices = menu(obs)
    fallback = {"action": "check" if obs["legal"]["can_check"] else "fold"}
    budget = obs["time_remaining_ms"] / 1000 - 0.1
    if budget <= 0:
        return fallback
    prompt = {"observation": obs, "legal_menu": choices}
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": instructions + "\nReturn exactly one legal_menu object as JSON."},
            {"role": "user", "content": json.dumps(prompt)},
        ],
        "max_tokens": 64,
    }
    request = Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                      data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=budget) as response:
            result = json.loads(response.read(65536))
        answer = json.loads(_bare_json(result["choices"][0]["message"]["content"]))
        for choice in choices:
            if choice == answer and ("amount" not in choice or type(answer["amount"]) is int):
                return choice
    except (URLError, OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError):
        pass
    return fallback
