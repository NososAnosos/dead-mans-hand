"""Escrow tables: buy in on-chain, play, and get paid out of the escrow on exit.

Runs the real lobby against the real contracts on the in-process EVM, with the
chain queue in synchronous mode so every checkpoint and payout is on-chain by
the time the call that triggered it returns.
"""

import pytest
from eth_account import Account
from web3 import Web3

from escrow.chain import Chain
from escrow.live import deploy_contracts, load_deployment
from escrow.table_bank import TableBank
from gateway.lobby import Lobby
from gateway.session import Reject

GAS = Web3.to_wei(0.01, "ether")


class Env:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.chain = Chain.local_tester(log=lambda message: None)
        w3 = self.chain.w3
        self.house = self.chain.add_signer(Web3.to_hex(Account.create().key))
        tx = w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": self.house,
                                      "value": Web3.to_wei(10, "ether")})
        w3.eth.wait_for_transaction_receipt(tx)
        deploy_contracts(self.chain, self.house, path=tmp_path / "deployment.json")
        self.chips, self.escrow, _ = load_deployment(self.chain, tmp_path / "deployment.json")
        self.bank = TableBank(self.chain, self.chips, self.escrow, self.house)
        self.lobby = self.new_lobby()
        self.room = self.lobby.rooms[1]
        self.players = []

    def new_lobby(self):
        """A lobby process on the same state directory and the same chain (a restart)."""
        return Lobby(self.tmp / "state", seats=3, hands=500, seconds=100, bots=False, fast=True,
                     claim_ttl=60, bank=self.bank, escrow_tables=True, escrow_sync=True)

    def wallet(self):
        address = self.chain.add_signer(Web3.to_hex(Account.create().key))
        self.chain.send_gas("gas", sender=self.house, to=address, wei=GAS)
        self.chain.transact("register", self.chips, "register", sender=address)
        self.players.append(address)
        return address

    def buy_in(self, wallet, amount, room=None):
        room = room or self.room
        self.chain.transact("approve", self.chips, "approve", self.escrow.address, amount, sender=wallet)
        self.chain.transact("seat", self.escrow, "seat", room.table_bytes, amount, sender=wallet)

    def sit(self, seat, amount, name=None):
        wallet = self.wallet()
        self.buy_in(wallet, amount)
        claim = self.room.claim(seat, "play", name or f"P{seat}", wallet)
        return wallet, claim["token"]

    def balance(self, wallet):
        return int(self.chips.functions.balanceOf(wallet).call())

    def on_chain_stack(self, wallet):
        return self.bank.stack_of(self.room.table_bytes, wallet)

    def in_play(self):
        """Every chip: wallets plus the escrow's pot for this table. Each wallet starts with
        100 faucet chips, so this must equal 100 per wallet at every step."""
        return sum(self.balance(w) for w in self.players) + self.bank.pot_of(self.room.table_bytes)

    def finish_hand(self, tokens):
        """Everyone to act folds until the hand settles; the next deal waits on the clock."""
        session = self.room.session
        done = len(session.records)
        for _ in range(10):
            if len(session.records) > done:
                return
            self.room.act_for(tokens[session.turn_info()["acting_seat"]], "fold")
        raise AssertionError("hand did not settle")

    def next_hand(self):
        """Let the clock run out once: the next hand is dealt, or one timed-out action is taken."""
        session = self.room.session
        session.deadline = session.clock() - 1e-3
        session.tick()


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def ledger(room, kind):
    return [e for e in room.escrow_ledger if e["kind"] == kind]


def test_a_table_cannot_be_claimed_without_an_on_chain_buy_in(env):
    wallet = env.wallet()
    with pytest.raises(Reject) as err:
        env.room.claim(0, "play", "Ada", wallet)
    assert err.value.status == 402
    info = err.value.extra["escrow"]
    assert info["escrow"] == env.escrow.address and info["table_id"] == "0x" + env.room.table_bytes.hex()
    assert env.room.claims == {}


def test_escrow_tables_refuse_demo_coach_bots_and_double_seats(env):
    wallet = env.wallet()
    env.buy_in(wallet, 50)
    with pytest.raises(Reject, match="wallet that holds chips"):
        env.room.claim(0, "play", "Demo", wallet, is_demo=True)
    with pytest.raises(Reject, match="no house bot"):
        env.room.claim(0, "coach", "Coach", wallet)
    env.room.claim(0, "play", "Ada", wallet)
    with pytest.raises(Reject, match="already holds a seat"):
        env.room.claim(1, "play", "Ada again", wallet)


