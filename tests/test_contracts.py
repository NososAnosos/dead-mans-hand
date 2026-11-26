"""On-chain mirror of the Phase 2 rehearsal: same buy-ins, same pot awards."""

import sqlite3
from contextlib import closing

import pytest
from eth_tester.exceptions import TransactionFailed

from engine.actions import AllIn, Call
from escrow.evm import local_chain
from escrow.ledger import BuyIn, Escrow

TABLE = b"table-1".ljust(32, b"\0")
HAND = b"hand-1".ljust(32, b"\0")


def rehearsal(buy_ins=(100, 100), actions=(AllIn(), Call())):
    """Play the canned hand on the Python ledger and report balances, then the
    busted wallet's balance after its free refill."""
    now = [1000.0]
    with closing(sqlite3.connect(":memory:")) as db:
        escrow = Escrow(db, clock=lambda: now[0])
        for i in range(len(buy_ins)):
            escrow.register(f"w{i}")
        seats = [BuyIn("table", f"w{i}", f"env-{i}", chips, 5000) for i, chips in enumerate(buy_ins)]
        receipt = escrow.play_hand("hand-1", "table", seats, list(actions), seed=b"dmh-phase2")
        settled = [escrow.balance(f"w{i}") for i in range(len(buy_ins))]
        busted = next(s["wallet"] for s in receipt["seats"] if escrow.balance(s["wallet"]) == 0)
        now[0] += Escrow.REFILL_COOLDOWN
        escrow.refill(busted)
        refilled = escrow.balance(busted)
    return receipt, settled, refilled


def seat_players(chips, table, players, amounts):
    for player, amount in zip(players, amounts):
        chips.functions.approve(table.address, amount).transact({"from": player})
        table.functions.seat(TABLE, amount).transact({"from": player})


def test_settlement_matches_the_rehearsal_pot_and_seat_balances():
    w3, chips, table = local_chain()
    settler = w3.eth.accounts[0]
    players = w3.eth.accounts[1:3]
    for player in players:
        chips.functions.register().transact({"from": player})
        assert chips.functions.balanceOf(player).call() == 100

    receipt, expected, refilled = rehearsal()
    assert [s["payout"] for s in receipt["seats"]] == [200, 0]

    seat_players(chips, table, players, [100, 100])
    assert table.functions.pot(TABLE).call() == 200
    assert [chips.functions.balanceOf(p).call() for p in players] == [0, 0]
    assert all(table.functions.isSeated(p).call() for p in players)

    # A seated wallet cannot refill: its chips are locked at the table.
    with pytest.raises(TransactionFailed, match="seated"):
        chips.functions.refill().transact({"from": players[1]})

    payouts = [s["payout"] for s in receipt["seats"]]
    table.functions.settle(HAND, TABLE, players, payouts).transact({"from": settler})
    assert [chips.functions.balanceOf(p).call() for p in players] == expected == [200, 0]
    assert not any(table.functions.isSeated(p).call() for p in players)
    assert table.functions.settledHands(HAND).call()

    # Duplicate hand IDs never pay twice.
    seat_players(chips, table, players[:1], [100])
    with pytest.raises(TransactionFailed, match="duplicate hand"):
        table.functions.settle(HAND, TABLE, players[:1], [100]).transact({"from": settler})

    # The busted wallet refills free after the cooldown, matching the ledger.
    with pytest.raises(TransactionFailed, match="cooldown"):
        chips.functions.refill().transact({"from": players[1]})
    w3.provider.ethereum_tester.time_travel(w3.eth.get_block("latest").timestamp + 61)
    chips.functions.refill().transact({"from": players[1]})
    assert chips.functions.balanceOf(players[1]).call() == refilled == 100


def test_wallet_to_wallet_transfers_fail_direct_and_delegated():
    w3, chips, table = local_chain()
    sender, receiver = w3.eth.accounts[1:3]
    for player in (sender, receiver):
        chips.functions.register().transact({"from": player})

    with pytest.raises(TransactionFailed, match="pot settlement"):
        chips.functions.transfer(receiver, 1).transact({"from": sender})
    with pytest.raises(TransactionFailed, match="only the table escrow may spend"):
        chips.functions.approve(receiver, 100).transact({"from": sender})

    # Even a real escrow allowance cannot move chips wallet-to-wallet.
    chips.functions.approve(table.address, 100).transact({"from": sender})
    with pytest.raises(TransactionFailed, match="escrow only"):
        chips.functions.transferFrom(sender, receiver, 1).transact({"from": receiver})
    with pytest.raises(TransactionFailed, match="escrow only"):
        chips.functions.payOut(receiver, 1).transact({"from": receiver})
    assert chips.functions.balanceOf(sender).call() == 100
    assert chips.functions.balanceOf(receiver).call() == 100


def test_settlement_guards_and_admin_pause_and_freeze():
    w3, chips, table = local_chain()
    settler, outsider = w3.eth.accounts[0], w3.eth.accounts[3]
    players = w3.eth.accounts[1:3]
    for player in players:
        chips.functions.register().transact({"from": player})
    seat_players(chips, table, players, [100, 100])

    with pytest.raises(TransactionFailed, match="settler only"):
        table.functions.settle(HAND, TABLE, players, [200, 0]).transact({"from": outsider})
    with pytest.raises(TransactionFailed, match="must equal the pot"):
        table.functions.settle(HAND, TABLE, players, [150, 0]).transact({"from": settler})
    with pytest.raises(TransactionFailed, match="seat mismatch"):
        table.functions.settle(HAND, TABLE, players[:1], [200]).transact({"from": settler})
    with pytest.raises(TransactionFailed, match="not seated"):
        table.functions.settle(HAND, TABLE, [players[0], outsider], [200, 0]).transact({"from": settler})

    # A frozen winner blocks settlement until the freeze lifts.
    table_owner = w3.eth.accounts[0]
    chips.functions.setFrozen(players[0], True).transact({"from": table_owner})
    with pytest.raises(TransactionFailed, match="frozen"):
        table.functions.settle(HAND, TABLE, players, [200, 0]).transact({"from": settler})
    chips.functions.setFrozen(players[0], False).transact({"from": table_owner})

    # Pause halts the faucet, seating and settlement; unpause restores them.
    chips.functions.setPaused(True).transact({"from": table_owner})
    with pytest.raises(TransactionFailed, match="paused"):
        chips.functions.register().transact({"from": outsider})
    with pytest.raises(TransactionFailed, match="paused"):
        table.functions.settle(HAND, TABLE, players, [200, 0]).transact({"from": settler})
    chips.functions.setPaused(False).transact({"from": table_owner})
    table.functions.setPaused(True).transact({"from": table_owner})
    with pytest.raises(TransactionFailed, match="paused"):
        table.functions.settle(HAND, TABLE, players, [200, 0]).transact({"from": settler})
    table.functions.setPaused(False).transact({"from": table_owner})

    table.functions.settle(HAND, TABLE, players, [200, 0]).transact({"from": settler})
    assert chips.functions.balanceOf(players[0]).call() == 200
