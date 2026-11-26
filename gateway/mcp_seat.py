"""Serve one provisioned HTTP seat to an MCP agent over stdio."""

import argparse
import json
from pathlib import Path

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seat-file", type=Path, required=True)
    args = parser.parse_args()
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