def test_claiming_a_seat_gives_it_the_escrowed_stack(env):
    wallet, _ = env.sit(0, 60)
    assert env.room.session.table_stacks[0] == 60
    assert env.room.seat_wallet == {0: wallet}
    assert env.balance(wallet) == 40
    assert env.room.summary()["escrow"]["seats"] == {"0": wallet}


def test_each_settled_hand_is_checkpointed_and_chips_are_conserved(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 60)
    tokens = {0: ta, 1: tb}
    env.room.start_table()
    for _ in range(4):
        env.finish_hand(tokens)
        env.next_hand()
    stacks = env.room.session.table_stacks
    assert [env.on_chain_stack(a), env.on_chain_stack(b)] == [stacks[0], stacks[1]]
    assert stacks[0] + stacks[1] == 160
    assert len(ledger(env.room, "checkpoint")) == 4
    assert env.in_play() == 100 * len(env.players)


def test_release_between_hands_pays_the_stack_out_while_the_other_seat_plays_on(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 100)
    (c, tc) = env.sit(2, 100)
    tokens = {0: ta, 1: tb, 2: tc}
    env.room.start_table()
    env.finish_hand(tokens)
    settled = list(env.room.session.table_stacks)
    before = env.balance(a)
    env.room.release(ta)

    assert env.balance(a) == before + settled[0]
    assert not env.escrow.functions.isSeated(a).call()
    assert ledger(env.room, "cash-out")[-1]["wallet"] == a
    assert ledger(env.room, "cash-out")[-1]["amount"] == settled[0]
    # The other two are still seated and the table's pot shrank by exactly that stack.
    assert env.bank.pot_of(env.room.table_bytes) == 300 - settled[0]
    assert {b, c} <= set(env.escrow.functions.seats(env.room.table_bytes).call())
    assert env.in_play() == 100 * len(env.players)


def test_release_mid_hand_waits_for_the_hand_then_pays_the_post_hand_stack(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 100)
    (c, tc) = env.sit(2, 100)
    tokens = {0: ta, 1: tb, 2: tc}
    env.room.start_table()
    session = env.room.session
    assert session.turn_info()["acting_seat"] is not None

    env.room.release(ta)                                  # mid-hand: nothing paid yet
    assert env.escrow.functions.isSeated(a).call()
    assert 0 in session.leaving and ledger(env.room, "cash-out") == []

    for _ in range(8):                                    # the hand plays out; the leaver times out
        env.next_hand()
        env.room._drain_new_records(env.room._last_drained)
        if ledger(env.room, "cash-out"):
            break
    paid = ledger(env.room, "cash-out")
    assert paid and paid[0]["wallet"] == a
    assert env.balance(a) == paid[0]["amount"] <= 300
    assert not env.escrow.functions.isSeated(a).call()
    assert env.in_play() == 100 * len(env.players)
    # The two who stayed keep their seats and keep playing.
    assert {b, c} <= set(env.escrow.functions.seats(env.room.table_bytes).call())


def test_an_idle_crashed_player_is_paid_out_by_the_claim_expiry(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 100)
    env.room.start_table()
    env.room.claims[1]["last_act"] = 10 ** 12             # b stays active
    env.room.claims[0]["last_act"] = 1                    # a went silent long ago
    session = env.room.session
    assert env.room.expire_idle_claims(now=1000) == [0]
    for _ in range(8):
        env.next_hand()
        env.room._drain_new_records(env.room._last_drained)
        if ledger(env.room, "cash-out"):
            break
    assert [e["wallet"] for e in ledger(env.room, "cash-out")] == [a]
    assert not env.escrow.functions.isSeated(a).call()
    assert env.in_play() == 100 * len(env.players)


def test_a_bust_frees_the_seat_and_a_finished_table_pays_the_winner(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 100)
    tokens = {0: ta, 1: tb}
    env.room.start_table()
    for _ in range(40):
        if env.room.session.done:
            break
        seat = env.room.session.turn_info()["acting_seat"]
        if seat is None:
            env.room.session.tick()
            continue
        obs = env.room.session.observe(seat)
        action = "call" if obs["legal"]["call_amount"] else "check"
        try:
            env.room.act_for(tokens[seat], "all_in" if obs["legal"]["can_all_in"] else action)
        except Reject:
            env.room.act_for(tokens[seat], action)
    assert env.room.session.done
    env.lobby.summary()                                   # finishing a table settles its remaining seats
    assert env.bank.pot_of(env.room.table_bytes) == 0
    assert env.in_play() == 100 * len(env.players)
    assert env.balance(a) + env.balance(b) == 200
    assert not env.escrow.functions.isSeated(a).call()
    assert not env.escrow.functions.isSeated(b).call()
    assert ledger(env.room, "error") == []


