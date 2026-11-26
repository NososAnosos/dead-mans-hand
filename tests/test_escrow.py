"""The local receipt is safe to retry and reconciles to the engine's awards."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest

from engine.actions import AllIn, Call, Fold
from escrow.ledger import BuyIn, Escrow


@pytest.fixture
def room():
    with closing(sqlite3.connect(":memory:")) as db:
        yield Escrow(db, clock=lambda: 1000)


def fund(room, amounts):
    seats = []
    for i, chips in enumerate(amounts):
        wallet = f"wallet-{i}"
        room.register(wallet)
        seats.append(BuyIn("table", wallet, f"envelope-{i}", chips, 2000))
    return seats


def play(room, seats, actions, hand_id="hand-1"):
    return room.play_hand(hand_id, "table", seats, actions, seed=b"dmh-phase2")


def test_side_pot_and_returned_excess(room):
    seats = fund(room, [25, 50, 100])
    receipt = play(room, seats, [AllIn()] * 3)
    assert [p["amount"] for p in receipt["pots"]] == [75, 50]
    assert [s["payout"] for s in receipt["seats"]] == [75, 50, 50]
    assert receipt["seats"][2]["returned_excess"] == 50
    assert [room.balance(s.wallet) for s in seats] == [150, 100, 50]


def test_faucet_after_bust_and_retry(room):
    seats = fund(room, [100, 100])
    receipt = play(room, seats, [AllIn(), Call()])
    assert play(room, seats, [AllIn(), Call()]) == receipt
    with pytest.raises(ValueError, match="different inputs"):
        play(room, seats, [Fold()])
    with pytest.raises(ValueError, match="already consumed"):
        play(room, seats, [Fold()], "another-hand")
    room.register(seats[1].wallet)
    assert [room.balance(s.wallet) for s in seats] == [200, 0]
    with pytest.raises(ValueError, match="cooldown"):
        room.refill(seats[1].wallet)
    room.clock = lambda: 1060
    room.refill(seats[1].wallet)
    with pytest.raises(ValueError, match="busted"):
        room.refill(seats[1].wallet)
    assert room.balance(seats[1].wallet) == 100


@pytest.mark.parametrize("changes", [
    {"expires_at": 1000}, {"table": "other"}, {"chips": 101}, {"chips": 1.5},
    {"wallet": "wallet-0"}, {"envelope": "envelope-0"},
])
def test_failed_buy_in_rolls_back_all_seats(room, changes):
    seats = fund(room, [100, 100])
    with pytest.raises(ValueError):
        play(room, [seats[0], replace(seats[1], **changes)], [Fold()])
    assert [room.balance(s.wallet) for s in seats] == [100, 100]
    play(room, seats, [Fold()])


def test_partial_trace_cannot_consume_envelopes(room):
    seats = fund(room, [100, 100])
    with pytest.raises(ValueError, match="before settlement"):
        play(room, seats, [Call()])
    play(room, seats, [Fold()])


def test_concurrent_retry_across_connections(tmp_path):
    path = tmp_path / "ledger.sqlite"
    with closing(sqlite3.connect(path)) as db:
        seats = fund(Escrow(db, clock=lambda: 1000), [100, 100])

    def retry():
        with closing(sqlite3.connect(path)) as db:
            return play(Escrow(db, clock=lambda: 1000), seats, [AllIn(), Call()])

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(retry) for _ in range(2)]
        assert requests[0].result() == requests[1].result()
    with closing(sqlite3.connect(path)) as db:
        room = Escrow(db)
        assert [room.balance(s.wallet) for s in seats] == [200, 0]
