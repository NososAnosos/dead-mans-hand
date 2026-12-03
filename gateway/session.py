"""A local table session. The server serializes calls under one table lock."""

import time
from copy import deepcopy
from dataclasses import asdict
from threading import RLock

from engine.actions import AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.engine import Hand, HandConfig


ACTIONS = {"check": Check, "fold": Fold, "call": Call, "bet_to": BetTo,
           "raise_to": RaiseTo, "all_in": AllIn}

BLIND_LEVELS = [(5, 10), (10, 20), (20, 40), (40, 80), (80, 160), (150, 300), (300, 600)]


def _is_addressed(msg, seat, name=None):
    if msg["seat"] == seat:
        return False
    if msg.get("to_seat") == seat:
        return True
    low = msg["text"].lower()
    if f"seat {seat + 1}" in low:
        return True
    if not name:
        return False
    base = name.split("(", 1)[0].strip().lower()
    return name.lower() in low or (bool(base) and base in low)


class Reject(ValueError):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra


class Session:
    def __init__(self, seats=6, hands=3, seconds=5.0, fast=False, clock=time.monotonic,
                 wait_for_seats=False, *, first_hand=None, tournament=False, blind_interval=6):
        if not 2 <= seats <= 6 or hands < 1 or not 0.001 <= seconds <= 300:
            raise ValueError("expected 2-6 seats, positive hands and a clock of 0.001 to 300 seconds")
        self.lock = RLock()
        self.clock = clock
        self.seconds = seconds
        self.fast = fast
        self.hand_limit = hands
        self.total_seats = seats
        self.tournament = tournament
        self.blind_interval = max(1, blind_interval)
        self.hand_id = 0
        self.waiting = set(range(seats)) if wait_for_seats else set()
        # Seats whose player left: out of every later deal, not the current hand.
        self.sitting_out: set[int] = set()
        # Seats paying out instead of forfeiting (escrow tables): ``leaving`` waits
        # for the running hand to settle, ``departed`` holds the final stack of a
        # seat that has left, until the host collects it with pop_departed().
        self.leaving: set[int] = set()
        self.departed: dict[int, int] = {}
        self.records = []
        self.chat = []
        self._chat_seq = 0
        self.coaching = []
        self._coaching_seq = 0
        self.eliminations = []
        self.champion = None
        self.table_stacks = list(first_hand.config.stacks) if first_hand else [1000] * seats
        self._active_seats = list(range(seats))
        self._active_map = {s: s for s in range(seats)}
        self._button_ring = -1
        self.blinds = (first_hand.config.small_blind, first_hand.config.big_blind) if first_hand else (5, 10)
        self.done = False
        if first_hand is not None and len(first_hand.config.stacks) != seats:
            raise ValueError("funded hand does not match seat count")
        self._deal(self.table_stacks, self.clock(), first_hand)

    def table_seat(self, sub_seat):
        return self._active_seats[sub_seat]

    def _blind_level(self):
        if not self.tournament:
            return 5, 10
        idx = min((self.hand_id - 1) // self.blind_interval, len(BLIND_LEVELS) - 1)
        return BLIND_LEVELS[idx]

    def _deal(self, stacks, start, hand=None):
        self.hand_id += 1
        self.table_stacks = list(stacks)
        if self.tournament and hand is None:
            # Seats whose player left forfeit their chips at the next deal.
            for seat in self.sitting_out:
                self.table_stacks[seat] = 0
            active = [i for i in range(self.total_seats)
                      if self.table_stacks[i] > 0 and i not in self.sitting_out]
            if len(active) < 2:
                # Everyone has left: stop rather than deal to one player.
                self.done = True
                return
            if self.hand_id == 1 or self._button_ring < 0:
                btn_seat = active[0]
            else:
                ahead = [s for s in active if s > self._button_ring]
                btn_seat = ahead[0] if ahead else active[0]
            self._button_ring = btn_seat
            btn_sub = active.index(btn_seat)
            self._active_seats = active
            self._active_map = {s: k for k, s in enumerate(active)}
            sb_amt, bb_amt = self._blind_level()
            self.blinds = (sb_amt, bb_amt)
            hand = Hand(HandConfig([str(s) for s in active],
                                   [self.table_stacks[s] for s in active],
                                   btn_sub, sb_amt, bb_amt))
        else:
            n = len(self.table_stacks)
            self._active_seats = list(range(n))
            self._active_map = {i: i for i in range(n)}
            if hand is None:
                hand = Hand(HandConfig([str(i) for i in range(n)], self.table_stacks,
                                       (self.hand_id - 1) % n, 5, 10))
            self.blinds = (hand.config.small_blind, hand.config.big_blind)
        self.hand = hand
        config = hand.config
        n_act = len(self._active_seats)
        self.turn = 0
        sb = config.button if n_act == 2 else (config.button + 1) % n_act
        bb = (sb + 1) % n_act
        deal_ev = {"type": "deal", "button": self._active_seats[config.button],
                   "stacks": list(self.table_stacks)}
        if self.tournament:
            deal_ev["blinds"] = [config.small_blind, config.big_blind]
        self.history = [
            deal_ev,
            {"type": "blind", "seat": self._active_seats[sb],
             "amount": min(config.small_blind, config.stacks[sb])},
            {"type": "blind", "seat": self._active_seats[bb],
             "amount": min(config.big_blind, config.stacks[bb])},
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
        start_stacks = list(self.table_stacks)
        for k, seat in enumerate(self._active_seats):
            self.table_stacks[seat] = self.hand.stacks[k]
        rec = self.hand.public_record()
        m = self._active_seats
        mapped = {
            "board": rec["board"],
            "pots": [
                {"amount": p["amount"], "eligible": [m[s] for s in p["eligible"]],
                 "winners": [m[s] for s in p["winners"]]}
                for p in rec["pots"]
            ],
            "hole_cards": {m[s]: cards for s, cards in rec["hole_cards"].items()},
            "awards": {m[s]: amt for s, amt in rec["awards"].items()},
            "returned_excess": {m[s]: amt for s, amt in rec["returned_excess"].items()},
            "showdown_reveals": [m[s] for s in rec["showdown_reveals"]],
        }
        self.history.append({"type": "settled", **mapped, "stacks": list(self.table_stacks)})
        self.records.append({"hand_id": self.hand_id, "ruleset": self.hand.ruleset_version,
                             "history": deepcopy(self.history)})
        if self.tournament:
            already = {e["seat"] for e in self.eliminations}
            busted = [s for s in self._active_seats if self.table_stacks[s] == 0 and s not in already]
            for s in sorted(busted, key=lambda seat: (start_stacks[seat], -seat)):
                place = self.total_seats - len(self.eliminations)
                self.eliminations.append({"seat": s, "hand_id": self.hand_id, "place": place})
            alive = [i for i, st in enumerate(self.table_stacks) if st > 0]
            self.done = len(alive) <= 1 or self.hand_id >= self.hand_limit
            if len(alive) == 1:
                self.champion = alive[0]
        else:
            self.done = self.hand_id >= self.hand_limit or 0 in self.hand.stacks
        # Seats that left during this hand are paid their post-hand stack (the
        # settled record above already carries it), then freed.
        for seat in sorted(self.leaving):
            self.departed[seat] = self.table_stacks[seat]
            self.table_stacks[seat] = 0
        self.leaving.clear()

    def _release(self, at):
        hand = self.hand
        if hand.is_complete:
            self._deal(self.table_stacks, at)
            return
        if self.pending is None:
            kind = "check" if hand.legal_actions().can_check else "fold"
            action = ACTIONS[kind]()
            reason = "invalid" if self.rejected >= 2 else "timeout"
        else:
            kind, action = self.pending
            reason = "agent"
        event = {"type": "action", "seat": self._active_seats[hand.actor], "street": hand.street,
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

    def sit_out(self, seat):
        """Take a seat out of the next deal; the current hand plays on.

        A player who leaves forfeits the chips in front of them, the way
        walking away from a live table does. The stack is cleared now when no
        hand is running, and at the next deal otherwise (a hand in progress
        owns its own copy of the stacks until it settles).
        """
        with self.lock:
            if isinstance(seat, int) and 0 <= seat < self.total_seats:
                self.sitting_out.add(seat)
                self.waiting.discard(seat)
                hand = getattr(self, "hand", None)
                if hand is None or hand.is_complete:
                    self.table_stacks[seat] = 0

    def leave(self, seat, *, hand_in_play=True):
        """Take a seat out of the next deal and keep its stack for a payout.

        Unlike ``sit_out`` the chips are not forfeited. With no hand running
        (``hand_in_play=False`` or the last hand already settled) the stack is
        returned now and recorded in ``departed``. While a hand is running the
        seat keeps its place in that hand, and the post-hand stack lands in
        ``departed`` when it settles, so an exit never changes a hand's outcome.
        """
        with self.lock:
            if not isinstance(seat, int) or not 0 <= seat < self.total_seats:
                return None
            self.sitting_out.add(seat)
            self.waiting.discard(seat)
            hand = getattr(self, "hand", None)
            if not hand_in_play or hand is None or hand.is_complete or seat not in self._active_map:
                amount = self.table_stacks[seat]
                self.table_stacks[seat] = 0
                self.departed[seat] = amount
                return amount
            self.leaving.add(seat)
            return None

    def pop_departed(self):
        """Hand the host every final stack that is ready to pay out, once."""
        with self.lock:
            ready, self.departed = self.departed, {}
            return ready

    def sit_in(self, seat):
        """A returning player takes the seat back."""
        with self.lock:
            if isinstance(seat, int) and 0 <= seat < self.total_seats:
                self.sitting_out.discard(seat)

    def turn_info(self):
        """Who is to act, and how long they have left on the clock."""
        with self.lock:
            now = self.clock()
            hand = getattr(self, "hand", None)
            if hand is None or self.done or self.waiting or hand.is_complete:
                return {"acting_seat": None, "time_remaining_ms": 0, "hand_id": self.hand_id,
                        "turn": self.turn, "street": None, "waiting": len(self.waiting)}
            actor = hand.actor
            seat = self._active_seats[actor] if actor is not None and actor < len(self._active_seats) else None
            return {"acting_seat": seat, "time_remaining_ms": max(0, int((self.deadline - now) * 1000)),
                    "hand_id": self.hand_id, "turn": self.turn, "street": hand.street,
                    "waiting": 0, "seconds": self.seconds}

    def start_with(self, seats):
        """Deal now for the given table seats, leaving the rest sitting out.

        Unclaimed seats get no chips, which is how the tournament deal already
        keeps absent players out of every later hand.
        """
        with self.lock:
            seats = sorted({s for s in seats if isinstance(s, int) and 0 <= s < self.total_seats})
            if len(seats) < 2:
                raise Reject(400, "a table needs at least two seated players to start")
            if self.records:
                raise Reject(409, "the table has already started")
            if not self.tournament:
                raise Reject(409, "a short-handed start needs tournament mode")
            for seat in range(self.total_seats):
                if seat not in seats:
                    self.table_stacks[seat] = 0
            self.history = []
            self.hand_id = 0
            self.waiting.clear()
            self.done = False
            self._deal(self.table_stacks, self.clock())

    def mark_present(self, seat):
        """A claimed seat counts as connected, so it stops holding the deal.

        Claiming is the signal that an agent has taken the seat; it should not
        also have to poll once before the room notices. The last seat to claim
        starts the clock.
        """
        with self.lock:
            if not isinstance(seat, int) or not 0 <= seat < self.total_seats:
                return
            if seat in self.waiting:
                self.waiting.discard(seat)
                if not self.waiting and not self.done:
                    self._slot(self.clock())

    def mark_absent(self, seat):
        """A seat released before the first deal holds the deal back again."""
        with self.lock:
            if not isinstance(seat, int) or not 0 <= seat < self.total_seats:
                return
            if self.done or self.records:
                return
            self.waiting.add(seat)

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
            sub = self._active_map.get(seat)
            n = self.total_seats
            folded = [True] * n
            all_in = [False] * n
            street_contrib = [0] * n
            contribs = [0] * n
            for k, s in enumerate(self._active_seats):
                f = hand.folded[k]
                folded[s] = f
                all_in[s] = not hand.is_complete and not f and hand.stacks[k] == 0
                street_contrib[s] = hand.street_contributions[k]
                contribs[s] = hand.contributions[k]
            legal = self._legal() if (sub is not None and sub == hand.actor) else None
            acting_seat = self._active_seats[hand.actor] if hand.actor is not None else None
            return {
                "schema": "holdem.obs/1", "hand_id": self.hand_id, "turn": self.turn,
                "ruleset": hand.ruleset_version, "seat": seat, "street": hand.street,
                "hole_cards": hand.hole_cards[sub] if sub is not None else [], "board": hand.board,
                "pot_total": 0 if hand.is_complete else sum(hand.contributions),
                "amount_to_call": legal["call_amount"] if legal else 0,
                "stacks": list(self.table_stacks) if hand.is_complete else [
                    hand.stacks[self._active_map[i]] if i in self._active_map else 0 for i in range(n)
                ],
                "folded": folded,
                "all_in": all_in,
                "street_contributions": street_contrib,
                "contributions": contribs, "button_seat": self._active_seats[hand.config.button],
                "acting_seat": acting_seat, "legal": legal, "history": deepcopy(self.history),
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
            sub = self._active_map.get(seat)
            if sub is None or sub != self.hand.actor or self.pending is not None or self.rejected >= 2:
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

    def _chat_budget(self, seat, name=None):
        hand_msgs = [m for m in self.chat if m["hand_id"] == self.hand_id]
        sent = [m for m in hand_msgs if m["seat"] == seat]
        last_self_id = sent[-1]["id"] if sent else 0
        addressed = any(_is_addressed(m, seat, name) for m in hand_msgs if m["id"] > last_self_id)
        can_speak = (
            len(hand_msgs) < 8
            and (len(sent) == 0 or (len(sent) == 1 and addressed))
        )
        return can_speak, addressed

    def recent_chat(self, seat=None, name=None, max_messages=10, max_hand_age=2):
        with self.lock:
            cutoff = self.hand_id - max_hand_age
            items = []
            for msg in self.chat:
                if cutoff <= msg["hand_id"] <= self.hand_id:
                    entry = dict(msg)
                    entry["hands_ago"] = self.hand_id - msg["hand_id"]
                    entry["turns_ago"] = (self.turn - msg["turn"]) if msg["hand_id"] == self.hand_id else None
                    if seat is not None:
                        entry["addressed_to_you"] = _is_addressed(msg, seat, name)
                    items.append(entry)
            items = items[-max_messages:]
            if seat is not None:
                can_speak, addressed = self._chat_budget(seat, name)
            else:
                can_speak, addressed = False, False
            return {
                "hand_id": self.hand_id,
                "turn": self.turn,
                "messages": items,
                "can_speak": can_speak,
                "addressed_since_last": addressed,
            }

    def post_chat(self, seat, body):
        with self.lock:
            if not isinstance(body, dict) or body.get("schema") != "holdem.chat/1":
                raise Reject(400, "expected holdem.chat/1")
            raw_text = body.get("text")
            if not isinstance(raw_text, str):
                raise Reject(400, "chat text must be 1 to 160 characters")
            text = " ".join(raw_text.split())
            if not 1 <= len(text) <= 160:
                raise Reject(400, "chat text must be 1 to 160 characters")
            raw_name = body.get("name")
            name = None
            if raw_name is not None:
                if not isinstance(raw_name, str):
                    raise Reject(400, "invalid chat name")
                cleaned = " ".join(raw_name.split())
                if len(cleaned) > 40:
                    raise Reject(400, "invalid chat name")
                name = cleaned or None
            to_seat = body.get("to_seat")
            seats = self.total_seats
            if to_seat is not None:
                if type(to_seat) is not int or not 0 <= to_seat < seats or to_seat == seat:
                    raise Reject(400, "invalid to_seat")
            if any(m["text"].lower() == text.lower() for m in self.chat[-4:]):
                raise Reject(429, "duplicate chat message")
            can_speak, _ = self._chat_budget(seat, name)
            if not can_speak:
                raise Reject(429, "chat cooldown for this hand")
            self._chat_seq += 1
            msg = {
                "id": self._chat_seq,
                "hand_id": self.hand_id,
                "turn": self.turn,
                "seat": seat,
                "name": name,
                "to_seat": to_seat,
                "text": text,
            }
            self.chat.append(msg)
            return {"accepted": True, "message": dict(msg)}

    # ---- private owner coaching (never enters table chat or the feed) ----

    def add_coaching(self, seat, text, owner=None):
        with self.lock:
            if type(seat) is not int or not 0 <= seat < self.total_seats:
                raise Reject(400, "invalid coaching seat")
            if not isinstance(text, str):
                raise Reject(400, "coaching text must be 1 to 280 characters")
            cleaned = " ".join(text.split())
            if not 1 <= len(cleaned) <= 280:
                raise Reject(400, "coaching text must be 1 to 280 characters")
            self._coaching_seq += 1
            msg = {"id": self._coaching_seq, "seat": seat, "owner": owner,
                   "hand_id": self.hand_id, "text": cleaned, "delivered": False}
            self.coaching.append(msg)
            return dict(msg)

    def recent_coaching(self, seat):
        """The seat's coaching inbox. Fetching marks messages delivered, so
        the owner can see the agent has actually received the guidance."""
        with self.lock:
            mine = [m for m in self.coaching if m["seat"] == seat]
            for msg in mine:
                msg["delivered"] = True
            return {"seat": seat,
                    "messages": [dict(m) for m in mine[-10:]],
                    "delivered": sum(1 for m in mine if m["delivered"]),
                    "sent": len(mine)}

    def coaching_status(self, seat):
        with self.lock:
            mine = [m for m in self.coaching if m["seat"] == seat]
            return {"seat": seat,
                    "messages": [dict(m) for m in mine[-10:]],
                    "delivered": sum(1 for m in mine if m["delivered"]),
                    "sent": len(mine)}

    WHISPER_LIMIT_PER_HAND = 3

    def post_whisper(self, body):
        """A crowd whisper into a live exhibition table (local observer mode).

        Stored as a chat message from seat -1 so chat-enabled agents receive
        it through recent_chat() on their next decision, exactly like table
        chat. It carries no seat credential and can never submit an action.
        Capped per hand so one visitor cannot flood a seat's context.
        """
        with self.lock:
            if not isinstance(body, dict) or body.get("schema") != "holdem.whisper/1":
                raise Reject(400, "expected holdem.whisper/1")
            raw_text = body.get("text")
            if not isinstance(raw_text, str):
                raise Reject(400, "whisper text must be 1 to 160 characters")
            text = " ".join(raw_text.split())
            if not 1 <= len(text) <= 160:
                raise Reject(400, "whisper text must be 1 to 160 characters")
            to_seat = body.get("to_seat")
            if to_seat is not None:
                if type(to_seat) is not int or not 0 <= to_seat < self.total_seats:
                    raise Reject(400, "invalid to_seat")
            hand_whispers = [m for m in self.chat
                             if m["hand_id"] == self.hand_id and m["seat"] == -1]
            if len(hand_whispers) >= self.WHISPER_LIMIT_PER_HAND:
                raise Reject(429, "whisper limit for this hand")
            if any(m["text"].lower() == text.lower() for m in self.chat[-4:]):
                raise Reject(429, "duplicate whisper")
            self._chat_seq += 1
            msg = {
                "id": self._chat_seq,
                "hand_id": self.hand_id,
                "turn": self.turn,
                "seat": -1,
                "name": "whisper",
                "to_seat": to_seat,
                "text": text,
            }
            self.chat.append(msg)
            return {"accepted": True, "message": dict(msg)}