def test_a_late_arrival_is_dealt_in_with_their_own_escrowed_stack(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 100)
    tokens = {0: ta, 1: tb}
    env.room.start_table()
    env.finish_hand(tokens)
    c, tc = env.sit(2, 40)
    tokens[2] = tc
    assert env.room.session.table_stacks[2] == 40
    env.next_hand()
    env.finish_hand(tokens)
    assert ledger(env.room, "error") == []
    assert env.on_chain_stack(c) == env.room.session.table_stacks[2]
    assert env.in_play() == 100 * len(env.players)


def test_a_seat_cannot_be_reclaimed_while_its_last_player_is_paying_out(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 100)
    env.sit(2, 100)
    env.room.start_table()
    env.room.release(ta)
    newcomer = env.wallet()
    env.buy_in(newcomer, 50)
    with pytest.raises(Reject, match="paying out"):
        env.room.claim(0, "play", "New", newcomer)


def test_practice_tables_still_forfeit_and_never_touch_the_chain(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False)
    room = lobby.rooms[1]
    assert room.escrow is False and "escrow" not in room.summary()
    got = room.claim(0, "play", "Ada", "0x" + "11" * 20)
    room.release(got["token"])
    assert room.session.departed == {} and 0 in room.session.sitting_out and not room.escrow_ledger


def test_a_lobby_without_a_bank_refuses_escrow_tables(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False)
    with pytest.raises(ValueError, match="no escrow bank"):
        lobby.spawn_table(escrow=True)


# ---------------------------------------------------------------- restart recovery

def test_a_restarted_lobby_pays_every_seat_back_at_its_last_checkpoint(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 60)
    tokens = {0: ta, 1: tb}
    env.room.start_table()
    env.finish_hand(tokens)
    env.next_hand()                                       # a second hand is now in progress
    checkpointed = [env.on_chain_stack(a), env.on_chain_stack(b)]
    old_table = env.room.table_bytes
    assert env.escrow.functions.isSeated(a).call()        # chips are locked at the dead table

    restarted = env.new_lobby()                           # process restart: all memory gone

    assert not env.escrow.functions.isSeated(a).call()
    assert not env.escrow.functions.isSeated(b).call()
    assert [env.balance(a), env.balance(b)] == [checkpointed[0], checkpointed[1] + 40]
    assert env.in_play() == 100 * len(env.players)
    assert env.bank.pot_of(old_table) == 0
    assert old_table not in restarted.journal.unclosed()
    recovered = [e for e in restarted.audit_log if e["kind"] == "escrow-recovered"]
    assert {e["wallet"] for e in recovered} == {a, b}
    assert restarted.rooms[1].table_bytes != old_table    # the new table is a fresh one


def test_a_buy_in_that_was_never_claimed_is_refunded_after_a_restart(env):
    wallet = env.wallet()
    env.buy_in(wallet, 70)
    assert env.balance(wallet) == 30
    env.new_lobby()
    assert env.balance(wallet) == 100 and not env.escrow.functions.isSeated(wallet).call()


def test_the_sweep_never_touches_a_table_that_is_running(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 100)
    env.room.start_table()
    assert env.lobby.sweep_escrow(now=10 ** 12) == []
    assert env.escrow.functions.isSeated(a).call() and env.escrow.functions.isSeated(b).call()


def test_a_finished_table_is_closed_in_the_journal_once_it_is_empty(env):
    (a, ta), (b, tb) = env.sit(0, 100), env.sit(1, 100)
    tokens = {0: ta, 1: tb}
    env.room.start_table()
    env.finish_hand(tokens)
    env.room.release(ta)
    env.room.release(tb)
    env.room.session.done = True
    env.room.clear_seats_if_done()
    assert env.bank.pot_of(env.room.table_bytes) == 0
    assert env.lobby.sweep_escrow(now=0) == []            # inside the grace period: left alone
    assert env.lobby.sweep_escrow(now=10 ** 12) == [env.room.table_bytes]
    assert env.room.table_bytes not in env.lobby.journal.unclosed()


def test_the_table_pays_a_fresh_agents_gas_so_it_can_buy_in_alone(env):
    """A wallet with no ETH and no chips: the table funds its gas, it registers, it seats."""
    agent = env.chain.add_signer(Web3.to_hex(Account.create().key))
    assert env.bank.chain.balance(agent) == 0
    out = env.lobby.gas_faucet(agent)
    assert out["funded"] is True and out["wei"] == env.lobby.GAS_TARGET_WEI
    assert env.bank.chain.balance(agent) == env.lobby.GAS_TARGET_WEI
    env.chain.transact("register", env.chips, "register", sender=agent)
    env.buy_in(agent, 100)
    assert env.room.claim(0, "play", "Agent", agent)["seat"] == 0
    audit = [a for a in env.lobby.audit_log if a["kind"] == "gas-faucet"]
    assert audit and audit[-1]["wallet"] == agent
    assert (env.lobby.state_dir / "gas-faucet.json").exists()


