import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest

from engine import shuffle
from escrow.funded import FundedTable, SeatGrant
from escrow.ledger import BuyIn, Escrow
from gateway.server import authenticated_handler
from gateway.session import Reject
from tests.test_gateway import http_request


def grants_for(escrow, amounts=(100, 100)):
    grants = []
    for i, amount in enumerate(amounts):
        wallet = f"wallet-{i}"
        escrow.register(wallet)
        buy = BuyIn("room", wallet, f"env-{i}", amount, 1100)
        grants.append(SeatGrant(f"owner-{i}", f"agent-{i}", buy, f"private-seat-token-{i}"))
    return grants


def action(turn, kind, **fields):
    return dict(schema="holdem.act/1", hand_id=1, turn=turn, action=kind, **fields)


def test_reservation_is_atomic_bound_and_safe_to_retry():
    with closing(sqlite3.connect(":memory:")) as db:
        escrow = Escrow(db, clock=lambda: 1000)
        first, second = grants_for(escrow)
        expired = replace(second, buy_in=replace(second.buy_in, expires_at=1000))
        with pytest.raises(ValueError, match="expired"):
            FundedTable.create(escrow, "room", [first, expired])
        assert escrow.balance("wallet-0") == 100
        assert db.execute("SELECT COUNT(*) FROM spent_envelopes").fetchone() == (0,)

        for _ in range(2):
            room = FundedTable.create(escrow, "room", [first, second])
            assert escrow.balance("wallet-0") == 0
        with pytest.raises(ValueError, match="different"):
            FundedTable.create(escrow, "room", [second, first])
        assert first.token not in " ".join(db.iterdump())
        handler = authenticated_handler(room, room.seat_for_token)
        for token, status in [(first.token, 202), ("wrong", 401), (second.token, 200)]:
            assert http_request(room, "GET", "/observation", token, handler=handler)[0] == status
        status, obs = http_request(room, "GET", "/observation", first.token, handler=handler)
        assert status == 200 and obs["seat"] == 0
        assert "wallet-" not in json.dumps(obs) and "owner-" not in json.dumps(obs)
        assert http_request(room, "POST", "/action", second.token, action(0, "fold"),
                            handler=handler)[0] == 409
        assert http_request(room, "POST", "/action", first.token, action(0, "fold"),
                            handler=handler)[0] == 200


def test_restart_preserves_readiness_cards_pending_action_clock_and_invalid_budget(tmp_path):
    path = tmp_path / "ledger"
    now = [1000.0]
    with closing(sqlite3.connect(path)) as db:
        escrow = Escrow(db, clock=lambda: now[0])
        room = FundedTable.create(escrow, "room", grants_for(escrow), seconds=5)
        assert room.observe(0) == {"waiting_for_seats": 1}
    now[0] = 1200.0
    with closing(sqlite3.connect(path)) as db:
        escrow = Escrow(db, clock=lambda: now[0])
        room = FundedTable(escrow, "room")
        with pytest.raises(ValueError, match="busted"):
            escrow.refill("wallet-0")
        before = room.observe(1)
        assert before["time_remaining_ms"] == 5000
        assert room.submit(0, action(0, "call"))["accepted"]
    now[0] += 2
    with closing(sqlite3.connect(path)) as db:
        room = FundedTable(Escrow(db, clock=lambda: now[0]), "room")
        assert room.observe(1) == dict(before, time_remaining_ms=3000)
        with pytest.raises(Reject, match="cannot act"):
            room.submit(0, action(0, "fold"))
        now[0] += 3
        assert room.observe(1)["history"][-1]["action"] == "call"
        with pytest.raises(Reject) as rejected:
            room.submit(1, action(1, "not-a-real-action"))
        assert rejected.value.status == 422
        assert "not-a-real-action" not in " ".join(db.iterdump())
    with closing(sqlite3.connect(path)) as db:
        room = FundedTable(Escrow(db, clock=lambda: now[0]), "room")
        with pytest.raises(Reject) as rejected:
            room.submit(1, action(1, "call"))
        assert rejected.value.status == 422
        with pytest.raises(Reject, match="cannot act"):
            room.submit(1, action(1, "check"))
        now[0] += 5
        actions = [e for e in room.observe(0)["history"] if e["type"] == "action"]
        assert [(e["action"], e["source"]) for e in actions] == [("call", "agent"), ("check", "invalid")]
        now[0] += 100
        history, = room.public_hands()
        assert any(e.get("source") == "timeout" for e in history["history"])
        assert history["table"] == room.receipt()["table"]
        assert sum(s["payout"] for s in room.receipt()["seats"]) == 200


def test_concurrent_recovery_of_side_pot_credits_each_wallet_once(tmp_path):
    path = tmp_path / "ledger"
    now = [1000.0]
    with closing(sqlite3.connect(path)) as db:
        escrow = Escrow(db, clock=lambda: now[0])
        grants = grants_for(escrow, [25, 50, 100])
        room = FundedTable.create(escrow, "room", grants, seconds=1)
        for i in range(3):
            room.observe(i)
        for i in range(3):
            room.submit(i, action(i, "all_in"))
            now[0] += 1

    def finish():
        with closing(sqlite3.connect(path)) as db:
            room = FundedTable(Escrow(db, clock=lambda: now[0]), "room")
            return room.receipt()

    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(pool.map(lambda _: finish(), range(4)))
    assert all(r == receipts[0] for r in receipts)
    assert [p["amount"] for p in receipts[0]["pots"]] == [75, 50]
    assert receipts[0]["seats"][2]["returned_excess"] == 50
    with closing(sqlite3.connect(path)) as db:
        escrow = Escrow(db, clock=lambda: now[0])
        final = FundedTable(escrow, "room").public_hands()[0]["history"][-1]
        for i, seat in enumerate(receipts[0]["seats"]):
            assert (seat["owner"], seat["agent"]) == (grants[i].owner, grants[i].agent)
            assert seat["payout"] == final["stacks"][i]
            assert escrow.balance(seat["wallet"]) == 100 - seat["buy_in"] + seat["payout"]


def test_failed_settlement_rolls_back_credits_and_releases_locks_only_on_commit(monkeypatch):
    monkeypatch.setattr(shuffle, "new_seed", lambda: b"dmh-phase2")
    with closing(sqlite3.connect(":memory:")) as db:
        now = [1000.0]
        escrow = Escrow(db, clock=lambda: now[0])
        room = FundedTable.create(escrow, "room", grants_for(escrow), seconds=1)
        room.observe(0)
        room.observe(1)
        room.submit(0, action(0, "all_in"))
        now[0] += 1
        room.submit(1, action(1, "call"))
        db.execute("""CREATE TRIGGER interrupt_receipt BEFORE UPDATE OF receipt ON funded_tables
                      BEGIN SELECT RAISE(ABORT, 'interrupted settlement'); END""")
        now[0] += 60
        with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
            room.tick()
        assert [escrow.balance(f"wallet-{i}") for i in range(2)] == [0, 0]
        with pytest.raises(ValueError):
            escrow.refill("wallet-0")
        db.execute("DROP TRIGGER interrupt_receipt")
        receipt = room.receipt()
        assert [seat["payout"] for seat in receipt["seats"]] == [200, 0]
        escrow.refill("wallet-1")
        assert escrow.balance("wallet-1") == 100
        assert room.receipt() == receipt
