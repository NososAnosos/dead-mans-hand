"""Seat ring and dead-button procedure."""

from __future__ import annotations


class Table:
    """Stateful table: next_setup advances the button and remembers the BB."""

    def __init__(self, max_seats: int = 6) -> None:
        if max_seats < 2:
            raise ValueError("max_seats must be >= 2")
        self.max_seats = max_seats
        self.seats: list[str | None] = [None] * max_seats
        self._prev_button_ring: int | None = None
        self._prev_bb_player: str | None = None
        self._initialized = False

    def seat(self, player_id: str) -> int:
        """Seat player in the first free seat; return index."""
        if player_id in self.seats:
            raise ValueError(f"player already seated: {player_id}")
        for i, occ in enumerate(self.seats):
            if occ is None:
                self.seats[i] = player_id
                return i
        raise ValueError("table is full")

    def unseat(self, player_id: str) -> None:
        for i, occ in enumerate(self.seats):
            if occ == player_id:
                self.seats[i] = None
                return
        raise ValueError(f"player not seated: {player_id}")

    def active_players(self) -> list[int]:
        return [i for i, p in enumerate(self.seats) if p is not None]

    def _next_occupied(self, start: int) -> int:
        """First occupied seat clockwise from start (exclusive of start)."""
        n = self.max_seats
        for k in range(1, n + 1):
            i = (start + k) % n
            if self.seats[i] is not None:
                return i
        raise RuntimeError("no occupied seats")

    def next_setup(self) -> tuple[int, int, int]:
        """Advance and return (button_idx, sb_idx, bb_idx). Stateful."""
        active = self.active_players()
        if len(active) < 2:
            raise RuntimeError("need at least 2 players for a hand")

        if len(active) == 2:
            a, b = active[0], active[1]
            if self._prev_bb_player is None:
                # First hand: lower seat index is button/SB.
                button = a
                bb = b
            else:
                # Button/SB = previous hand's BB (standard HU / 3-to-2 pin).
                prev_bb = self._prev_bb_player
                if self.seats[a] == prev_bb:
                    button, bb = a, b
                elif self.seats[b] == prev_bb:
                    button, bb = b, a
                else:
                    # Previous BB left; fall back to lower index as button.
                    button, bb = a, b
            sb = button
            self._prev_button_ring = button
            self._prev_bb_player = self.seats[bb]
            self._initialized = True
            return button, sb, bb

        # 3+ players: dead-button on the seat ring.
        if not self._initialized or self._prev_button_ring is None:
            button = active[0]  # lowest occupied index
        else:
            button = (self._prev_button_ring + 1) % self.max_seats
        sb = self._next_occupied(button)
        bb = self._next_occupied(sb)
        self._prev_button_ring = button
        self._prev_bb_player = self.seats[bb]
        self._initialized = True
        return button, sb, bb
