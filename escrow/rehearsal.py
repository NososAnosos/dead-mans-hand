"""Run one local hand with disposable kbird envelopes and faucet balances."""

import argparse
import json
import os
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from engine.actions import AllIn, Call
from escrow.ledger import BuyIn, Escrow

# Local fixture address only. This offline rehearsal has no RPC transport; the
# Base Sepolia exit rehearsal (escrow/live.py) passes the deployed escrow address.
ESCROW_ADDRESS = "0x" + "ec" * 20


def open_buy_in(manager, table: str, wallet: str, chips: int, escrow_address: str = ESCROW_ADDRESS) -> BuyIn:
    """Local (ledger-only) buy-in: one escrow-locked envelope, authorized through the DMH guard.

    The guard enforces the escrow allowlist for every action type (audit P1-1)
    and raises ``EnvelopeDenied`` (a ``ValueError``) on any denial. The local
    ledger's single-use envelope table consumes the envelope when the hand is
    played. The on-chain path in ``escrow/live.py`` also records the spend.
    """
    from escrow.authorize import POLICY_CHAIN, EnvelopeGuard, buy_in_scope

    guard = EnvelopeGuard(manager)
    scope = buy_in_scope(guard, table, wallet, chips, escrow_address)
    guard.authorize(scope.id, chain=POLICY_CHAIN, target=escrow_address, amount=chips, action_type="buy_in")
    return BuyIn(table, wallet, scope.id, chips, scope.expires_at)


def main() -> None:
    from core.envelopes import ScopedEnvelopeManager

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", action="store_true", help="fund independent HTTP agents for one hand")
    parser.add_argument("--seats", type=int, choices=(2, 6), help="seat count for the gateway rehearsal")
    parser.add_argument("--state-dir", type=Path, help="retain or resume a funded gateway rehearsal")
    args = parser.parse_args()
    if (args.seats or args.state_dir) and not args.gateway:
        parser.error("--seats and --state-dir require --gateway")
    with tempfile.TemporaryDirectory() as temp, closing(sqlite3.connect(":memory:")) as db:
        manager = ScopedEnvelopeManager(storage_path=str(Path(temp) / "envelopes.json"),
                                        key_material=secrets.token_bytes(32))
        if args.gateway:
            result = funded_rehearsal(manager, args.state_dir or Path(temp), args.seats)
            print(json.dumps(result, indent=2))
            return
        demo_time = int(time.time())
        escrow = Escrow(db, clock=lambda: demo_time)
        table = "demo-table"
        seats = []
        for wallet in ("0x" + "11" * 20, "0x" + "22" * 20):
            escrow.register(wallet)
            seats.append(open_buy_in(manager, table, wallet, escrow.ALLOTMENT))
        receipt = escrow.play_hand("demo-1", table, seats, [AllIn(), Call()], seed=b"dmh-phase2")
        raw_transfer = manager.evaluate_policy(
            seats[0].envelope, "base", seats[1].wallet, 1, "raw_transfer"
        )
        if raw_transfer["allowed"]:
            raise RuntimeError("expected wallet policy to reject raw transfer")
        busted_wallet = next(seat.wallet for seat in seats if escrow.balance(seat.wallet) == 0)
        demo_time += escrow.REFILL_COOLDOWN
        escrow.refill(busted_wallet)
        print(json.dumps({
            "receipt": receipt, "raw_transfer_policy": raw_transfer["reason"],
            "after_simulated_cooldown": {"wallet": busted_wallet, "chips": escrow.balance(busted_wallet)},
        }, indent=2))


def funded_rehearsal(manager, directory, seats):
    import fcntl

    directory.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        stat = os.fstat(fd)
        if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
            raise ValueError("the rehearsal state directory must be private to its owner (mode 0700)")
        fcntl.flock(fd, fcntl.LOCK_EX)
        with closing(sqlite3.connect(directory / "ledger.sqlite", check_same_thread=False)) as db:
            return play_funded_agents(manager, Escrow(db), directory / "seats.json", seats)
    finally:
        os.close(fd)


def play_funded_agents(manager, escrow, credentials, seats):
    from escrow.funded import FundedTable, SeatGrant
    from gateway.demo import run_agents
    from gateway.server import authenticated_handler

    table = "gateway-demo"
    exists = escrow.db.execute("SELECT 1 FROM funded_tables WHERE id=?", (table,)).fetchone()
    if exists or credentials.exists():
        tokens = json.loads(credentials.read_text())
        if seats is not None and len(tokens) != seats:
            raise ValueError("seat count differs from the saved rehearsal")
    else:
        tokens = [secrets.token_urlsafe(32) for _ in range(seats or 6)]
        with tempfile.NamedTemporaryFile(mode="w", dir=credentials.parent, delete=False) as file:
            json.dump(tokens, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(file.name, credentials)
    if exists:
        room = FundedTable(escrow, table)
        if [room.seat_for_token(token) for token in tokens] != list(range(len(room.seats))):
            raise ValueError("saved credentials do not match funded seats")
    else:
        grants = []
        for seat, token in enumerate(tokens):
            wallet = "0x" + f"{seat + 1:02x}" * 20
            escrow.register(wallet)
            buy_in = open_buy_in(manager, table, wallet, escrow.ALLOTMENT)
            grants.append(SeatGrant(f"demo-owner-{seat}", f"demo-agent-{seat}", buy_in, token))
        room = FundedTable.create(escrow, table, grants, seconds=0.25)

    agents = []
    if room.receipt() is None:
        agents = run_agents(room, authenticated_handler(room, room.seat_for_token), tokens)
        if not exists and not all(agent["accepted"] for agent in agents):
            raise RuntimeError("a rehearsal agent did not submit an accepted action")
    receipt = room.receipt()
    history, = room.public_hands()
    payouts = [entry["payout"] for entry in receipt["seats"]]
    if payouts != history["history"][-1]["stacks"] or payouts != [
        escrow.balance(seat.wallet) for seat in room.seats
    ]:
        raise RuntimeError("gateway history, escrow receipt and balances disagree")
    return {"agents": agents, "receipt": receipt}


if __name__ == "__main__":
    main()
