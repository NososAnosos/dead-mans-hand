"""Per-seat exits: checkpoint a table, cash one seat out, and the timeout hatch."""

import pytest
from eth_tester.exceptions import TransactionFailed

from escrow.evm import EXIT_DELAY, local_chain

TABLE = b"exit-table".ljust(32, b"\0")


def hid(label):
    return label.encode().ljust(32, b"\0")


@pytest.fixture
def room():
    w3, chips, escrow = local_chain()
    settler = w3.eth.accounts[0]
    players = list(w3.eth.accounts[1:4])
    for player in players:
        chips.functions.register().transact({"from": player})
        chips.functions.approve(escrow.address, 100).transact({"from": player})
        escrow.functions.seat(TABLE, 100).transact({"from": player})
    return w3, chips, escrow, settler, players


def balances(chips, players):
    return [chips.functions.balanceOf(p).call() for p in players]


def stacks(escrow, players):
    return [escrow.functions.stackOf(TABLE, p).call() for p in players]


def test_buy_in_sets_stack_and_pot(room):
    _, chips, escrow, _, players = room
    assert balances(chips, players) == [0, 0, 0]
    assert stacks(escrow, players) == [100, 100, 100]
    assert escrow.functions.pot(TABLE).call() == 300
    assert escrow.functions.seats(TABLE).call() == players


def test_checkpoint_moves_stacks_but_never_creates_chips(room):
    _, chips, escrow, settler, players = room
    escrow.functions.checkpoint(hid("h1"), TABLE, players, [250, 40, 10]).transact({"from": settler})
    assert stacks(escrow, players) == [250, 40, 10]
    assert escrow.functions.pot(TABLE).call() == 300
    with pytest.raises(TransactionFailed, match="conserve"):
        escrow.functions.checkpoint(hid("h2"), TABLE, players, [250, 40, 11]).transact({"from": settler})
    with pytest.raises(TransactionFailed, match="duplicate hand"):
        escrow.functions.checkpoint(hid("h1"), TABLE, players, [250, 40, 10]).transact({"from": settler})
    assert balances(chips, players) == [0, 0, 0]


def test_checkpoint_guards(room):
    w3, _, escrow, settler, players = room
    stranger = w3.eth.accounts[5]
    with pytest.raises(TransactionFailed, match="settler only"):
        escrow.functions.checkpoint(hid("x"), TABLE, players, [100, 100, 100]).transact({"from": players[0]})
    with pytest.raises(TransactionFailed, match="not seated"):
        escrow.functions.checkpoint(hid("x"), TABLE, [players[0], stranger], [100, 100]).transact({"from": settler})
    # Listing a seat twice cannot be used to move chips around.
    with pytest.raises(TransactionFailed, match="duplicate seat"):
        escrow.functions.checkpoint(hid("x"), TABLE, [players[0], players[0]], [200, 0]).transact({"from": settler})
    with pytest.raises(TransactionFailed, match="seat mismatch"):
        escrow.functions.checkpoint(hid("x"), TABLE, players, [100, 100]).transact({"from": settler})


def test_subset_checkpoint_leaves_other_seats_alone(room):
    _, _, escrow, settler, players = room
    escrow.functions.checkpoint(hid("h1"), TABLE, players[:2], [30, 170]).transact({"from": settler})
    assert stacks(escrow, players) == [30, 170, 100]


def test_cash_out_pays_the_stack_and_the_others_keep_playing(room):
    _, chips, escrow, settler, players = room
    escrow.functions.checkpoint(hid("h1"), TABLE, players, [250, 40, 10]).transact({"from": settler})
    escrow.functions.cashOut(hid("exit-1"), TABLE, players[1]).transact({"from": settler})

    assert balances(chips, players) == [0, 40, 0]
    assert escrow.functions.pot(TABLE).call() == 260
    assert not escrow.functions.isSeated(players[1]).call()
    assert set(escrow.functions.seats(TABLE).call()) == {players[0], players[2]}

    # The table lives on: a checkpoint over the remaining seats still conserves 260.
    escrow.functions.checkpoint(hid("h2"), TABLE, [players[0], players[2]], [255, 5]).transact({"from": settler})
    escrow.functions.cashOut(hid("exit-2"), TABLE, players[0]).transact({"from": settler})
    escrow.functions.cashOut(hid("exit-3"), TABLE, players[2]).transact({"from": settler})
    assert balances(chips, players) == [255, 40, 5]
    assert escrow.functions.pot(TABLE).call() == 0
    assert escrow.functions.seats(TABLE).call() == []


def test_cash_out_of_a_busted_seat_pays_nothing_and_frees_the_seat(room):
    _, chips, escrow, settler, players = room
    escrow.functions.checkpoint(hid("h1"), TABLE, players, [150, 150, 0]).transact({"from": settler})
    escrow.functions.cashOut(hid("exit-1"), TABLE, players[2]).transact({"from": settler})
    assert balances(chips, players) == [0, 0, 0]
    assert not escrow.functions.isSeated(players[2]).call()
    assert escrow.functions.pot(TABLE).call() == 300


