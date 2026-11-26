"""Play one live funded table on Base Sepolia (84532): Phase 2 items 2-3 evidence.

Two throwaway seats get gas from the house and claim the faucet. Each buy-in
is an envelope-authorized on-chain deposit through LiveTable (attestations
recorded at entry, spend recorded after confirmation). Two independent agent
processes then play the hand over the authenticated gateway, and the engine
outcome settles on-chain exactly once. Writes a non-secret evidence JSON
under deployments/evidence/ and exits non-zero on failure.

The seats are operator-controlled test wallets; the operator attests 18+ and
non-Washington residency for them. Run via ./run-live-table.sh so the
kbird-wallet checkout is importable.
"""

import argparse
import json
import secrets
import sqlite3
import tempfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from web3 import Web3

from scripts import DEFAULT_ENV, fail
from scripts.live_rehearsal import envelope_manager


def run_live_table(chain, manager, chips, escrow, house, *, seat_gas_wei: int, seconds: float,
                   evidence_dir: Path | None, seats_count: int = 2, log=print) -> dict:
    from gateway.demo import run_agents
    from gateway.server import authenticated_handler
    from escrow.live import fresh_seats
    from escrow.live_table import LiveGrant, LiveTable

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)
    first_record = len(chain.records)
    chain.assert_chain()
    buy_in = chips.functions.ALLOTMENT().call()
    log(f"== Dead Man's Hand · live funded table · chain {chain.expected_chain_id} · run {run_id} ==")

    seats = fresh_seats(chain, seats_count)
    tokens = [secrets.token_urlsafe(32) for _ in seats]
    grants = []
    for i, (name, address) in enumerate(seats):
        if chain.balance(address) < seat_gas_wei // 2:
            chain.send_gas(f"gas: house -> {name}", sender=house, to=address,
                           wei=seat_gas_wei - chain.balance(address))
        if not chips.functions.registered(address).call():
            chain.transact(f"faucet: {name} register()", chips, "register", sender=address)
        grants.append(LiveGrant(owner=f"operator-{run_id}", agent=f"agent-{i}", wallet=address,
                                chips=buy_in, token=tokens[i], age_18_plus=True, washington=False))

    with tempfile.TemporaryDirectory(prefix="dmh-live-table-") as temp:
        db = sqlite3.connect(Path(temp) / "live.db", check_same_thread=False)
        table = LiveTable.create(chain, db, manager, chips, escrow, grants, seconds=seconds)
        log(f"table {table.table_id} funded: pot {escrow.functions.pot(table._table_bytes).call()} chips "
            f"from {len(grants)} envelope buy-ins")
        agents = run_agents(table, authenticated_handler(table, table.seat_for_token), tokens)
        receipt = table.receipt()
        history, = table.public_hands()
        db.close()

    if receipt is None:
        raise RuntimeError("the hand finished without a confirmed on-chain settlement")
    payouts = [s["payout"] for s in receipt["seats"]]
    balances = {s["wallet"]: chips.functions.balanceOf(s["wallet"]).call() for s in receipt["seats"]}
    if sum(payouts) != buy_in * len(seats):
        raise RuntimeError("payouts do not conserve the pot")
    for seat in receipt["seats"]:
        if balances[seat["wallet"]] != seat["payout"]:
            raise RuntimeError(f"on-chain balance for {seat['wallet']} disagrees with the receipt")
    if not escrow.functions.settledHands(bytes.fromhex(receipt["hand_id"].removeprefix("0x"))).call():
        raise RuntimeError("settledHands is false after the settlement")
    settles = [r for r in chain.records[first_record:] if r.label.startswith("settle:")]
    if len(settles) != 1:
        raise RuntimeError(f"expected exactly one settlement transaction, found {len(settles)}")

    report = {
        "schema": "dmh.live-table/1", "run_id": run_id, "mode": "live-table",
        "chain_id": chain.expected_chain_id, "explorer": chain.explorer,
        "finished_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "contracts": {"DeadMansHandChips": chips.address, "TableEscrow": escrow.address},
        "table_id": table.table_id, "hand_id": receipt["hand_id"],
        "attestation": "operator-attested scripted seats: 18+ and non-Washington, recorded per seat at entry",
        "seats": [{"agent": s["agent"], "wallet": s["wallet"], "url": chain.address_url(s["wallet"]),
                   "buy_in": s["buy_in"], "payout": s["payout"]} for s in receipt["seats"]],
        "agents": agents,
        "hands": history["history"],
        "receipt": receipt,
        "transactions": [r.as_dict() for r in chain.records[first_record:]],
        "result": "PASS",
    }
    log(f"hand settled: payouts {payouts}, settle tx {receipt['settle_tx']}")
    log(f"settle link: {receipt['settle_url'] or 'local chain'}")
    if evidence_dir is not None:
        out = Path(evidence_dir) / f"phase2-live-table-{run_id}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n")
        report["evidence_file"] = str(out)
        log(f"evidence: {out}")
    return report


def main(argv=None) -> None:
    from escrow.chain import TxFailed, WrongChain
    from escrow.live import DEPLOYMENT_FILE, EVIDENCE_DIR, connect_house, load_deployment

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--deployment", type=Path, default=DEPLOYMENT_FILE)
    parser.add_argument("--seat-gas-eth", type=Decimal, default=Decimal("0.001"),
                        help="test-ETH gas per seat (default 0.001, max 0.01)")
    parser.add_argument("--seconds", type=float, default=2.0, help="per-decision clock (default 2)")
    parser.add_argument("--seats", type=int, default=2, choices=range(2, 7), help="funded seats (default 2)")
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="dmh-envelopes-") as temp:
        manager = envelope_manager(Path(temp))
        try:
            chain, house = connect_house(args.env)
            chips, escrow, _ = load_deployment(chain, args.deployment)
            report = run_live_table(chain, manager, chips, escrow, house,
                                    seat_gas_wei=Web3.to_wei(args.seat_gas_eth, "ether"),
                                    seconds=args.seconds, evidence_dir=args.evidence_dir,
                                    seats_count=args.seats)
        except (WrongChain, TxFailed, OSError, KeyError, ValueError, RuntimeError) as exc:
            fail(f"{type(exc).__name__}: {exc}")
    raise SystemExit(0 if report["result"] == "PASS" else 1)


if __name__ == "__main__":
    main()
