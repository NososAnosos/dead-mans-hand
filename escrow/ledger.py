"""Trusted, local scripted-hand runner. A hand and its receipt commit together."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from threading import RLock

from engine.actions import Action, BetTo, RaiseTo
from engine.engine import Hand, HandConfig


@dataclass(frozen=True)
class BuyIn:
    """Issued by the trusted envelope adapter after its policy check."""

    table: str
    wallet: str
    envelope: str
    chips: int
    expires_at: int


class Escrow:
    ALLOTMENT = 100
    REFILL_COOLDOWN = 60

    def __init__(self, db: sqlite3.Connection, *, clock: Callable[[], float] = time.time):
        self.db = db
        self.clock = clock
        self.lock = RLock()
        db.executescript("""
            CREATE TABLE IF NOT EXISTS wallets (
                wallet TEXT PRIMARY KEY, chips INTEGER NOT NULL CHECK(chips >= 0),
                claimed_at INTEGER NOT NULL
            ) STRICT;
            CREATE TABLE IF NOT EXISTS spent_envelopes (id TEXT PRIMARY KEY) STRICT;
            CREATE TABLE IF NOT EXISTS hands (
                id TEXT PRIMARY KEY, request_hash TEXT NOT NULL, receipt TEXT NOT NULL
            ) STRICT;
            CREATE TABLE IF NOT EXISTS funded_tables (
                id TEXT PRIMARY KEY, ruleset TEXT NOT NULL, seed BLOB NOT NULL, salt BLOB NOT NULL,
                seconds REAL NOT NULL, created_at REAL NOT NULL, advanced_at REAL NOT NULL,
                decisions TEXT NOT NULL, receipt TEXT
            ) STRICT;
            CREATE TABLE IF NOT EXISTS funded_seats (
                table_id TEXT NOT NULL REFERENCES funded_tables(id), seat INTEGER NOT NULL,
                owner TEXT NOT NULL, agent TEXT NOT NULL, wallet TEXT NOT NULL REFERENCES wallets(wallet),
                envelope TEXT NOT NULL UNIQUE, chips INTEGER NOT NULL CHECK(chips > 0),
                token_hash TEXT NOT NULL UNIQUE, PRIMARY KEY(table_id, seat),
                UNIQUE(table_id, agent), UNIQUE(table_id, wallet)
            ) STRICT;
            CREATE INDEX IF NOT EXISTS funded_wallet ON funded_seats(wallet);
        """)

    def register(self, wallet: str) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO wallets VALUES (?, ?, ?) ON CONFLICT(wallet) DO NOTHING",
                (wallet, self.ALLOTMENT, int(self.clock())),
            )

    def balance(self, wallet: str) -> int:
        with self.lock:
            row = self.db.execute("SELECT chips FROM wallets WHERE wallet=?", (wallet,)).fetchone()
        if row is None:
            raise ValueError("unregistered wallet")
        return row[0]

    def refill(self, wallet: str) -> None:
        now = int(self.clock())
        with self.lock, self.db:
            changed = self.db.execute(
                "UPDATE wallets SET chips=?, claimed_at=? "
                "WHERE wallet=? AND chips=0 AND claimed_at<=? AND NOT EXISTS ("
                "SELECT 1 FROM funded_seats s JOIN funded_tables t ON t.id=s.table_id "
                "WHERE s.wallet=wallets.wallet AND t.receipt IS NULL)",
                (self.ALLOTMENT, now, wallet, now - self.REFILL_COOLDOWN),
            )
            if changed.rowcount != 1:
                raise ValueError("refill requires a registered, busted wallet after cooldown")

    def play_hand(
        self, hand_id: str, table: str, seats: list[BuyIn], actions: list[Action],
        *, seed: bytes, button: int = 0, small_blind: int = 5, big_blind: int = 10,
    ) -> dict:
        """Replay a trusted trace atomically. Never accept this input from a seat API."""
        wallets = [s.wallet for s in seats]
        amounts = [s.chips for s in seats]
        if len(set(wallets)) != len(wallets):
            raise ValueError("a wallet can occupy only one seat")
        if any(type(n) is not int or n <= 0 for n in [*amounts, small_blind, big_blind]):
            raise ValueError("chips and blinds must be positive integers")
        if any(isinstance(a, (BetTo, RaiseTo)) and type(a.amount) is not int for a in actions):
            raise ValueError("bets and raises must be integer chip amounts")

        config = HandConfig(wallets, amounts, button, small_blind, big_blind)
        request = [table, asdict(config), [asdict(s) for s in seats], seed.hex(),
                   [(type(a).__name__, asdict(a)) for a in actions]]
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        with self.lock, self.db:
            self.db.execute("BEGIN IMMEDIATE")
            prior = self.db.execute(
                "SELECT request_hash, receipt FROM hands WHERE id=?", (hand_id,)
            ).fetchone()
            if prior:
                if prior[0] != digest:
                    raise ValueError("hand id already used with different inputs")
                return json.loads(prior[1])

            for seat in seats:
                self._lock_buy_in(table, seat)
            hand = Hand(config, seed=seed)
            for action in actions:
                hand.apply(action)
            if not hand.is_complete:
                raise ValueError("trace ended before settlement")
            receipt = self._settle_pots(hand_id, table, hand)
            self.db.execute("INSERT INTO hands VALUES (?, ?, ?)",
                            (hand_id, digest, json.dumps(receipt)))
            return receipt

    def _lock_buy_in(self, table: str, seat: BuyIn) -> None:
        if seat.table != table or seat.expires_at <= self.clock():
            raise ValueError("wrong table or expired envelope")
        used = self.db.execute(
            "INSERT INTO spent_envelopes VALUES (?) ON CONFLICT DO NOTHING", (seat.envelope,)
        )
        if not used.rowcount:
            raise ValueError("envelope already consumed")
        debit = self.db.execute(
            "UPDATE wallets SET chips=chips-? WHERE wallet=? AND chips>=?",
            (seat.chips, seat.wallet, seat.chips),
        )
        if not debit.rowcount:
            raise ValueError("insufficient registered balance")

    def _settle_pots(self, hand_id: str | int, table: str, hand: Hand) -> dict:
        seats = []
        awards = hand.awards
        contributions = hand.contributions  # Engine has already returned uncalled excess.
        for i, wallet in enumerate(hand.config.player_ids):
            start = hand.config.stacks[i]
            award = awards.get(i, 0)
            payout = start - contributions[i] + award
            if payout != hand.stacks[i]:
                raise RuntimeError("escrow payout disagrees with engine stack")
            self.db.execute("UPDATE wallets SET chips=chips+? WHERE wallet=?", (payout, wallet))
            seats.append(dict(wallet=wallet, buy_in=start, net_contribution=contributions[i],
                              returned_excess=hand.returned_excess.get(i, 0),
                              award=award, payout=payout))
        if sum(awards.values()) != sum(contributions):
            raise RuntimeError("settlement does not conserve chips")
        return dict(schema="dmh.local-settlement/1", hand_id=hand_id, table=table,
                    ruleset=hand.ruleset_version, seats=seats, pots=[asdict(p) for p in hand.pots])
