"""Live funded tables on the offline chain: deposits, journal, one settlement."""

import json
import sqlite3

import pytest
from eth_account import Account
from web3 import Web3

from escrow.chain import TxFailed
from escrow.live_table import LiveGrant, LiveTable
from tests.test_chain_transport import FakeEnvelopes, fund, local_house


def live_env():
    chain, house = local_house()
    chips, _ = chain.deploy("chips", "DeadMansHandChips", sender=house)
    escrow, _ = chain.deploy("escrow", "TableEscrow", chips.address, house, 600, sender=house)
    chain.transact("wire", chips, "setEscrow", escrow.address, sender=house)
    return chain, house, chips, escrow


def grants_for(chain, chips, count=2):
    grants = []
    for i in range(count):
        account = Account.create()
        fund(chain, account.address, ether=1)
        chain.add_signer(Web3.to_hex(account.key))
        chain.transact(f"faucet: seat-{i} register()", chips, "register", sender=account.address)
        grants.append(LiveGrant(owner=f"owner-{i}", agent=f"agent-{i}", wallet=account.address,
                                chips=100, token=f"live-token-{i}", age_18_plus=True,
                                washington=False))
    return grants


def action(turn, kind, **fields):
    return dict(schema="holdem.act/1", hand_id=1, turn=turn, action=kind, **fields)


def open_table(tmp_path, monkeypatch=None, seconds=5):
    chain, house, chips, escrow = live_env()
    now = [1000.0]
    db = sqlite3.connect(tmp_path / "live.db", check_same_thread=False)
    manager = FakeEnvelopes()
    grants = grants_for(chain, chips)
    table = LiveTable.create(chain, db, manager, chips, escrow, grants, seconds=seconds,
                             clock=lambda: now[0])
    return chain, house, chips, escrow, db, manager, grants, table, now


def finish_hand(table, now):
    table.observe(0)
    table.observe(1)
    table.submit(0, action(0, "all_in"))
    now[0] += 5
    table.submit(1, action(1, "call"))
    now[0] += 5
    table.tick()


def test_live_hand_deposits_play_and_settles_on_chain_once(tmp_path):
    chain, house, chips, escrow, db, manager, grants, table, now = open_table(tmp_path)
    table_bytes = bytes.fromhex(table.table_id.removeprefix("0x"))
    for grant in grants:
        assert escrow.functions.buyIn(table_bytes, grant.wallet).call() == 100
        assert chips.functions.balanceOf(grant.wallet).call() == 0
    assert escrow.functions.pot(table_bytes).call() == 200
    assert manager.spends == [("env-0", 100), ("env-1", 100)]
    assert table.seat_for_token("live-token-0") == 0
    assert table.seat_for_token("wrong") is None

    finish_hand(table, now)
    receipt = table.receipt()
    assert receipt is not None and receipt["schema"] == "dmh.live-settlement/1"
    assert receipt["chain_id"] == chain.expected_chain_id
    assert receipt["settle_tx"].startswith("0x")
    payouts = [s["payout"] for s in receipt["seats"]]
    assert sum(payouts) == 200
    wallets = [g.wallet for g in grants]
    for seat in receipt["seats"]:
        assert chips.functions.balanceOf(seat["wallet"]).call() == seat["payout"]
        index = wallets.index(seat["wallet"])
        assert (seat["owner"], seat["agent"]) == (f"owner-{index}", f"agent-{index}")
    assert escrow.functions.settledHands(bytes.fromhex(receipt["hand_id"].removeprefix("0x"))).call()
    assert escrow.functions.pot(table_bytes).call() == 0

    settles = [r for r in chain.records if r.label.startswith("settle:")]
    assert len(settles) == 1
    assert table.receipt() == receipt  # replay returns the stored receipt


def test_attestation_gate_runs_before_any_envelope_or_transaction(tmp_path):
    from escrow.live_table import SCHEMA

    chain, house, chips, escrow = live_env()
    db = sqlite3.connect(tmp_path / "live.db")
    db.executescript(SCHEMA)
    manager = FakeEnvelopes()
    grants = grants_for(chain, chips)
    transactions = len(chain.records)

    for bad in (LiveGrant(**{**grants[0].__dict__, "age_18_plus": False}),
                LiveGrant(**{**grants[1].__dict__, "washington": True})):
        with pytest.raises(ValueError, match="attestation"):
            LiveTable.create(chain, db, manager, chips, escrow, [grants[0], bad])
    assert manager.envelopes == {}
    assert len(chain.records) == transactions
    assert db.execute("SELECT COUNT(*) FROM live_tables").fetchone() == (0,)