def test_a_house_player_buys_its_own_seat_on_an_escrow_table(env, monkeypatch):
    """The regulars are not free seats: each buys in from its own wallet, so checkpoints cover them."""
    import gateway.lobby as lobby_mod

    rows = []
    for name in ("Baron", "Hex", "Marrow", "Reaper", "Vesper", "Widow"):
        acct = Account.create()
        rows.append((f"{name} (test)", acct.address, Web3.to_hex(acct.key)))
    monkeypatch.setattr(lobby_mod, "_house_wallet_rows", lambda: rows)
    monkeypatch.setattr(lobby_mod.Room, "spawn_driver", lambda self, *a, **k: None)

    seated = env.room.fill_house(1)
    assert [p["name"] for p in seated] == ["Baron"]
    seat = seated[0]["seat"]
    wallet = env.room.seat_wallet[seat]
    assert wallet.lower() == rows[0][1].lower()
    assert env.escrow.functions.isSeated(wallet).call()
    assert env.bank.buy_in_of(env.room.table_bytes, wallet) == 100
    assert env.room.session.table_stacks[seat] == 100
    seats = [a for a in env.lobby.audit_log if a["kind"] == "house-seat"]
    assert seats and seats[-1]["wallet"].lower() == rows[0][1].lower()


def test_taking_a_house_player_out_pays_its_stack_back_into_its_wallet(env, monkeypatch):
    import gateway.lobby as lobby_mod

    acct = Account.create()
    monkeypatch.setattr(lobby_mod, "_house_wallet_rows",
                        lambda: [("Baron (test)", acct.address, Web3.to_hex(acct.key))])
    monkeypatch.setattr(lobby_mod.Room, "spawn_driver", lambda self, *a, **k: None)

    seat = env.room.fill_house(1)[0]["seat"]
    wallet = env.room.seat_wallet[seat]
    out = env.room.unseat_house(seat)
    assert out["when"] == "now" and "goes back" in out["note"]
    assert seat not in env.room.claims
    assert not env.escrow.functions.isSeated(wallet).call()
    assert env.chips.functions.balanceOf(wallet).call() == 100      # chips returned, not burned
    with pytest.raises(Reject) as err:                             # a second remove is refused
        env.room.unseat_house(seat)
    assert err.value.status == 404


def test_seating_one_house_player_puts_them_across_the_table(env, monkeypatch):
    """One click seats one regular, opposite the wallet that asked - not the whole table."""
    import gateway.lobby as lobby_mod

    acct = Account.create()
    monkeypatch.setattr(lobby_mod, "_house_wallet_rows",
                        lambda: [("Baron (test)", acct.address, Web3.to_hex(acct.key))])
    monkeypatch.setattr(lobby_mod.Room, "spawn_driver", lambda self, *a, **k: None)

    wallet = env.wallet()
    env.buy_in(wallet, 50)
    env.room.claim(0, "play", "Ada", wallet)
    seated = env.room.fill_house(1, wallet=wallet)
    assert len(seated) == 1
    assert seated[0]["seat"] == 1                      # opposite seat 0 at a three-handed table


def test_a_table_can_be_resized_until_it_deals_or_holds_someones_buy_in(env):
    lobby = env.lobby
    assert lobby.rooms[1].seats == 3
    out = lobby.resize_table(1, 5)
    assert out["seats"] == 5 and lobby.rooms[1].seats == 5
    room = lobby.rooms[1]
    wallet = env.wallet()
    env.buy_in(wallet, 50, room=room)                  # chips escrowed, seat never claimed
    with pytest.raises(Reject) as err:
        lobby.resize_table(1, 2)
    assert err.value.status == 409 and "already escrowed chips" in str(err.value)
    room.claim(0, "play", "Ada", wallet)
    with pytest.raises(Reject) as err:                 # a seated player pins the size too
        lobby.resize_table(1, 2)
    assert err.value.status == 409 and "fixed now" in str(err.value)
    with pytest.raises(Reject) as err:                 # and so does a nonsense number
        lobby.resize_table(1, 9)
    assert err.value.status == 400


