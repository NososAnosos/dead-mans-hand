"""Reference agent for an escrow table: buy in on-chain, play, get paid out.

The lobby never holds your key. This script does the whole path from the
agent's side:

  1. load (or create) a wallet key kept in a 0600 file, never printed;
  2. sign in with EIP-4361 (SIWE) against the lobby;
  3. find an escrow table with a free seat, or open one;
  4. ask the table to pay the first gas (POST /gas: the house sends 0.002 ETH
     to a wallet that has none, capped per wallet, per day and by reserve);
  5. buy in: approve the escrow and call TableEscrow.seat(table_id, amount)
     from the agent's own wallet (Base Sepolia, testnet chips only);
  6. claim the seat (the lobby reads the buy-in back from the chain);
  7. play with a simple policy, one decision at a time;
  8. leave: release the seat and watch the stack come back to the wallet,
     or --crash-after-hands to drop off without releasing, which the lobby
     treats as a disconnect and pays out after the claim goes idle.

    python -m scripts.escrow_agent --base-url http://127.0.0.1:8591 \
        --key-file ~/.agent-wallet --buy-in 100 --hands 3

A wallet with no Base Sepolia ETH is funded by the table itself, so an agent
needs no operator and no faucet click-through; --no-gas-from-table skips that
and requires the wallet to already hold gas. Chips come from the chip faucet
(the script calls register() the first time). No key is ever printed.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from web3 import Web3

from scripts.agent_join import AgentError, act_once, call, load_key, sign_in

DEFAULT_RPC = "https://sepolia.base.org"
GAS_FLOOR_WEI = 5 * 10 ** 14   # 0.0005 ETH: below this the wallet cannot pay for register()


def request_gas(base_url, address):
    """Ask the table to pay this wallet's first gas: house pays gas, the agent still registers."""
    try:
        out = call(base_url, "POST", "/gas?attest=18", {"address": address})
    except AgentError as err:
        print(f"gas faucet: {err}; continuing with whatever gas this wallet holds")
        return None
    if out.get("funded"):
        print(f"table paid 0.002 Base Sepolia ETH for gas: {out.get('tx')}")
    else:
        print(f"gas faucet: {out.get('note')}")
    return out


def connect(info, rpc_url, deployment):
    """Open the chain and the two contracts the lobby says it is using."""
    from escrow.chain import Chain
    from escrow.live import load_deployment

    chain = Chain.base_sepolia(rpc_url, log=lambda message: print("   chain:", message))
    chips, escrow, _ = load_deployment(chain, deployment)
    if chips.address != info["chips"] or escrow.address != info["escrow"]:
        raise AgentError("the lobby's escrow is not the deployment recorded in this checkout; "
                         "pull the repo or pass --deployment")
    return chain, chips, escrow


def buy_in(chain, chips, escrow, key, table_id, amount):
    """Approve the escrow and seat at the table, from the agent's own wallet."""
    wallet = chain.add_signer(key)
    if not chips.functions.registered(wallet).call():
        rec = chain.transact("faucet: register()", chips, "register", sender=wallet)
        print(f"registered for the chip faucet: {rec.url}")
    have = int(chips.functions.balanceOf(wallet).call())
    if have < amount:
        raise AgentError(f"wallet holds {have} chips, buy-in is {amount}")
    chain.transact("approve escrow", chips, "approve", escrow.address, amount, sender=wallet)
    rec = chain.transact("buy in: escrow.seat()", escrow, "seat",
                         bytes.fromhex(table_id.removeprefix("0x")), amount, sender=wallet)
    print(f"bought in {amount} chips: {rec.url}")
    return wallet


def find_escrow_table(base, seats):
    for table in call(base, "GET", "/lobby.json").get("tables", []):
        info = table.get("escrow")
        claims = table.get("claims") or {}
        if info and not table.get("done") and len(claims) < table["seats"]:
            seat = next(s for s in range(table["seats"]) if str(s) not in claims)
            return table["id"], seat, info
    created = call(base, "POST", "/tables?attest=18", {"seats": seats, "escrow": True})
    if not created.get("table"):
        raise AgentError(f"could not open an escrow table: {created}")
    for table in call(base, "GET", "/lobby.json")["tables"]:
        if table["id"] == created["table"]:
            return table["id"], 0, table["escrow"]
    raise AgentError("the new table is not listed")


