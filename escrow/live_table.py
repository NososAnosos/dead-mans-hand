"""A funded live table: envelope-authorized on-chain deposits in, one on-chain
settlement out, durable across restarts.

Phase 2 items 2-3. Each seat binds an authenticated owner, agent and wallet at
entry behind 18+ and Washington attestations (recorded before any envelope or
transaction exists). Each buy-in is a short on-chain deposit through the
envelope guard, confirmed on-chain and recorded as envelope spend before the
seat is written. The hand runs on the gateway session with a persisted
decision journal, so a reconnect or restart resumes on the original clock.
The engine outcome is committed before the settlement transaction is sent,
the receipt is issued only after the zero-sum settlement confirms on-chain,
and reconciliation checks ``settledHands`` before any resend, so a hand
settles exactly once even across a crash between the two.

Table IDs are 32 random bytes (audit P1-5): ``seat()`` is permissionless on
the deployed contract, so a table is found only by holders of its ID.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from dataclasses import asdict, dataclass
from threading import RLock
from typing import NamedTuple

from web3 import Web3

from engine import shuffle
from engine.ruleset import RULESET_VERSION
from escrow.authorize import EnvelopeGuard, buy_in_scope
from escrow.chain import TxFailed
from escrow.funded import restore_room
from escrow.ledger import BuyIn
from escrow.live import live_buy_in
from gateway.session import Reject

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_tables (
    id TEXT PRIMARY KEY, label TEXT NOT NULL, ruleset TEXT NOT NULL,
    seed BLOB NOT NULL, salt BLOB NOT NULL, seconds REAL NOT NULL,
    created_at REAL NOT NULL, advanced_at REAL NOT NULL, decisions TEXT NOT NULL,
    chips_address TEXT NOT NULL, escrow_address TEXT NOT NULL,
    hand_id TEXT NOT NULL, receipt TEXT, settle_tx TEXT
) STRICT;
CREATE TABLE IF NOT EXISTS live_seats (
    table_id TEXT NOT NULL REFERENCES live_tables(id), seat INTEGER NOT NULL,
    owner TEXT NOT NULL, agent TEXT NOT NULL, wallet TEXT NOT NULL,
    envelope TEXT NOT NULL UNIQUE, chips INTEGER NOT NULL CHECK(chips > 0),
    token_hash TEXT NOT NULL UNIQUE, deposit_tx TEXT NOT NULL,
    age_18_plus INTEGER NOT NULL CHECK(age_18_plus = 1),
    not_washington INTEGER NOT NULL CHECK(not_washington = 1),
    attested_at INTEGER NOT NULL,
    PRIMARY KEY(table_id, seat)
) STRICT;
"""


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LiveGrant:
    """A seat request: identity, 18+/Washington attestation and bearer credential."""

    owner: str
    agent: str
    wallet: str
    chips: int
    token: str
    age_18_plus: bool
    washington: bool


class _StoredSeat(NamedTuple):
    owner: str
    agent: str
    wallet: str
    envelope: str
    chips: int
    token_hash: str
    deposit_tx: str


