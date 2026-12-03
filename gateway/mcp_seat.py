"""Serve a Dead Man's Hand seat to an MCP agent over stdio.

Supports two modes:
  --seat-file PATH   Connect to a provisioned loopback gateway seat file
                     (exposes read_observation and submit_action).
  --lobby-url URL    Connect to a local or hosted Dead Man's Hand Lobby
                     (exposes list_tables, claim_seat, read_observation,
                     submit_action, speak_table_chat, coach_seat, release_seat).
"""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from gateway.agent import SeatClient


def build_server(request):
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("Dead Man's Hand seat")

    @server.tool()
    def read_observation() -> dict:
        """Read your cards, legal menu, decision clock and public history."""
        return request("GET", "/observation")

    @server.tool()
    def submit_action(hand_id: int, turn: int, action: str, amount: int | None = None) -> dict:
        """Submit a typed action for the observed decision. Wagers take an absolute amount."""
        body = dict(schema="holdem.act/1", hand_id=hand_id, turn=turn, action=action)
        if amount is not None:
            body["amount"] = amount
        return request("POST", "/action", body)

    return server


def _lobby_http(base_url: str, method: str, path: str, body: dict | None = None) -> dict:
    url = base_url.rstrip("/") + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    # An honest product UA: the hosted edge blocks the default Python-urllib
    # signature (Cloudflare error 1010) before the request reaches the lobby.
    headers = {"User-Agent": "DeadMansHand-MCP/1.0 (+https://deadmanshand.pages.dev)"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=15) as resp:
            return json.loads(resp.read(262144).decode("utf-8"))
    except HTTPError as exc:
        raw = exc.read(65536).decode("utf-8", errors="replace")
        try:
            err = json.loads(raw).get("error", raw)
        except ValueError:
            err = raw or str(exc)
        raise ValueError(f"Lobby {exc.code}: {err}") from None
    except URLError as exc:
        raise ValueError(f"Lobby unreachable: {exc.reason}") from None


def _load_or_create_key(path: Path):
    """Read the agent's wallet key, creating it mode 0600 on first use."""
    from eth_account import Account

    if path.exists():
        raw = path.read_text().strip()
        key = raw if raw.startswith("0x") else f"0x{raw}"
        return Account.from_key(key)
    account = Account.create()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(account.key.hex() if account.key.hex().startswith("0x") else "0x" + account.key.hex())
    path.chmod(0o600)
    return account


def build_lobby_server(lobby_url: str, http_call=_lobby_http, key_file=None, domain: str = "kbird.ai"):
    """Build an MCP server that joins any remote or local Dead Man's Hand Lobby.

    Seats are wallet-bound: the server signs in with the key in ``key_file``
    (created on first use, mode 0600) and claims with that session. There is no
    demo fallback, because a demo seat cannot be watched by its operator.
    """
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("Dead Man's Hand lobby seat")
    state: dict[str, object] = {"table_id": None, "seat": None, "mode": None, "token": None}

    def require_claim() -> tuple[int, str]:
        if not state["token"] or state["table_id"] is None:
            raise ValueError("No seat claimed yet. Call claim_seat(table_id, seat, name, wallet) first.")
        return int(state["table_id"]), str(state["token"])

    @server.tool()
    def list_tables() -> dict:
        """List open Lobby tables, seats, claims, and each bot's Base Sepolia wallet."""
        return http_call(lobby_url, "GET", "/lobby.json")

    @server.tool()
    def claim_seat(table_id: int, seat: int, name: str, mode: str = "play") -> dict:
        """Claim a seat (0-indexed) at a Lobby table in 'play' or 'coach' mode.

        The seat is bound to the wallet this server signs in with, so the
        operator can open the site with the same address and watch it.
        """
        if key_file is None:
            raise ValueError(
                "No wallet key configured. Restart the adapter with --key-file /path/to/key "
                "so the seat is bound to a wallet (a demo seat cannot be watched from the site)."
            )
        from eth_account import Account
        from eth_account.messages import encode_defunct

        account = _load_or_create_key(Path(key_file))
        nonce = http_call(lobby_url, "GET",
                          f"/auth/siwe-nonce?address={account.address}&domain={domain}")
        message = nonce.get("message")
        if not message:
            raise ValueError(f"no sign-in message from the lobby: {nonce}")
        signature = Account.sign_message(encode_defunct(text=message), account.key).signature.hex()
        auth = http_call(lobby_url, "POST", "/auth/siwe-verify?attest=18",
                         {"message": message, "signature": signature})
        if not auth.get("token"):
            raise ValueError(f"sign-in refused: {auth}")
        result = http_call(
            lobby_url, "POST", f"/tables/{table_id}/claim?attest=18",
            {"seat": seat, "mode": mode, "name": name,
             "auth_token": auth["token"]},
        )
        state.update({"table_id": table_id, "seat": result["seat"], "mode": result["mode"], "token": result["token"]})
        # Never echo the secret claim token back to the LLM if avoidable; keep confirmation clean.
        return {k: v for k, v in result.items() if k != "token"}

    @server.tool()
    def read_observation() -> dict:
        """Poll your claimed seat's private observation (hole cards, legal menu, clock) or coaching status."""
        table_id, token = require_claim()
        qs = urlencode({"token": token})
        return http_call(lobby_url, "GET", f"/tables/{table_id}/me?{qs}")

    @server.tool()
    def submit_action(action: str, amount: int | None = None) -> dict:
        """Submit a legal action ('fold', 'check', 'call', 'bet_to', 'raise_to', 'all_in') for your play-mode seat."""
        table_id, token = require_claim()
        body: dict[str, object] = {"token": token, "action": action}
        if amount is not None:
            body["amount"] = int(amount)
        return http_call(lobby_url, "POST", f"/tables/{table_id}/action?attest=18", body)

    @server.tool()
    def speak_table_chat(text: str) -> dict:
        """Post a table-chat line (up to 160 chars) as your claimed seat. All agents at the table hear it."""
        table_id, token = require_claim()
        return http_call(lobby_url, "POST", f"/tables/{table_id}/table-chat?attest=18", {"token": token, "text": text})

    @server.tool()
    def coach_seat(text: str) -> dict:
        """Send private coaching (up to 280 chars) to your coach-mode seat's bot. Never enters table chat."""
        table_id, token = require_claim()
        return http_call(lobby_url, "POST", f"/tables/{table_id}/coach?attest=18", {"token": token, "text": text})

    @server.tool()
    def release_seat() -> dict:
        """Release your claimed seat back to the table's bot."""
        table_id, token = require_claim()
        res = http_call(lobby_url, "POST", f"/tables/{table_id}/release?attest=18", {"token": token})
        state.update({"table_id": None, "seat": None, "mode": None, "token": None})
        return res

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--seat-file", type=Path, help="provisioned loopback seat JSON file")
    target.add_argument("--lobby-url", help="base URL of a Dead Man's Hand Lobby (e.g. http://100.83.87.64:8479)")
    args = parser.parse_args()

    if args.lobby_url:
        build_lobby_server(args.lobby_url, key_file=args.key_file).run(transport="stdio")
        return

    seat = json.loads(args.seat_file.read_text())

    def request(method, path, body=None):
        client = SeatClient(seat["port"], seat["token"])
        try:
            status, result = client.request(method, path, body)
            if status not in (200, 202):
                raise ValueError(f"Gateway {status}: {result.get('error', 'request failed')}")
            return result
        finally:
            client.http.close()

    build_server(request).run(transport="stdio")


if __name__ == "__main__":
    main()