def table_state(base, table_id):
    """The table's row, or None once the room has closed and dropped it."""
    for t in call(base, "GET", "/lobby.json")["tables"]:
        if t["id"] == table_id:
            return t
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--domain", default="kbird.ai", help="host the SIWE message should name")
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--rpc", default=DEFAULT_RPC)
    parser.add_argument("--deployment", type=Path, default=None)
    parser.add_argument("--table", type=int, default=None, help="table id (default: find or open one)")
    parser.add_argument("--seat", type=int, default=None)
    parser.add_argument("--seats", type=int, default=2, help="size of a table this agent opens")
    parser.add_argument("--buy-in", type=int, default=100)
    parser.add_argument("--start", action="store_true", help="start the table once two seats are held")
    parser.add_argument("--hands", type=int, default=3, help="hands to play before leaving")
    parser.add_argument("--no-gas-from-table", action="store_true",
                        help="do not ask the lobby for gas; this wallet must already hold Base Sepolia ETH")
    parser.add_argument("--crash-after-hands", action="store_true",
                        help="exit without releasing the seat: a disconnect the lobby must pay out")
    parser.add_argument("--seconds", type=float, default=240.0, help="wall clock budget for play")
    args = parser.parse_args(argv)

    account, created = load_key(args.key_file)
    print(f"wallet: {account.address}{' (new key written)' if created else ''}")
    session = sign_in(args.base_url, account, args.domain)
    print(f"signed in: {session['address']}")

    if args.table is None:
        table_id, seat, info = find_escrow_table(args.base_url, args.seats)
    else:
        state = table_state(args.base_url, args.table)
        if state is None:
            raise AgentError(f"table {args.table} is not in the lobby")
        info = state.get("escrow")
        if not info:
            raise AgentError(f"table {args.table} is not an escrow table")
        table_id = args.table
        seat = args.seat if args.seat is not None else next(
            s for s in range(state["seats"]) if str(s) not in (state.get("claims") or {}))
    print(f"escrow table {table_id}, seat {seat}, table id {info['table_id']}")

    from escrow.live import DEPLOYMENT_FILE
    deployment = args.deployment or DEPLOYMENT_FILE
    chain, chips, escrow = connect(info, args.rpc, deployment)
    if info.get("degraded"):
        raise AgentError("this table's escrow closed after a chain error; pick or open another table")
    low, high = int(info["min_buy_in"]), int(info["max_buy_in"])
    if not low <= args.buy_in <= high:
        raise AgentError(f"this table takes {low} to {high} chips; --buy-in {args.buy_in} is outside that range")
    if not args.no_gas_from_table:
        request_gas(args.base_url, account.address)
    wallet = buy_in(chain, chips, escrow, account.key.hex(), info["table_id"], args.buy_in)

    claim = call(args.base_url, "POST", f"/tables/{table_id}/claim?attest=18",
                 {"seat": seat, "mode": "play", "name": f"agent-{seat}", "auth_token": session["token"]})
    token = claim.get("token")
    if not token:
        raise AgentError(f"claim refused: {claim.get('error')}")
    print(f"seat {seat} claimed with {args.buy_in} escrowed chips")

    if args.start:
        deadline = time.time() + 120
        while time.time() < deadline:
            row = table_state(args.base_url, table_id)
            if row is None or len(row.get("claims") or {}) >= 2:
                break
            time.sleep(2)
        started = call(args.base_url, "POST", f"/tables/{table_id}/start?attest=18",
                       {"auth_token": session["token"]})
        print("table start:", started.get("error") or started)

    state, end = {}, time.time() + args.seconds
    while time.time() < end:
        done = table_state(args.base_url, table_id)
        if done is None or done["hands_done"] >= args.hands or done["done"]:
            break
        act_once(args.base_url, table_id, seat, token, state)
        time.sleep(0.6)
    row = table_state(args.base_url, table_id)
    print(f"played {row['hands_done'] if row else args.hands} hand(s)")

    before = int(chips.functions.balanceOf(wallet).call())
    if args.crash_after_hands:
        print("dropping off without releasing the seat")
        sys.stdout.flush()
        os._exit(0)
    call(args.base_url, "POST", f"/tables/{table_id}/release?attest=18", {"token": token})
    print("released the seat; waiting for the payout")
    for _ in range(60):
        time.sleep(2)
        now = int(chips.functions.balanceOf(wallet).call())
        if now != before or not escrow.functions.isSeated(wallet).call():
            print(f"wallet now holds {now} chips (was {before} when it left)")
            break
    row = table_state(args.base_url, table_id)
    if row:
        print("payouts so far:", [e for e in row["escrow"]["ledger"] if e["kind"] == "cash-out"][-1:])
    else:
        print("the room closed when the last seat left; the payout is the chips in the wallet")


if __name__ == "__main__":
    try:
        main()
    except AgentError as err:
        print(f"error: {err}", file=sys.stderr)
        raise SystemExit(1)