def test_restart_mid_hand_resumes_clock_and_settles_once(tmp_path):
    chain, house, chips, escrow, db, manager, grants, table, now = open_table(tmp_path)
    table.observe(0)
    table.observe(1)
    table.submit(0, action(0, "all_in"))
    db.close()

    now[0] += 2
    db2 = sqlite3.connect(tmp_path / "live.db", check_same_thread=False)
    reopened = LiveTable(chain, db2, chips, escrow, table.table_id, clock=lambda: now[0])
    before = reopened.observe(1)
    assert before["time_remaining_ms"] == 3000
    with pytest.raises(Exception, match="cannot act"):
        reopened.submit(0, action(0, "fold"))
    now[0] += 3
    assert reopened.observe(1)["history"][-1]["action"] == "all_in"
    reopened.submit(1, action(1, "call"))
    now[0] += 5
    reopened.tick()
    receipt = reopened.receipt()
    assert receipt is not None
    assert sum(s["payout"] for s in receipt["seats"]) == 200
    assert len([r for r in chain.records if r.label.startswith("settle:")]) == 1


def test_live_table_runner_produces_passing_evidence(tmp_path):
    from scripts.live_table_run import run_live_table

    chain, house, chips, escrow = live_env()
    report = run_live_table(chain, FakeEnvelopes(), chips, escrow, house,
                            seat_gas_wei=Web3.to_wei("0.001", "ether"), seconds=0.25,
                            evidence_dir=tmp_path, log=lambda message: None)
    assert report["result"] == "PASS"
    assert {a["role"] for a in report["agents"]} == {"house", "guest"}
    assert all(a["accepted"] > 0 for a in report["agents"])
    assert len(report["transactions"]) > 0
    assert all(tx["mined"] and tx["status"] == 1 for tx in report["transactions"]
               if not tx["label"].startswith("probe"))
    payouts = [s["payout"] for s in report["receipt"]["seats"]]
    assert sum(payouts) == 200
    evidence = json.loads((tmp_path / f"phase2-live-table-{report['run_id']}.json").read_text())
    assert evidence["receipt"]["settle_tx"] == report["receipt"]["settle_tx"]
    assert evidence["attestation"].startswith("operator-attested")


def test_crash_between_outcome_and_settle_recovers_without_resending(tmp_path, monkeypatch):
    chain, house, chips, escrow, db, manager, grants, table, now = open_table(tmp_path)
    real_transact = chain.transact

    def flaky(label, *args, **kwargs):
        if label.startswith("settle:"):
            raise TxFailed(label, "simulated crash before broadcast")
        return real_transact(label, *args, **kwargs)

    monkeypatch.setattr(chain, "transact", flaky)
    table.observe(0)
    table.observe(1)
    table.submit(0, action(0, "all_in"))
    now[0] += 5
    table.submit(1, action(1, "call"))
    now[0] += 5
    with pytest.raises(TxFailed, match="simulated crash"):
        table.tick()
    row = db.execute("SELECT receipt, settle_tx FROM live_tables").fetchone()
    assert row[0] is not None and row[1] is None  # outcome durable, settlement pending
    with pytest.raises(TxFailed, match="simulated crash"):
        table.receipt()  # issuing the receipt retries the pending settlement

    # An external settle (same inputs, settler key) lands before we recover.
    monkeypatch.setattr(chain, "transact", real_transact)
    receipt_json = json.loads(row[0])
    players = [Web3.to_checksum_address(s["wallet"]) for s in receipt_json["seats"]]
    payouts = [s["payout"] for s in receipt_json["seats"]]
    external = real_transact("settle: external", escrow, "settle", table.hand_id,
                             table._table_bytes, players, payouts, sender=house)
    recovered = table.receipt()
    assert recovered is not None
    assert recovered["settle_tx"] == external.hash  # located from logs, not resent
    assert len([r for r in chain.records if r.label.startswith("settle:")]) == 1
