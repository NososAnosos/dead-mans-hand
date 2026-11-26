"""One gateway hand backed by local, envelope-authorized chip balances."""

import hashlib
import json
import secrets
from dataclasses import dataclass
from typing import NamedTuple

from engine import shuffle
from engine.engine import Hand, HandConfig
from engine.ruleset import RULESET_VERSION
from escrow.ledger import BuyIn, Escrow
from gateway.session import Reject, Session


def _token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SeatGrant:
    """Provisioned by the local operator after checking the buy-in envelope."""

    owner: str
    agent: str
    buy_in: BuyIn
    token: str


class _StoredSeat(NamedTuple):
    owner: str
    agent: str
    wallet: str
    envelope: str
    chips: int
    token_hash: str


def restore_room(seats, seed, salt, seconds, created, journal, advanced, now):
    """Replay seat inputs on their original clock, then expose the request time."""
    wallets = [seat.wallet for seat in seats]
    chips = [seat.chips for seat in seats]
    hand = Hand(HandConfig(wallets, chips, 0, 5, 10), seed=seed, salt=salt)
    at = created
    room = Session(len(wallets), hands=1, seconds=seconds, clock=lambda: at,
                   wait_for_seats=True, first_hand=hand)
    for at, seat, command in journal:
        if command is None:
            room.observe(seat)
        else:
            try:
                room.submit(seat, command)
            except Reject as error:
                if command["action"] != "invalid" or error.status != 422:
                    raise RuntimeError("could not replay funded decision") from error
    at = advanced
    room.tick()
    at = now
    return room


class FundedTable:
    def __init__(self, escrow: Escrow, table: str):
        self.escrow = escrow
        self.table = table
        with escrow.lock:
            self.seats = self._seats(escrow.db, table)
        if not self.seats:
            raise ValueError("unknown funded table")
        self._token_seats = {seat.token_hash: i for i, seat in enumerate(self.seats)}

    @staticmethod
    def _seats(db, table):
        rows = db.execute(
            "SELECT owner, agent, wallet, envelope, chips, token_hash FROM funded_seats "
            "WHERE table_id=? ORDER BY seat", (table,)
        )
        return [_StoredSeat(*row) for row in rows]

    @classmethod
    def create(cls, escrow, table, grants, seconds=5.0):
        """Atomically reserve every seat. Retrying the same provision is safe."""
        if not table or not 2 <= len(grants) <= 6 or not 0.001 <= seconds <= 300:
            raise ValueError("expected a table, 2-6 funded seats and a valid decision clock")
        rows = []
        for grant in grants:
            buy = grant.buy_in
            if (not all((grant.owner, grant.agent, grant.token, buy.wallet, buy.envelope))
                    or buy.table != table or type(buy.chips) is not int or buy.chips <= 0):
                raise ValueError("invalid seat grant")
            rows.append(_StoredSeat(grant.owner, grant.agent, buy.wallet, buy.envelope,
                                    buy.chips, _token_hash(grant.token)))
        db = escrow.db
        with escrow.lock, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT seconds FROM funded_tables WHERE id=?", (table,)).fetchone()
            if existing:
                if existing[0] != seconds or cls._seats(db, table) != rows:
                    raise ValueError("table already provisioned with different seats or clock")
            else:
                now = escrow.clock()
                db.execute("INSERT INTO funded_tables "
                           "(id, ruleset, seed, salt, seconds, created_at, advanced_at, decisions) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, '[]')",
                           (table, RULESET_VERSION, shuffle.new_seed(), secrets.token_bytes(16),
                            seconds, now, now))
                for i, (grant, row) in enumerate(zip(grants, rows)):
                    escrow._lock_buy_in(table, grant.buy_in)
                    db.execute("INSERT INTO funded_seats VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               (table, i, *row))
        return cls(escrow, table)

    def seat_for_token(self, token):
        return self._token_seats.get(_token_hash(token))

    def _restore(self, seed, salt, seconds, created, journal, advanced, now):
        return restore_room(self.seats, seed, salt, seconds, created, journal, advanced, now)

    def _run(self, operation, seat=None, body=None):
        db = self.escrow.db
        error = None
        # A second process can reconnect using its own SQLite connection. Read the
        # latest journal and commit its successor under the same short write lock.
        with self.escrow.lock, db:
            db.execute("BEGIN IMMEDIATE")
            ruleset, seed, salt, seconds, created, advanced, raw, receipt = db.execute(
                "SELECT ruleset, seed, salt, seconds, created_at, advanced_at, decisions, receipt "
                "FROM funded_tables WHERE id=?", (self.table,)
            ).fetchone()
            if receipt is not None and operation in ("tick", "receipt"):
                return json.loads(receipt) if operation == "receipt" else None
            if ruleset != RULESET_VERSION:
                raise RuntimeError("funded hand requires its original engine ruleset")
            journal = json.loads(raw)
            now = max(advanced, self.escrow.clock())
            room = self._restore(seed, salt, seconds, created, journal, advanced, now)
            prior_turn = room.turn
            event = None
            result = None
            if operation == "observe":
                if seat in room.waiting:
                    event = [now, seat, None]
                result = room.observe(seat)
            elif operation == "submit":
                try:
                    result = room.submit(seat, body)
                    event = [now, seat, body]
                except Reject as rejected:
                    error = rejected
                    if error.status == 422:
                        # Only the consumed retry and its decision ID affect replay.
                        event = [now, seat, dict(schema="holdem.act/1", hand_id=room.hand_id,
                                                 turn=room.turn, action="invalid")]
            else:
                room.tick()
                if operation == "history":
                    result = [dict(record, table=self.table) for record in room.records]

            if event is not None:
                journal.append(event)
            if receipt is None and room.done:
                settled = self.escrow._settle_pots(room.hand_id, self.table, room.hand)
                for entry, seat_info in zip(settled["seats"], self.seats):
                    entry.update(owner=seat_info.owner, agent=seat_info.agent)
                receipt = json.dumps(settled)
                db.execute("UPDATE funded_tables SET receipt=? WHERE id=?", (receipt, self.table))
            if event is not None or prior_turn != room.turn:
                db.execute("UPDATE funded_tables SET decisions=?, advanced_at=? WHERE id=?",
                           (json.dumps(journal), now, self.table))
            if operation == "receipt" and receipt is not None:
                result = json.loads(receipt)
        # Illegal submissions consume a retry and may cross a settlement deadline.
        # Commit both effects before returning the rejection to the client.
        if error is not None:
            raise error
        return result

    def observe(self, seat):
        return self._run("observe", seat)

    def submit(self, seat, body):
        return self._run("submit", seat, body)

    def tick(self):
        self._run("tick")

    def public_hands(self):
        return self._run("history")

    def receipt(self):
        return self._run("receipt")
