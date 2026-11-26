"""External-sampling MCCFR blueprint over the Phase 1 engine.

Each traversal samples one deal (one engine seed), follows the current
strategy at opponent decisions, and branches every abstract action at the
updating player's decisions. Regrets and strategy sums live in plain dicts
keyed by the abstraction's infoset strings; the play-time strategy is the
normalized strategy sum, with a documented check/call fallback for infosets
the run never visited.

This is a pipeline, not a strength claim: see docs/SOLVER.md.
"""

import copy
import json
import random
from collections import defaultdict

from engine.actions import AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.engine import Hand, HandConfig
from solver.abstraction import bucket, menu

STREET_CODE = {"preflop": "P", "flop": "F", "turn": "T", "river": "R"}
FALLBACK = {"c": 1.0}


def _engine_action(label, payload):
    if label == "f":
        return Fold()
    if label == "c":
        return Check() if payload["action"] == "check" else Call()
    if label == "p":
        return BetTo(payload["amount"]) if payload["action"] == "bet_to" else RaiseTo(payload["amount"])
    return AllIn()


def _regret_matching(regrets, labels):
    positive = [max(regrets.get(label, 0.0), 0.0) for label in labels]
    total = sum(positive)
    if total > 0:
        return [p / total for p in positive]
    return [1 / len(labels)] * len(labels)


class Blueprint:
    def __init__(self, players=2, stacks=None, small_blind=5, big_blind=10):
        if players < 2:
            raise ValueError("blueprint needs at least two players")
        self.players = players
        self.stacks = stacks or [1000] * players
        self.small_blind, self.big_blind = small_blind, big_blind
        self.regret = defaultdict(dict)
        self.ssum = defaultdict(dict)
        self.iterations = 0

    def train(self, iterations: int, seed: int = 0) -> None:
        rng = random.Random(seed)
        for _ in range(iterations):
            button = self.iterations % self.players
            for updating in range(self.players):
                hand = self._deal(button, rng)
                self._traverse(hand, updating, rng)
            self.iterations += 1

    def _deal(self, button, rng):
        config = HandConfig([f"p{i}" for i in range(self.players)], list(self.stacks),
                            button, self.small_blind, self.big_blind)
        return Hand(config, seed=rng.randbytes(16))

    def _infoset(self, hand, street_hist):
        legal = hand.legal_actions()
        hole = hand.hole_cards[hand.actor]
        board = hand.board if hand.street != "preflop" else []
        key = f"{STREET_CODE[hand.street]}:{bucket(hole, board)}:{'/'.join(street_hist)}"
        actions = menu(legal.can_check, legal.call_amount,
                       [legal.min_raise_to, legal.max_raise_to] if legal.can_raise else None,
                       "raise_to" if hand.current_bet else "bet_to",
                       legal.can_all_in, sum(hand.contributions), hand.current_bet)
        return key, actions

    def _traverse(self, hand, updating, rng, street_hist=()):
        if hand.is_complete:
            return hand.stacks[updating] - self.stacks[updating]
        key, actions = self._infoset(hand, street_hist)
        labels = [label for label, _ in actions]
        sigma = _regret_matching(self.regret[key], labels)
        street = hand.street

        def advance(child, label):
            hist = (*street_hist, label) if child.street == street else ()
            return self._traverse(child, updating, rng, hist)

        if hand.actor != updating:
            choice = rng.choices(range(len(actions)), weights=sigma)[0]
            hand.apply(_engine_action(*actions[choice]))
            return advance(hand, labels[choice])

        values = []
        for label, payload in actions:
            branch = copy.deepcopy(hand)
            branch.apply(_engine_action(label, payload))
            values.append(advance(branch, label))
        node_value = sum(s * v for s, v in zip(sigma, values))
        regrets = self.regret[key]
        sums = self.ssum[key]
        for i, label in enumerate(labels):
            regrets[label] = max(0.0, regrets.get(label, 0.0) + values[i] - node_value)
            sums[label] = sums.get(label, 0.0) + sigma[i]
        return node_value

    # ---- play-time ----

    def strategy(self, key, labels):
        """Average strategy at ``key`` over ``labels``; check/call fallback if unseen."""
        row = self.ssum.get(key)
        if not row:
            return [FALLBACK.get(label, 0.0) for label in labels]
        total = sum(row.get(label, 0.0) for label in labels)
        if total <= 0:
            return [FALLBACK.get(label, 0.0) for label in labels]
        return [row.get(label, 0.0) / total for label in labels]

    def save(self, path) -> None:
        data = {"schema": "dmh.blueprint/1", "players": self.players, "stacks": self.stacks,
                "small_blind": self.small_blind, "big_blind": self.big_blind,
                "iterations": self.iterations, "infosets": len(self.ssum),
                "strategy_sum": {k: v for k, v in sorted(self.ssum.items())}}
        with open(path, "w") as file:
            json.dump(data, file)

    @classmethod
    def load(cls, path) -> "Blueprint":
        data = json.loads(open(path).read())
        if data.get("schema") != "dmh.blueprint/1":
            raise ValueError("not a blueprint file")
        blueprint = cls(data["players"], data["stacks"], data["small_blind"], data["big_blind"])
        blueprint.iterations = data["iterations"]
        blueprint.ssum = defaultdict(dict, data["strategy_sum"])
        return blueprint
