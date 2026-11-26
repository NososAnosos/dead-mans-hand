"""Blueprint-backed gateway policy: sample the average strategy with a CSPRNG
and log (infoset, distribution, draw, action) for Phase 6 on every decision.

Public wager events map back onto the abstract history as: fold -> f,
check/call -> c, all-in -> a, any other bet or raise -> p. An opponent line
the blueprint never trained (for example a min-raise) produces an unseen
infoset, which falls back to check/call — the documented off-tree behavior.
"""

import json
import random

from solver.abstraction import bucket, menu
from solver.blueprint import STREET_CODE

_LABELS = {"fold": "f", "check": "c", "call": "c", "all_in": "a", "bet_to": "p", "raise_to": "p"}


class BlueprintPolicy:
    def __init__(self, blueprint, log_path=None, rng=None):
        self.blueprint = blueprint
        self.rng = rng or random.SystemRandom()  # CSPRNG; the seed is never public state
        self.log = open(log_path, "a") if log_path else None

    def _abstract_history(self, obs):
        return [_LABELS[e["action"]] for e in obs["history"]
                if e["type"] == "action" and e["street"] == obs["street"]]

    def __call__(self, obs):
        legal = obs["legal"]
        actions = menu(legal["can_check"], legal["call_amount"], legal["raise_to_range"],
                       legal["wager_type"], legal["can_all_in"], obs["pot_total"],
                       max(obs["street_contributions"]))
        labels = [label for label, _ in actions]
        board = obs["board"] if obs["street"] != "preflop" else []
        hist = "/".join(self._abstract_history(obs))
        key = f"{STREET_CODE[obs['street']]}:{bucket(obs['hole_cards'], board)}:{hist}"
        trained = key in self.blueprint.ssum
        sigma = self.blueprint.strategy(key, labels)
        self.report = {"outcome": "blueprint" if trained else "fallback-off-tree"}
        draw = self.rng.random()
        acc = 0.0
        choice = len(labels) - 1
        for i, p in enumerate(sigma):
            acc += p
            if draw < acc:
                choice = i
                break
        if self.log:
            self.log.write(json.dumps({"hand_id": obs["hand_id"], "turn": obs["turn"],
                                       "infoset": key, "distribution": dict(zip(labels, sigma)),
                                       "draw": draw, "action": labels[choice]}) + "\n")
            self.log.flush()
        return [actions[choice][1]]