def test_cash_out_guards(room):
    w3, _, escrow, settler, players = room
    with pytest.raises(TransactionFailed, match="settler only"):
        escrow.functions.cashOut(hid("e"), TABLE, players[0]).transact({"from": players[0]})
    with pytest.raises(TransactionFailed, match="not seated"):
        escrow.functions.cashOut(hid("e"), TABLE, w3.eth.accounts[6]).transact({"from": settler})
    escrow.functions.cashOut(hid("e"), TABLE, players[0]).transact({"from": settler})
    with pytest.raises(TransactionFailed, match="duplicate exit"):
        escrow.functions.cashOut(hid("e"), TABLE, players[1]).transact({"from": settler})
    with pytest.raises(TransactionFailed, match="not seated"):
        escrow.functions.cashOut(hid("e2"), TABLE, players[0]).transact({"from": settler})


def test_a_player_can_rebuy_after_leaving(room):
    _, chips, escrow, settler, players = room
    escrow.functions.cashOut(hid("e"), TABLE, players[0]).transact({"from": settler})
    assert balances(chips, players)[0] == 100
    chips.functions.approve(escrow.address, 60).transact({"from": players[0]})
    escrow.functions.seat(TABLE, 60).transact({"from": players[0]})
    assert escrow.functions.stackOf(TABLE, players[0]).call() == 60
    assert escrow.functions.pot(TABLE).call() == 260


def test_timeout_exit_returns_the_last_checkpoint_when_the_settler_goes_quiet(room):
    w3, chips, escrow, settler, players = room
    escrow.functions.checkpoint(hid("h1"), TABLE, players, [250, 40, 10]).transact({"from": settler})
    with pytest.raises(TransactionFailed, match="still active"):
        escrow.functions.claimAfterTimeout(TABLE).transact({"from": players[1]})
    assert escrow.functions.timeoutRemaining(TABLE).call() > 0

    now = w3.eth.get_block("latest").timestamp
    w3.provider.ethereum_tester.time_travel(now + EXIT_DELAY + 1)
    w3.provider.ethereum_tester.mine_blocks(1)
    assert escrow.functions.timeoutRemaining(TABLE).call() == 0

    # Everyone can leave on their own, and the table still pays out its full pot.
    for player in players:
        escrow.functions.claimAfterTimeout(TABLE).transact({"from": player})
    assert balances(chips, players) == [250, 40, 10]
    assert escrow.functions.pot(TABLE).call() == 0
    with pytest.raises(TransactionFailed, match="not seated"):
        escrow.functions.claimAfterTimeout(TABLE).transact({"from": players[0]})


def test_a_late_stranger_seating_cannot_keep_the_idle_clock_from_running(room):
    w3, chips, escrow, settler, players = room
    outsider = w3.eth.accounts[7]
    chips.functions.register().transact({"from": outsider})
    now = w3.eth.get_block("latest").timestamp
    w3.provider.ethereum_tester.time_travel(now + EXIT_DELAY - 30)
    chips.functions.approve(escrow.address, 1).transact({"from": outsider})
    escrow.functions.seat(TABLE, 1).transact({"from": outsider})
    w3.provider.ethereum_tester.time_travel(w3.eth.get_block("latest").timestamp + 60)
    w3.provider.ethereum_tester.mine_blocks(1)
    escrow.functions.claimAfterTimeout(TABLE).transact({"from": players[0]})
    assert balances(chips, players)[0] == 100


def test_timeout_exit_works_while_the_escrow_is_paused(room):
    w3, chips, escrow, settler, players = room
    escrow.functions.setPaused(True).transact({"from": settler})
    with pytest.raises(TransactionFailed, match="paused"):
        escrow.functions.cashOut(hid("e"), TABLE, players[0]).transact({"from": settler})
    w3.provider.ethereum_tester.time_travel(w3.eth.get_block("latest").timestamp + EXIT_DELAY + 1)
    w3.provider.ethereum_tester.mine_blocks(1)
    escrow.functions.claimAfterTimeout(TABLE).transact({"from": players[0]})
    assert balances(chips, players)[0] == 100


def test_the_closing_settle_still_works_after_checkpoints(room):
    _, chips, escrow, settler, players = room
    escrow.functions.checkpoint(hid("h1"), TABLE, players, [250, 40, 10]).transact({"from": settler})
    escrow.functions.settle(hid("close"), TABLE, players, [250, 40, 10]).transact({"from": settler})
    assert balances(chips, players) == [250, 40, 10]
    assert escrow.functions.pot(TABLE).call() == 0
    assert stacks(escrow, players) == [0, 0, 0]


def test_the_table_is_capped_and_the_delay_has_a_floor():
    w3, chips, escrow = local_chain()
    accounts = w3.eth.accounts
    for player in accounts[1:10]:
        chips.functions.register().transact({"from": player})
        chips.functions.approve(escrow.address, 1).transact({"from": player})
        escrow.functions.seat(TABLE, 1).transact({"from": player})
    extra = accounts[0]
    chips.functions.register().transact({"from": extra})
    chips.functions.approve(escrow.address, 1).transact({"from": extra})
    with pytest.raises(TransactionFailed, match="table full"):
        escrow.functions.seat(TABLE, 1).transact({"from": extra})
    from escrow.evm import deploy
    with pytest.raises(TransactionFailed, match="exit delay too short"):
        deploy(w3, "TableEscrow", chips.address, extra, 30)
