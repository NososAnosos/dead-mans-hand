"""A local table session. The server serializes calls under one table lock."""

import time
from copy import deepcopy
from dataclasses import asdict
from threading import RLock

from engine.actions import AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.engine import Hand, HandConfig


ACTIONS = {"check": Check, "fold": Fold, "call": Call, "bet_to": BetTo,
           "raise_to": RaiseTo, "all_in": AllIn}


class Reject(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Session:
    def __init__(self, seats=6, hands=3, seconds=5.0, fast=False, clock=time.monotonic,
                 wait_for_seats=False, *, first_hand=None):
        if not 2 <= seats <= 6 or hands < 1 or not 0.001 <= seconds <= 300:
            raise ValueError("expected 2-6 seats, positive hands and a clock of 0.001 to 300 seconds")
        self.lock = RLock()
        self.clock = clock
        self.seconds = seconds
        self.fast = fast
        self.hand_limit = hands
        self.hand_id = 0
        self.waiting = set(range(seats)) if wait_for_seats else set()
        self.records = []
        self.done = False
        if first_hand is not None and len(first_hand.config.stacks) != seats:
            raise ValueError("funded hand does not match seat count")
        self._deal(first_hand.config.stacks if first_hand else [1000] * seats,
                   self.clock(), first_hand)

    def _deal(self, stacks, start, hand=None):
        self.hand_id += 1
        n = len(stacks)
        if hand is None:
            hand = Hand(HandConfig([str(i) for i in range(n)], stacks, (self.hand_id - 1) % n, 5, 10))
        self.hand = hand
        config = hand.config
        self.turn = 0
        sb = config.button if n == 2 else (config.button + 1) % n
        bb = (sb + 1) % n
        self.history = [
            {"type": "deal", "button": config.button, "stacks": list(stacks)},
            {"type": "blind", "seat": sb, "amount": min(config.small_blind, stacks[sb])},
            {"type": "blind", "seat": bb, "amount": min(config.big_blind, stacks[bb])},
        ]
        self._slot(start)
        if self.hand.is_complete:
            self._board_events([])
            self._finish()

    def _slot(self, start):
        self.deadline = start + self.seconds
        self.pending = None
        self.rejected = 0

    def _legal(self):
        legal = self.hand.legal_actions()
        if legal is None:
            return None
        # An all-in exceeding a call is a raise and needs open raise rights.
        can_shove = legal.can_raise or self.hand.stacks[self.hand.actor] <= legal.call_amount
        return {
            "can_check": legal.can_check, "call_amount": legal.call_amount,
            "raise_to_range": [legal.min_raise_to, legal.max_raise_to] if legal.can_raise else None,
            "wager_type": "raise_to" if self.hand.current_bet else "bet_to",
            "can_all_in": legal.can_all_in and can_shove,
        }

    def _board_events(self, before):
        board = self.hand.board
        for street, start, end in (("flop", 0, 3), ("turn", 3, 4), ("river", 4, 5)):
            if len(before) < end <= len(board):
                self.history.append({"type": "board", "street": street, "cards": board[start:end]})

    def _finish(self):
        self.history.append({"type": "settled", **self.hand.public_record(),
                             "stacks": self.hand.stacks})
        self.records.append({"hand_id": self.hand_id, "ruleset": self.hand.ruleset_version,
                             "history": deepcopy(self.history)})
        self.done = self.hand_id >= self.hand_limit or 0 in self.hand.stacks

    def _release(self, at):
        hand = self.hand
        if hand.is_complete:
            self._deal(hand.stacks, at)
            return
        if self.pending is None:
            kind = "check" if hand.legal_actions().can_check else "fold"
            action = ACTIONS[kind]()
            reason = "invalid" if self.rejected >= 2 else "timeout"
        else:
            kind, action = self.pending
            reason = "agent"
        event = {"type": "action", "seat": hand.actor, "street": hand.street,
                 "action": kind, "source": reason, **asdict(action)}
        board = hand.board
        hand.apply(action)
        self.history.append(event)
        self._board_events(board)
        self.turn += 1
        self._slot(at)
        if hand.is_complete:
            self._finish()

    def _advance(self, now):
        while not self.waiting and not self.done and now >= self.deadline:
            self._release(self.deadline)

    def tick(self):
        with self.lock:
            self._advance(self.clock())

    def public_hands(self):
        with self.lock:
            self._advance(self.clock())
            return list(self.records)

    def observe(self, seat):
        with self.lock:
            now = self.clock()
            if self.waiting:
                self.waiting.discard(seat)
                if self.waiting:
                    return {"waiting_for_seats": len(self.waiting)}
                self._slot(now)
            self._advance(now)
            hand = self.hand
            legal = self._legal() if seat == hand.actor else None
            return {
                "schema": "holdem.obs/1", "hand_id": self.hand_id, "turn": self.turn,
                "ruleset": hand.ruleset_version, "seat": seat, "street": hand.street,
                "hole_cards": hand.hole_cards[seat], "board": hand.board,
                "pot_total": 0 if hand.is_complete else sum(hand.contributions),
                "amount_to_call": legal["call_amount"] if legal else 0,
                "stacks": hand.stacks, "folded": hand.folded,
                "all_in": [not hand.is_complete and not folded and stack == 0
                           for folded, stack in zip(hand.folded, hand.stacks)],
                "street_contributions": hand.street_contributions,
                "contributions": hand.contributions, "button_seat": hand.config.button,
                "acting_seat": hand.actor, "legal": legal, "history": deepcopy(self.history),
                "time_remaining_ms": 0 if hand.is_complete else max(0, int((self.deadline - now)*1000)),
                "time_bank_ms": 0, "rng_commitment": hand.commitment, "session_done": self.done,
            }

    def submit(self, seat, body):
        with self.lock:
            now = self.clock()
            self._advance(now)
            if self.waiting:
                raise Reject(409, "table awaiting seats")
            if not isinstance(body, dict) or body.get("schema") != "holdem.act/1":
                raise Reject(400, "expected holdem.act/1")
            for field, expected in (("hand_id", self.hand_id), ("turn", self.turn)):
                if type(body.get(field)) is not int or body[field] != expected:
                    raise Reject(409, "stale or missing decision id")
            if seat != self.hand.actor or self.pending is not None or self.rejected >= 2:
                raise Reject(409, "seat cannot act on this decision")
            try:
                self.pending = self._parse(body)
            except ValueError as error:
                self.rejected += 1
                if self.fast and self.rejected == 2:
                    self._release(now)
                raise Reject(422, str(error)) from error
            if self.fast:
                self._release(now)
            return {"accepted": True, "hand_id": body["hand_id"], "turn": body["turn"]}

    def _parse(self, body):
        kind = body.get("action")
        if not isinstance(kind, str) or kind not in ACTIONS:
            raise ValueError("unknown action")
        sized = kind in ("bet_to", "raise_to")
        keys = {"schema", "turn", "hand_id", "action"}
        if sized:
            keys.add("amount")
        if body.keys() != keys:
            raise ValueError("unexpected or missing action fields")
        legal = self._legal()
        if sized:
            amount = body["amount"]
            bounds = legal["raise_to_range"]
            if (type(amount) is not int or not bounds or kind != legal["wager_type"]
                    or not bounds[0] <= amount <= bounds[1]):
                raise ValueError("illegal absolute wager")
            return kind, ACTIONS[kind](amount)
        if (kind == "check" and not legal["can_check"]
                or kind == "call" and not legal["call_amount"]
                or kind == "all_in" and not legal["can_all_in"]):
            raise ValueError("action unavailable")
        return kind, ACTIONS[kind]()
