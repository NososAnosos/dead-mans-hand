"""Bearer-authenticated local HTTP server for a single practice table."""

import argparse
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from gateway.session import Reject, Session


def handler_for(session, tokens):
    seats = {token: seat for seat, token in enumerate(tokens)}
    return authenticated_handler(session, seats.get)


def authenticated_handler(session, seat_for_token):

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 15

        def log_message(self, format, *args):
            pass

        def reply(self, status, data):
            raw = json.dumps(data, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self):
            if self.headers.get("Transfer-Encoding") is not None:
                raise Reject(400, "fixed length required")
            size = self.headers.get("Content-Length", "")
            if not size.isascii() or not size.isdigit() or len(size) > 4 or int(size) > 4096:
                raise Reject(400, "expected JSON body up to 4096 bytes")
            try:
                return json.loads(self.rfile.read(int(size)))
            except (ValueError, RecursionError):
                raise Reject(400, "malformed JSON") from None

        def route(self):
            try:
                auth = self.headers.get("Authorization", "")
                seat = seat_for_token(auth[7:]) if auth.startswith("Bearer ") else None
                if seat is None:
                    raise Reject(401, "seat token required")
                parsed = urlsplit(self.path)
                path = parsed.path
                if self.command == "GET" and path == "/observation":
                    obs = session.observe(seat)
                    return self.reply(202 if "waiting_for_seats" in obs else 200, obs)
                if self.command == "GET" and path == "/history":
                    return self.reply(200, {"hands": session.public_hands()})
                if self.command == "GET" and path == "/chat":
                    name = parse_qs(parsed.query).get("name", [None])[0]
                    return self.reply(200, session.recent_chat(seat=seat, name=name))
                if self.command == "GET" and path == "/coaching":
                    return self.reply(200, session.recent_coaching(seat))
                if self.command == "POST" and path == "/action":
                    return self.reply(200, session.submit(seat, self._read_json_body()))
                if self.command == "POST" and path == "/chat":
                    return self.reply(200, session.post_chat(seat, self._read_json_body()))
                raise Reject(404, "unknown route")
            except Reject as error:
                # A rejected POST can leave unread bytes on this connection.
                if error.status in (400, 401, 404):
                    self.close_connection = True
                self.reply(error.status, {"error": str(error)})

        do_GET = route
        do_POST = route

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seat_directory", type=Path, help="new directory for private seat files")
    parser.add_argument("--seats", type=int, default=6)
    parser.add_argument("--hands", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--fast", action="store_true", help="unranked immediate release")
    args = parser.parse_args()
    session = Session(args.seats, args.hands, args.seconds, args.fast, wait_for_seats=True)
    tokens = [secrets.token_urlsafe(32) for _ in range(args.seats)]

    class TableServer(ThreadingHTTPServer):
        def service_actions(self):
            session.tick()

    with TableServer(("127.0.0.1", 0), handler_for(session, tokens)) as server:
        args.seat_directory.mkdir(mode=0o700)
        for i, token in enumerate(tokens):
            path = args.seat_directory / f"seat-{i}.json"
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                json.dump({"port": server.server_port, "token": token}, f)
        print(f"Local table ready on port {server.server_port}", flush=True)
        server.serve_forever(poll_interval=0.05)


if __name__ == "__main__":
    main()