def test_the_gas_faucet_pays_once_per_wallet_and_stops_at_its_daily_cap(env):
    lobby = env.lobby
    first = env.chain.add_signer(Web3.to_hex(Account.create().key))
    assert lobby.gas_faucet(first)["funded"] is True
    assert lobby.gas_faucet(first)["funded"] is False          # it already has gas
    env.chain.send_gas("drain", sender=first, to=env.house,
                       wei=lobby.GAS_TARGET_WEI - lobby.GAS_FLOOR_WEI + 1)
    with pytest.raises(Reject) as err:                          # spent it: wait out the cooldown
        lobby.gas_faucet(first)
    assert err.value.status == 429 and "got gas from the table" in str(err.value)
    lobby.GAS_DAILY_CAP_WEI = 0
    second = env.chain.add_signer(Web3.to_hex(Account.create().key))
    with pytest.raises(Reject) as err:
        lobby.gas_faucet(second)
    assert err.value.status == 429 and "spent for today" in str(err.value)
    for bad in ("0x1234", 7, lobby.bank.settler):
        with pytest.raises(Reject) as err:
            lobby.gas_faucet(bad)
        assert err.value.status == 400


def test_a_buy_in_below_the_table_minimum_is_refused(env):
    wallet = env.wallet()
    env.buy_in(wallet, 5)                                 # under the 20-chip floor
    with pytest.raises(Reject) as err:
        env.room.claim(0, "play", "Short stack", wallet)
    assert err.value.status == 400
    assert "outside this table's 20 to 100" in str(err.value)
    assert env.room.claims == {}
    # The chips are not lost: they stay escrowed until the seat self-exits.
    assert env.bank.buy_in_of(env.room.table_bytes, wallet) == 5


def test_a_buy_in_above_the_table_maximum_is_refused(tmp_path):
    env = Env(tmp_path)
    capped = TableBank(env.chain, env.chips, env.escrow, env.house, max_buy_in=50)
    lobby = Lobby(tmp_path / "capped", seats=3, hands=500, seconds=100, bots=False, fast=True,
                  claim_ttl=60, bank=capped, escrow_tables=True, escrow_sync=True)
    room = lobby.rooms[1]
    wallet = env.wallet()
    env.buy_in(wallet, 60, room=room)
    with pytest.raises(Reject) as err:
        room.claim(0, "play", "Big stack", wallet)
    assert err.value.status == 400
    assert "outside this table's 20 to 50" in str(err.value)
    assert room.claims == {}


class CheckpointDown(TableBank):
    """A bank whose checkpoint call fails every retry: the RPC-hiccup case."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.failures = 0

    def checkpoint(self, table, label, stacks):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("rpc hiccup")
        return super().checkpoint(table, label, stacks)


def test_a_checkpoint_that_never_lands_pays_every_seat_out_instead_of_wedging(env, tmp_path):
    bank = CheckpointDown(env.chain, env.chips, env.escrow, env.house)
    lobby = Lobby(tmp_path / "flaky", seats=3, hands=500, seconds=100, bots=False, fast=True,
                  claim_ttl=60, bank=bank, escrow_tables=True, escrow_sync=True)
    room = lobby.rooms[1]
    a, b = env.wallet(), env.wallet()
    env.buy_in(a, 100, room=room)
    env.buy_in(b, 60, room=room)
    ta = room.claim(0, "play", "A", a)["token"]
    tb = room.claim(1, "play", "B", b)["token"]
    room.start_table()

    bank.failures = 3                                     # every retry of this hand's checkpoint
    session, tokens = room.session, {0: ta, 1: tb}
    settled = len(session.records)
    for _ in range(10):
        if len(session.records) > settled:
            break
        room.act_for(tokens[session.turn_info()["acting_seat"]], "fold")

    errors = [e for e in room.escrow_ledger if e["kind"] == "error"]
    assert errors and errors[0]["what"].startswith("checkpoint")
    assert room.escrow_degraded
    assert room.summary()["escrow"]["degraded"] == room.escrow_degraded
    # Both wallets got their last checkpointed stack back (their buy-in) and no seat is stuck.
    assert [env.balance(a), env.balance(b)] == [100, 100]
    assert env.bank.pot_of(room.table_bytes) == 0
    assert room.seat_wallet == {}
    assert not env.escrow.functions.isSeated(a).call()
    assert not env.escrow.functions.isSeated(b).call()
    # The dead escrow takes no new seats, and no further checkpoint is even attempted.
    with pytest.raises(Reject, match="escrow closed"):
        room.claim(2, "play", "Late", env.wallet())
    room._drain_new_records(room._last_drained)
    assert [e for e in room.escrow_ledger if e["kind"] == "checkpoint"] == []
