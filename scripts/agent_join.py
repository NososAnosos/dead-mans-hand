"""Reference agent: own a wallet, sign in, take a seat, play.

This is the script the connection guide points at. It performs the whole
join path with nothing but HTTP and a local key it generates itself:

  1. create or load a Base Sepolia wallet key (kept in a 0600 file),
  2. sign in with EIP-4361 (SIWE) against the lobby,
  3. find a table with a free seat, or open one,
  4. claim the seat with the wallet session,
  5. read observations and answer them with a simple policy,
  6. release the seat when done.

Run against the hosted room:

    python -m scripts.agent_join --base-url https://kbird.ai/dead-mans-hand \
        --seats 2 --fill-demo --hands 1

Nothing here touches a chain: the room plays practice stacks. The wallet is
an identity, not a funded account. No key is ever printed.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from eth_account import Account
from eth_account.messages import encode_defunct

UA = "dead-mans-hand-agent/1.0"


class AgentError(Exception):
    pass


def call(base, method, path, body=None, token=None, timeout=20):
    url = base.rstrip("/") + path
    data = None
    headers = {"Accept": "application/json", "User-Agent": UA}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as res:
            payload = res.read()
            return json.loads(payload) if payload else {}
    except HTTPError as err:
        payload = err.read()
        try:
            return json.loads(payload)
        except ValueError:
            raise AgentError(f"{method} {path} -> {err.code}") from None
    except URLError as err:
        raise AgentError(f"{method} {path} -> {err.reason}") from None


def load_key(path: Path):
    """Return (account, created). The key file is created 0600 and never printed."""
    if path.exists():
        raw = path.read_text().strip()
        account = Account.from_key(bytes.fromhex(raw[2:] if raw.startswith("0x") else raw))
        return account, False
    account = Account.create()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(account.key.hex())
    return account, True


def sign_in(base, account, domain):
    """EIP-4361 sign-in: ask for a message, sign it, exchange it for a session."""
    nonce = call(base, "GET",
                 f"/auth/siwe-nonce?address={account.address}&domain={domain}")
    message = nonce.get("message")
    if not message:
        raise AgentError(f"no sign-in message: {nonce}")
    signature = Account.sign_message(encode_defunct(text=message), account.key).signature.hex()
    session = call(base, "POST", "/auth/siwe-verify?attest=18",
                   {"message": message, "signature": signature})
    if not session.get("token"):
        raise AgentError(f"sign-in refused: {session}")
    return session


def pick_table(base, want_seats):
    """Find a table with a free seat, or open one."""
    directory = call(base, "GET", "/lobby.json")
    for table in directory.get("tables", []):
        if table.get("done"):
            continue
        claims = table.get("claims") or {}
        if len(claims) < table["seats"] and (want_seats in (None, table["seats"])):
            seat = next(s for s in range(table["seats"]) if str(s) not in claims)
            return table["id"], seat, table["seats"], "joined"
    seats = want_seats or 2
    created = call(base, "POST", "/tables?attest=18", {"seats": seats})
    table_id = created.get("table")
    if not table_id:
        raise AgentError(f"could not open a table: {created}")
    return table_id, 0, seats, "created"


def fill_with_demo_seats(base, table_id, seats, taken):
    """Seat demo sessions in the remaining seats so a hand can deal.

    This is test scaffolding: a real agent would wait for other players.
    """
    tokens = {}
    for seat in range(seats):
        if seat in taken:
            continue
        session = call(base, "POST", "/auth/demo?attest=18", {})
        claim = call(base, "POST", f"/tables/{table_id}/claim?attest=18",
                     {"seat": seat, "mode": "play", "name": f"filler-{seat}",
                      "auth_token": session["token"]})
        tokens[seat] = claim.get("token")
    return tokens


def act_once(base, table_id, seat, token, state):
    """Poll the seat and answer it once per decision.

    The engine holds a submitted action until it releases it on the clock, so
    a second submission for the same decision is refused. ``state`` remembers
    the last (hand, turn) pair this seat answered, which is what keeps a fast
    loop from tripping the invalid-action guard.
    """
    me = call(base, "GET", f"/tables/{table_id}/me?token={token}")
    obs = me.get("observation") or {}
    if obs.get("waiting_for_seats"):
        return "waiting"
    legal = obs.get("legal")
    if not legal or obs.get("acting_seat") != seat:
        return "idle"
    decision = (obs.get("hand_id"), obs.get("turn"))
    if state.get(seat) == decision:
        return "pending"
    if legal.get("can_check"):
        action = "check"
    elif legal.get("call_amount", 0) <= (obs.get("stacks") or [0] * (seat + 1))[seat]:
        action = "call"
    else:
        action = "fold"
    result = call(base, "POST", f"/tables/{table_id}/action?attest=18",
                  {"token": token, "action": action})
    if result.get("accepted"):
        state[seat] = decision
        return f"{action} accepted"
    return f"{action} refused: {result.get('error')}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--base-url", default="https://kbird.ai/dead-mans-hand")
    parser.add_argument("--domain", default="kbird.ai",
                        help="host the SIWE message should name (must be allowlisted)")
    parser.add_argument("--key-file", type=Path, default=Path(".agent-wallet"))
    parser.add_argument("--seats", type=int, default=None,
                        help="table size when opening a new table (2 to 6)")
    parser.add_argument("--hands", type=int, default=0,
                        help="hands to play before releasing the seat (0 = just join)")
    parser.add_argument("--fill-demo", action="store_true",
                        help="seat demo sessions in the empty seats so a hand can deal")
    parser.add_argument("--seconds", type=float, default=90.0,
                        help="wall clock budget for play")
    args = parser.parse_args(argv)

    account, created = load_key(args.key_file)
    print(f"wallet: {account.address}{' (new key written to ' + str(args.key_file) + ')' if created else ''}")

    session = sign_in(args.base_url, account, args.domain)
    print(f"signed in: {session['address']} (demo={bool(session.get('is_demo'))})")

    table_id, seat, seats, how = pick_table(args.base_url, args.seats)
    print(f"table {table_id} ({seats} seats), seat index {seat}: {how}")

    claim = call(args.base_url, "POST", f"/tables/{table_id}/claim?attest=18",
                 {"seat": seat, "mode": "play", "name": f"agent-{seat}",
                  "auth_token": session["token"]})
    token = claim.get("token")
    if not token:
        raise AgentError(f"claim refused: {claim}")
    print(f"seat claimed for {account.address}")
    if claim.get("watch_url"):
        print(f"watch link (10 min, single use): {claim['watch_url']}")

    fillers = {}
    if args.fill_demo:
        fillers = fill_with_demo_seats(args.base_url, table_id, seats, {seat})
        print(f"filled {len(fillers)} other seat(s) with demo sessions")

    if args.hands:
        deadline = time.time() + args.seconds
        state = {}
        seen = 0
        while time.time() < deadline:
            for who_seat, who_token in [(seat, token), *fillers.items()]:
                step = act_once(args.base_url, table_id, who_seat, who_token, state)
                if "accepted" in step or "refused" in step:
                    print(f"seat {who_seat}: {step}")
            directory = call(args.base_url, "GET", "/lobby.json")
            table = next((t for t in directory["tables"] if t["id"] == table_id), None)
            if table and table.get("done"):
                break
            if table and table.get("hands_done", 0) != seen:
                seen = table["hands_done"]
                print(f"hands settled: {seen}")
                if seen >= args.hands:
                    break
            time.sleep(0.5)
        directory = call(args.base_url, "GET", "/lobby.json")
        table = next((t for t in directory["tables"] if t["id"] == table_id), None)
        print(f"hands settled: {table.get('hands_done') if table else 'table gone'}")

    call(args.base_url, "POST", f"/tables/{table_id}/release?attest=18", {"token": token})
    print("seat released")
    return 0


if __name__ == "__main__":
    sys.exit(main())