class LiveTable:
    def __init__(self, chain, db, chips, escrow, table_id: str, *, clock=time.time):
        self.chain = chain
        self.db = db
        self.chips = chips
        self.escrow = escrow
        self.table_id = table_id
        self.clock = clock
        self._lock = RLock()
        db.executescript(SCHEMA)
        row = db.execute(
            "SELECT label, ruleset, chips_address, escrow_address, hand_id FROM live_tables WHERE id=?",
            (table_id,),
        ).fetchone()
        if row is None:
            raise ValueError("unknown live table")
        self.label, ruleset, chips_address, escrow_address, hand_id_hex = row
        if (chips_address, escrow_address) != (chips.address, escrow.address):
            raise ValueError("live table was funded at different contracts")
        if ruleset != RULESET_VERSION:
            raise RuntimeError("live hand requires its original engine ruleset")
        self.hand_id = bytes.fromhex(hand_id_hex.removeprefix("0x"))
        rows = db.execute(
            "SELECT owner, agent, wallet, envelope, chips, token_hash, deposit_tx "
            "FROM live_seats WHERE table_id=? ORDER BY seat", (table_id,)
        ).fetchall()
        self.seats = [_StoredSeat(*r) for r in rows]
        self._token_seats = {seat.token_hash: i for i, seat in enumerate(self.seats)}
        chain.assert_chain()
        if not self._settled_on_chain():
            for seat in self.seats:
                deposited = escrow.functions.buyIn(self._table_bytes, seat.wallet).call()
                if deposited != seat.chips:
                    raise RuntimeError(f"deposit for seat wallet {seat.wallet} is missing on-chain")

    @property
    def _table_bytes(self) -> bytes:
        return bytes.fromhex(self.table_id.removeprefix("0x"))

    # ---- creation ----

    @classmethod
    def create(cls, chain, db, manager, chips, escrow, grants, *, seconds: float = 5.0,
               clock=time.time) -> LiveTable:
        """Fund every seat on-chain, then open the table. Attestations come first."""
        if not 2 <= len(grants) <= 6 or not 0.001 <= seconds <= 300:
            raise ValueError("expected 2-6 funded seats and a valid decision clock")
        for grant in grants:
            if not all((grant.owner, grant.agent, grant.wallet, grant.token)):
                raise ValueError("incomplete seat grant")
            if type(grant.chips) is not int or grant.chips <= 0:
                raise ValueError("chips must be a positive integer")
            if grant.age_18_plus is not True or grant.washington is not False:
                raise ValueError("seating requires an 18+ attestation and no Washington residency")
            if not chain.has_signer(grant.wallet):
                raise ValueError(f"no signer registered for seat wallet {grant.wallet}")
        if len({g.wallet for g in grants}) != len(grants) or len({g.token for g in grants}) != len(grants):
            raise ValueError("wallets and tokens must be unique per seat")

        db.executescript(SCHEMA)
        label = f"dmh-live-{secrets.token_hex(8)}"
        table_id = Web3.keccak(text=label + secrets.token_hex(32))
        hand_id = Web3.keccak(b"hand-1" + table_id)
        now = clock()
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO live_tables VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, NULL, NULL)",
                       (Web3.to_hex(table_id), label, RULESET_VERSION, shuffle.new_seed(),
                        secrets.token_bytes(16), seconds, now, now, chips.address, escrow.address,
                        Web3.to_hex(hand_id)))

        # Each deposit is a short on-chain transaction, persisted the moment it
        # confirms. A failure leaves the earlier seats funded and recorded; the
        # settler can refund them with a payout-equal-to-buy-in settlement.
        guard = EnvelopeGuard(manager)
        for i, grant in enumerate(grants):
            scope = buy_in_scope(guard, label, grant.wallet, grant.chips, escrow.address)
            buy = BuyIn(label, grant.wallet, scope.id, grant.chips, scope.expires_at)
            try:
                record = live_buy_in(chain, guard, chips, escrow, table_id, buy, name=grant.owner)
            except Exception as exc:
                stuck = ", ".join(f"{g.owner} ({g.wallet})" for g in grants[:i]) or "none"
                raise RuntimeError(
                    f"seat {i} funding failed ({type(exc).__name__}: {exc}); funded seats: {stuck}; "
                    f"table {Web3.to_hex(table_id)} holds their deposits until the settler refunds"
                ) from exc
            with db:
                db.execute("INSERT INTO live_seats VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?)",
                           (Web3.to_hex(table_id), i, grant.owner, grant.agent, grant.wallet,
                            scope.id, grant.chips, _token_hash(grant.token), record.hash, int(now)))
        return cls(chain, db, chips, escrow, Web3.to_hex(table_id), clock=clock)

    # ---- gateway surface ----

    def seat_for_token(self, token: str):
        return self._token_seats.get(_token_hash(token))

    def observe(self, seat):
        return self._run("observe", seat)

    def submit(self, seat, body):
        return self._run("submit", seat, body)

    def tick(self):
        self._run("tick")

    def public_hands(self):
        return self._run("history")

    def receipt(self):
        result = self._run("receipt")
        if result is None:
            return None
        receipt, _ = result
        settle_tx = self._settle_tx()  # re-read: this call may have just settled
        if settle_tx is None:
            return None  # engine outcome committed; on-chain settlement pending
        return {**receipt, "chain_id": self.chain.expected_chain_id, "table_id": self.table_id,
                "hand_id": Web3.to_hex(self.hand_id), "settle_tx": settle_tx,
                "settle_url": self.chain.tx_url(settle_tx)}

    # ---- internals ----

    def _settled_on_chain(self) -> bool:
        return self.escrow.functions.settledHands(self.hand_id).call()

    def _run(self, operation, seat=None, body=None):
        with self._lock:
            return self._locked_run(operation, seat, body)

    def _locked_run(self, operation, seat=None, body=None):
        error = None
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            (seed, salt, seconds, created, advanced, raw, receipt) = self.db.execute(
                "SELECT seed, salt, seconds, created_at, advanced_at, decisions, receipt "
                "FROM live_tables WHERE id=?", (self.table_id,)
            ).fetchone()
            if receipt is not None and operation in ("tick", "receipt"):
                result = (json.loads(receipt), self._settle_tx()) if operation == "receipt" else None
            else:
                journal = json.loads(raw)
                now = max(advanced, self.clock())
                room = restore_room(self.seats, seed, salt, seconds, created, journal, advanced, now)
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
                            event = [now, seat, dict(schema="holdem.act/1", hand_id=room.hand_id,
                                                     turn=room.turn, action="invalid")]
                else:
                    room.tick()
                    if operation == "history":
                        result = [dict(record, table=self.label) for record in room.records]
                if event is not None:
                    journal.append(event)
                if receipt is None and room.done:
                    receipt = json.dumps(self._engine_receipt(room.hand))
                    self.db.execute("UPDATE live_tables SET receipt=? WHERE id=?", (receipt, self.table_id))
                if event is not None or prior_turn != room.turn:
                    self.db.execute("UPDATE live_tables SET decisions=?, advanced_at=? WHERE id=?",
                                    (json.dumps(journal), now, self.table_id))
                if operation == "receipt":
                    result = (json.loads(receipt), self._settle_tx()) if receipt is not None else None
        # The engine outcome is durable before the chain hears about it; settle
        # outside the database transaction so it stays a short on-chain step.
        self._settle_if_due()
        if error is not None:
            raise error
        return result

    def _engine_receipt(self, hand) -> dict:
        awards = hand.awards
        contributions = hand.contributions
        seats = []
        for i, seat in enumerate(self.seats):
            payout = seat.chips - contributions[i] + awards.get(i, 0)
            if payout != hand.stacks[i]:
                raise RuntimeError("live payout disagrees with engine stack")
            seats.append(dict(wallet=seat.wallet, owner=seat.owner, agent=seat.agent,
                              buy_in=seat.chips, net_contribution=contributions[i],
                              returned_excess=hand.returned_excess.get(i, 0),
                              award=awards.get(i, 0), payout=payout))
        if sum(awards.values()) != sum(contributions):
            raise RuntimeError("settlement does not conserve chips")
        return dict(schema="dmh.live-settlement/1", table=self.label, ruleset=hand.ruleset_version,
                    seats=seats, pots=[asdict(p) for p in hand.pots])

    def _settle_tx(self):
        return self.db.execute("SELECT settle_tx FROM live_tables WHERE id=?",
                               (self.table_id,)).fetchone()[0]

    def _settle_if_due(self) -> None:
        """Send the settlement once; recover instead of resending after a crash."""
        row = self.db.execute("SELECT receipt, settle_tx FROM live_tables WHERE id=?",
                              (self.table_id,)).fetchone()
        receipt, settle_tx = row
        if receipt is None or settle_tx is not None:
            return
        if self._settled_on_chain():
            self._record_settle(self._find_settle_tx())
            return
        players = [Web3.to_checksum_address(s["wallet"]) for s in json.loads(receipt)["seats"]]
        payouts = [s["payout"] for s in json.loads(receipt)["seats"]]
        settler = self.escrow.functions.settler().call()
        if not self.chain.has_signer(settler):
            raise RuntimeError("the settler key is not registered on this transport; cannot settle")
        try:
            record = self.chain.transact("settle: escrow.settle(hand, table, seats, payouts)",
                                         self.escrow, "settle", self.hand_id, self._table_bytes,
                                         players, payouts, sender=settler)
        except TxFailed as exc:
            if "duplicate hand" in (exc.reason or ""):
                # Another writer settled between our check and our send.
                self._record_settle(self._find_settle_tx())
                return
            raise
        self._record_settle(record.hash)

    def _record_settle(self, tx_hash: str) -> None:
        if tx_hash is None:
            raise RuntimeError("hand is settled on-chain but the transaction could not be located")
        with self.db:
            self.db.execute("UPDATE live_tables SET settle_tx=? WHERE id=? AND settle_tx IS NULL",
                            (tx_hash, self.table_id))

    def _find_settle_tx(self):
        signature = Web3.to_hex(self.chain.w3.keccak(text="Settled(bytes32,bytes32)"))
        logs = self.chain.w3.eth.get_logs(
            {"address": self.escrow.address, "topics": [signature, Web3.to_hex(self.hand_id)]})
        return Web3.to_hex(logs[-1]["transactionHash"]) if logs else None
