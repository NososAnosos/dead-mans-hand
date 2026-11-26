"""No-limit Hold'em per-hand state machine."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Any

from engine import shuffle as shuffle_mod
from engine.actions import Action, AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.cards import evaluate7
from engine.ruleset import RULESET_VERSION

STREETS = ("preflop", "flop", "turn", "river", "complete")


class IllegalAction(Exception):
    """Raised when an action is not legal for the current actor."""


@dataclass
class HandConfig:
    player_ids: list[str]
    stacks: list[int]
    button: int
    small_blind: int
    big_blind: int


@dataclass
class LegalActions:
    can_check: bool
    call_amount: int
    can_raise: bool
    min_raise_to: int | None
    max_raise_to: int
    can_all_in: bool


@dataclass
class PotResult:
    amount: int
    eligible: list[int]
    winners: list[int]


@dataclass
class Hand:
    config: HandConfig
    deck: list[str] | None = None
    seed: bytes | None = None
    salt: bytes | None = None

    # Public / test-facing state filled in __post_init__.
    ruleset_version: str = field(init=False, default=RULESET_VERSION)
    _commitment: str = field(init=False, default="")
    _stacks: list[int] = field(init=False, default_factory=list)
    _contributions: list[int] = field(init=False, default_factory=list)
    _street_contrib: list[int] = field(init=False, default_factory=list)
    _hole_cards: list[list[str]] = field(init=False, default_factory=list)
    _board: list[str] = field(init=False, default_factory=list)
    _folded: list[bool] = field(init=False, default_factory=list)
    _street: str = field(init=False, default="preflop")
    _actor: int | None = field(init=False, default=None)
    _deck: list[str] = field(init=False, default_factory=list)
    _deck_pos: int = field(init=False, default=0)
    _n: int = field(init=False, default=0)
    _sb_seat: int = field(init=False, default=0)
    _bb_seat: int = field(init=False, default=0)
    _current_bet: int = field(init=False, default=0)
    _last_full_raise_increment: int = field(init=False, default=0)
    _has_acted: list[bool] = field(init=False, default_factory=list)
    _bet_at_last_action: list[int] = field(init=False, default_factory=list)
    _last_aggressor: int | None = field(init=False, default=None)
    _all_in_runout: bool = field(init=False, default=False)
    _table_all_hands: bool = field(init=False, default=False)
    _ended_by_fold: bool = field(init=False, default=False)
    _is_complete: bool = field(init=False, default=False)
    _pots: list[PotResult] = field(init=False, default_factory=list)
    _awards: dict[int, int] = field(init=False, default_factory=dict)
    _returned_excess: dict[int, int] = field(init=False, default_factory=dict)
    _showdown_reveals: list[int] = field(init=False, default_factory=list)
    _seed: bytes = field(init=False, default=b"")
    _salt: bytes = field(init=False, default=b"")

    def __post_init__(self) -> None:
        cfg = self.config
        n = len(cfg.player_ids)
        if n < 2 or n > 6:
            raise ValueError("Hand supports 2 to 6 players")
        if len(cfg.stacks) != n:
            raise ValueError("stacks length must match player_ids")
        if not (0 <= cfg.button < n):
            raise ValueError("button out of range")
        if cfg.small_blind <= 0 or cfg.big_blind <= 0:
            raise ValueError("blinds must be positive")
        if any(s < 0 for s in cfg.stacks):
            raise ValueError("stacks must be non-negative")
        if sum(1 for s in cfg.stacks if s > 0) < 2:
            raise ValueError("need at least two players with chips")

        self._n = n
        self._stacks = list(cfg.stacks)
        self._contributions = [0] * n
        self._street_contrib = [0] * n
        self._folded = [False] * n
        self._hole_cards = [[] for _ in range(n)]
        self._board = []
        self._has_acted = [False] * n
        self._bet_at_last_action = [0] * n

        if self.seed is not None:
            self._seed = self.seed
        else:
            self._seed = shuffle_mod.new_seed()
        if self.salt is not None:
            self._salt = self.salt
        else:
            self._salt = secrets.token_bytes(16)

        if self.deck is not None:
            if len(self.deck) != 52:
                raise ValueError("deck must have 52 cards")
            self._deck = list(self.deck)
        else:
            self._deck = shuffle_mod.build_deck(self._seed)

        self._commitment = shuffle_mod.commitment(self._seed, self._salt)
        self._deck_pos = 0

        # Blind seats.
        if n == 2:
            self._sb_seat = cfg.button
            self._bb_seat = (cfg.button + 1) % n
        else:
            self._sb_seat = (cfg.button + 1) % n
            self._bb_seat = (cfg.button + 2) % n

        self._post_blinds()
        self._deal_hole_cards()
        self._start_street(is_preflop=True)

    # --- public properties -------------------------------------------------

    @property
    def commitment(self) -> str:
        return self._commitment

    @property
    def actor(self) -> int | None:
        return self._actor

    @property
    def street(self) -> str:
        return self._street

    @property
    def board(self) -> list[str]:
        return list(self._board)

    @property
    def hole_cards(self) -> list[list[str]]:
        return [list(h) for h in self._hole_cards]

    @property
    def stacks(self) -> list[int]:
        return list(self._stacks)

    @property
    def street_contributions(self) -> list[int]:
        return list(self._street_contrib)

    @property
    def folded(self) -> list[bool]:
        return list(self._folded)

    @property
    def current_bet(self) -> int:
        return self._current_bet

    @property
    def contributions(self) -> list[int]:
        return list(self._contributions)

    @property
    def is_complete(self) -> bool:
        return self._is_complete

    @property
    def pots(self) -> list[PotResult]:
        return list(self._pots)

    @property
    def awards(self) -> dict[int, int]:
        return dict(self._awards)

    @property
    def returned_excess(self) -> dict[int, int]:
        return dict(self._returned_excess)

    @property
    def showdown_reveals(self) -> list[int]:
        return list(self._showdown_reveals)

    def public_record(self) -> dict[str, Any]:
        holes: dict[int, list[str]] = {}
        for i in self._showdown_reveals:
            holes[i] = list(self._hole_cards[i])
        return {
            "board": list(self._board),
            "pots": [
                {
                    "amount": p.amount,
                    "eligible": list(p.eligible),
                    "winners": list(p.winners),
                }
                for p in self._pots
            ],
            "hole_cards": holes,
            "awards": dict(self._awards),
            "returned_excess": dict(self._returned_excess),
            "showdown_reveals": list(self._showdown_reveals),
        }

    def reveal(self) -> tuple[bytes, bytes]:
        if not self._is_complete:
            raise RuntimeError("hand is not complete")
        return self._seed, self._salt

    # --- blinds and dealing ------------------------------------------------

    def _put_chips(self, seat: int, amount: int) -> int:
        """Move up to `amount` chips from stack into street/hand contrib."""
        take = min(amount, self._stacks[seat])
        self._stacks[seat] -= take
        self._street_contrib[seat] += take
        self._contributions[seat] += take
        return take

    def _post_blinds(self) -> None:
        sb = self.config.small_blind
        bb = self.config.big_blind
        self._put_chips(self._sb_seat, sb)
        self._put_chips(self._bb_seat, bb)

    def _deal_one(self) -> str:
        if self._deck_pos >= len(self._deck):
            raise RuntimeError("deck exhausted")
        c = self._deck[self._deck_pos]
        self._deck_pos += 1
        return c

    def _deal_hole_cards(self) -> None:
        n = self._n
        start = self._sb_seat
        for _round in range(2):
            for k in range(n):
                seat = (start + k) % n
                self._hole_cards[seat].append(self._deal_one())

    def _deal_board(self, count: int) -> None:
        for _ in range(count):
            self._board.append(self._deal_one())

    # --- street lifecycle --------------------------------------------------

    def _alive(self, seat: int) -> bool:
        return not self._folded[seat]

    def _has_chips(self, seat: int) -> bool:
        return self._stacks[seat] > 0

    def _is_all_in(self, seat: int) -> bool:
        return self._alive(seat) and self._stacks[seat] == 0

    def _live_seats(self) -> list[int]:
        return [i for i in range(self._n) if self._alive(i)]

    def _actors_eligible(self) -> list[int]:
        """Non-folded seats that still have chips to act with."""
        return [i for i in range(self._n) if self._alive(i) and self._has_chips(i)]

    def _start_street(self, is_preflop: bool) -> None:
        bb = self.config.big_blind
        if is_preflop:
            # Bring-in stays big blind even if BB posted short.
            self._current_bet = bb
            self._last_full_raise_increment = bb
            # Street contrib already holds blinds; do not reset.
        else:
            self._street_contrib = [0] * self._n
            self._current_bet = 0
            self._last_full_raise_increment = bb

        self._has_acted = [False] * self._n
        self._bet_at_last_action = list(self._street_contrib)
        self._last_aggressor = None  # aggressor on the current street only

        if len(self._live_seats()) == 1:
            self._end_foldout()
            return

        # All-in runout: at most one player with chips among live seats.
        if len(self._actors_eligible()) <= 1 and self._betting_finished_all_in():
            self._all_in_runout = True
            self._runout_and_showdown()
            return

        self._actor = self._first_actor()
        if self._actor is None:
            # No one can act (all all-in or matched with no chips).
            self._all_in_runout = True
            self._runout_and_showdown()
            return

        if self._street_closed():
            self._advance_street()

    def _betting_finished_all_in(self) -> bool:
        """True when betting cannot continue: all live are all-in, or
        all but one are all-in and the remaining has matched."""
        live = self._live_seats()
        with_chips = [i for i in live if self._has_chips(i)]
        if len(with_chips) == 0:
            return True
        if len(with_chips) == 1:
            s = with_chips[0]
            return self._street_contrib[s] >= self._current_bet
        return False

    def _first_actor(self) -> int | None:
        n = self._n
        button = self.config.button
        if self._street == "preflop":
            if n == 2:
                start = self._sb_seat  # button/SB
            else:
                start = (self._bb_seat + 1) % n
        else:
            # First non-folded left of button; skip all-in (no chips).
            start = (button + 1) % n

        for k in range(n):
            seat = (start + k) % n
            if self._alive(seat) and self._has_chips(seat):
                return seat
        return None

    def _next_actor_after(self, seat: int) -> int | None:
        n = self._n
        for k in range(1, n + 1):
            s = (seat + k) % n
            if not self._alive(s) or not self._has_chips(s):
                continue
            if self._needs_action(s):
                return s
        return None

    def _needs_action(self, seat: int) -> bool:
        if not self._alive(seat) or not self._has_chips(seat):
            return False
        matched = self._street_contrib[seat] >= self._current_bet
        if not matched:
            return True
        # Matched: still needs to act if not yet acted this round of betting.
        return not self._has_acted[seat]

    def _street_closed(self) -> bool:
        for i in range(self._n):
            if not self._alive(i):
                continue
            if self._has_chips(i):
                if self._street_contrib[i] < self._current_bet:
                    return False
                if not self._has_acted[i]:
                    return False
            # all-in live players need not act
        # At least someone live
        return len(self._live_seats()) >= 1

    def _advance_street(self) -> None:
        if len(self._live_seats()) == 1:
            self._end_foldout()
            return

        if self._street == "preflop":
            self._street = "flop"
            self._deal_board(3)
            self._start_street(is_preflop=False)
        elif self._street == "flop":
            self._street = "turn"
            self._deal_board(1)
            self._start_street(is_preflop=False)
        elif self._street == "turn":
            self._street = "river"
            self._deal_board(1)
            self._start_street(is_preflop=False)
        elif self._street == "river":
            self._finish_showdown()
        else:
            raise RuntimeError(f"cannot advance from {self._street}")

    def _runout_and_showdown(self) -> None:
        """Deal remaining board streets with no action, then showdown."""
        self._actor = None
        while self._street != "river" and self._street != "complete":
            if self._street == "preflop":
                self._street = "flop"
                self._deal_board(3)
            elif self._street == "flop":
                self._street = "turn"
                self._deal_board(1)
            elif self._street == "turn":
                self._street = "river"
                self._deal_board(1)
            else:
                break
            # Reset street contrib accounting for empty streets.
            self._street_contrib = [0] * self._n
            self._current_bet = 0
            self._has_acted = [True] * self._n  # no actions
            self._last_aggressor = None
        self._finish_showdown()

    # --- legal actions / apply ---------------------------------------------

    def _call_amount_for(self, seat: int) -> int:
        need = max(0, self._current_bet - self._street_contrib[seat])
        return min(need, self._stacks[seat])

    def _player_can_raise(self, seat: int) -> bool:
        if not self._alive(seat) or not self._has_chips(seat):
            return False
        max_to = self._street_contrib[seat] + self._stacks[seat]
        if max_to <= self._current_bet:
            return False  # can only call/fold (possibly short call all-in)
        if not self._has_acted[seat]:
            return True
        faced = self._current_bet - self._bet_at_last_action[seat]
        return faced >= self._last_full_raise_increment

    def legal_actions(self) -> LegalActions | None:
        if self._actor is None:
            return None
        seat = self._actor
        need = max(0, self._current_bet - self._street_contrib[seat])
        call_amt = min(need, self._stacks[seat])
        can_check = need == 0

        can_raise = self._player_can_raise(seat)
        max_raise_to = self._street_contrib[seat] + self._stacks[seat]
        if can_raise:
            # Theoretical min; clamp to affordable max so a short all-in raise
            # matches PokerKit's min_completion_betting_or_raising_to_amount.
            theoretical = self._current_bet + self._last_full_raise_increment
            min_raise_to = min(theoretical, max_raise_to)
        else:
            min_raise_to = None

        can_all_in = self._stacks[seat] > 0
        return LegalActions(
            can_check=can_check,
            call_amount=call_amt if not can_check else 0,
            can_raise=can_raise,
            min_raise_to=min_raise_to,
            max_raise_to=max_raise_to,
            can_all_in=can_all_in,
        )

    def apply(self, action: Action) -> None:
        if self._is_complete:
            raise IllegalAction("hand is complete")
        if self._actor is None:
            raise IllegalAction("no actor; street or hand is closed")
        seat = self._actor
        legal = self.legal_actions()
        assert legal is not None

        if isinstance(action, Fold):
            self._do_fold(seat)
        elif isinstance(action, Check):
            if not legal.can_check:
                raise IllegalAction("cannot check when facing a bet")
            self._do_check(seat)
        elif isinstance(action, Call):
            if legal.call_amount <= 0:
                raise IllegalAction("nothing to call; use Check")
            self._do_call(seat)
        elif isinstance(action, (BetTo, RaiseTo)):
            amount = action.amount
            if not isinstance(amount, int) or isinstance(amount, bool):
                raise IllegalAction("amount must be int")
            if not legal.can_raise:
                raise IllegalAction("raise not allowed")
            assert legal.min_raise_to is not None
            if amount < legal.min_raise_to or amount > legal.max_raise_to:
                raise IllegalAction(
                    f"amount {amount} outside [{legal.min_raise_to}, {legal.max_raise_to}]"
                )
            # Short all-in raise via RaiseTo/BetTo when max < full min is OK;
            # reopen rules still use the true last_full_raise_increment.
            self._do_bet_raise(seat, amount)
        elif isinstance(action, AllIn):
            if not legal.can_all_in:
                raise IllegalAction("cannot all-in")
            self._do_all_in(seat)
        else:
            raise IllegalAction(f"unknown action: {action!r}")

        if self._is_complete:
            return

        if len(self._live_seats()) == 1:
            self._end_foldout()
            return

        if self._street_closed():
            self._actor = None
            live = self._live_seats()
            with_chips = [i for i in live if self._has_chips(i)]
            if len(live) >= 2 and len(with_chips) <= 1:
                self._all_in_runout = True
                self._runout_and_showdown()
                return
            self._advance_street()
            return

        nxt = self._next_actor_after(seat)
        self._actor = nxt
        if self._actor is None and self._street_closed():
            live = self._live_seats()
            with_chips = [i for i in live if self._has_chips(i)]
            if len(live) >= 2 and len(with_chips) <= 1:
                self._all_in_runout = True
                self._runout_and_showdown()
            else:
                self._advance_street()

    def _do_fold(self, seat: int) -> None:
        self._folded[seat] = True
        self._has_acted[seat] = True
        self._bet_at_last_action[seat] = self._street_contrib[seat]

    def _do_check(self, seat: int) -> None:
        self._has_acted[seat] = True
        self._bet_at_last_action[seat] = self._current_bet

    def _do_call(self, seat: int) -> None:
        need = max(0, self._current_bet - self._street_contrib[seat])
        self._put_chips(seat, need)
        self._has_acted[seat] = True
        self._bet_at_last_action[seat] = self._street_contrib[seat]

    def _do_bet_raise(self, seat: int, to_amount: int) -> None:
        already = self._street_contrib[seat]
        add = to_amount - already
        if add < 0:
            raise IllegalAction("to-amount below current contribution")
        self._put_chips(seat, add)
        # Ensure we reached to_amount (stack permitting); BetTo range checks
        # already guarantee affordability.
        if self._street_contrib[seat] != to_amount:
            raise IllegalAction("could not reach to-amount")
        prev_bet = self._current_bet
        increment = to_amount - prev_bet
        self._current_bet = to_amount
        if increment >= self._last_full_raise_increment:
            self._last_full_raise_increment = increment
            # Full raise: others with chips must act again.
            for i in range(self._n):
                if i != seat and self._alive(i) and self._has_chips(i):
                    self._has_acted[i] = False
        self._has_acted[seat] = True
        self._bet_at_last_action[seat] = to_amount
        self._last_aggressor = seat

    def _do_all_in(self, seat: int) -> None:
        prev_bet = self._current_bet
        self._put_chips(seat, self._stacks[seat])
        actual_to = self._street_contrib[seat]
        self._has_acted[seat] = True
        self._bet_at_last_action[seat] = actual_to

        if actual_to > prev_bet:
            increment = actual_to - prev_bet
            self._current_bet = actual_to
            min_full = self._last_full_raise_increment
            if increment >= min_full:
                self._last_full_raise_increment = increment
                for i in range(self._n):
                    if i != seat and self._alive(i) and self._has_chips(i):
                        self._has_acted[i] = False
            # else: short all-in raise; current_bet up, no reopen, no increment change
            self._last_aggressor = seat
        # else: all-in call (possibly short of a call); no aggressor update

    # --- settlement / showdown ---------------------------------------------

    def _end_foldout(self) -> None:
        self._ended_by_fold = True
        self._actor = None
        self._settle(showdown=False)
        self._showdown_reveals = []
        self._street = "complete"
        self._is_complete = True

    def _finish_showdown(self) -> None:
        self._actor = None
        live = self._live_seats()
        # Snapshot before awards hit stacks.
        all_in_now = all(self._stacks[i] == 0 for i in live)
        self._table_all_hands = bool(self._all_in_runout or all_in_now)
        self._settle(showdown=True)
        self._apply_reveal_policy()
        self._street = "complete"
        self._is_complete = True

    def _return_uncalled_excess(self) -> None:
        contribs = list(self._contributions)
        if max(contribs) == 0:
            return
        # Unique largest?
        ranked = sorted(range(self._n), key=lambda i: contribs[i], reverse=True)
        largest_i = ranked[0]
        largest = contribs[largest_i]
        second = contribs[ranked[1]] if self._n > 1 else 0
        # If tie for largest, no uncalled excess.
        if sum(1 for c in contribs if c == largest) > 1:
            return
        excess = largest - second
        if excess > 0:
            self._contributions[largest_i] -= excess
            self._stacks[largest_i] += excess
            self._returned_excess[largest_i] = (
                self._returned_excess.get(largest_i, 0) + excess
            )

    def _odd_chip_order(self, winners: list[int]) -> list[int]:
        """Winners in seat order starting left of the button."""
        button = self.config.button
        n = self._n
        ordered: list[int] = []
        for k in range(1, n + 1):
            s = (button + k) % n
            if s in winners:
                ordered.append(s)
        return ordered

    def _settle(self, showdown: bool) -> None:
        self._return_uncalled_excess()
        contribs = list(self._contributions)
        levels = sorted({c for c in contribs if c > 0})
        prev = 0
        pots: list[PotResult] = []
        awards: dict[int, int] = {i: 0 for i in range(self._n)}

        # Build tiers by contribution level, then merge consecutive tiers
        # whose eligible sets are identical. A folded player's contribution
        # level does not create a pot of its own: those chips are dead money
        # inside the tiers the live players contest. Without the merge, a
        # folded level manufactures a phantom pot whose split remainder
        # differs from the single pot a dealer would push.
        tiers: list[tuple[int, list[int]]] = []
        for level in levels:
            count = sum(1 for c in contribs if c >= level)
            amount = (level - prev) * count
            prev = level
            if amount <= 0:
                continue
            eligible = [
                i
                for i in range(self._n)
                if contribs[i] >= level and not self._folded[i]
            ]
            if not eligible:
                continue
            if tiers and tiers[-1][1] == eligible:
                tiers[-1] = (tiers[-1][0] + amount, eligible)
            else:
                tiers.append((amount, eligible))

        for amount, eligible in tiers:
            if not showdown or len(self._live_seats()) == 1:
                # Fold-out: the single live player takes every tier.
                winners = [i for i in eligible if not self._folded[i]]
            else:
                best_key = None
                winners = []
                for i in eligible:
                    cards = self._hole_cards[i] + self._board
                    if len(cards) < 7:
                        # Incomplete board on fold-out path; should not showdown.
                        key = (0,)
                    else:
                        key = evaluate7(cards)
                    if best_key is None or key > best_key:
                        best_key = key
                        winners = [i]
                    elif key == best_key:
                        winners.append(i)

            share = amount // len(winners)
            rem = amount % len(winners)
            odd_order = self._odd_chip_order(winners)
            for w in winners:
                awards[w] += share
            if rem:
                # DESIGN 2.1 item 6: the remainder goes to the first winning
                # player to the left of the button (not spread one each).
                awards[odd_order[0]] += rem

            pots.append(PotResult(amount=amount, eligible=eligible, winners=list(winners)))

        for i, amt in awards.items():
            if amt:
                self._stacks[i] += amt
        self._awards = {i: a for i, a in awards.items() if a}
        self._pots = pots

    def _apply_reveal_policy(self) -> None:
        live = self._live_seats()
        if self._ended_by_fold or len(live) < 2:
            self._showdown_reveals = []
            return

        if self._table_all_hands:
            self._showdown_reveals = list(live)
            return

        # Non-all-in: last aggressor on the final street tables first;
        # checked through -> first live seat left of the button.
        aggressor = self._last_aggressor
        button = self.config.button
        n = self._n
        if aggressor is not None and aggressor in live:
            start = aggressor
        else:
            start = None
            for k in range(1, n + 1):
                s = (button + k) % n
                if s in live:
                    start = s
                    break
            assert start is not None

        order: list[int] = []
        for k in range(n):
            s = (start + k) % n
            if s in live:
                order.append(s)

        reveals: list[int] = []
        best_key = None
        for i, seat in enumerate(order):
            key = evaluate7(self._hole_cards[seat] + self._board)
            if i == 0 or best_key is None or key >= best_key:
                reveals.append(seat)
                if best_key is None or key > best_key:
                    best_key = key
            # else muck
        self._showdown_reveals = reveals
