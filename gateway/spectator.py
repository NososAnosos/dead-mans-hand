"""Spectator feed and page server (read-only, one gated whisper route).

A separate HTTP listener that serves the committed React build under
spectator/app/ (sources in web/, built with Vite) and one server-sent
events stream, /feed. The stream carries the session's existing
public projection verbatim: the per-hand `history` list that Session builds
(deal, blinds, released actions, board cards) and the `settled` event built
from Hand.public_record(), so hole cards appear only as the showdown policy
tables them. Nothing here builds a second projection or filters events.

Why a standalone listener rather than a route on gateway.server: every route on
the gateway handler is seat-token authenticated and two of them are private
(the seat's own observation and action submission). A spectator listener built
from its own handler class has no code path to those routes or to seat tokens:
it answers a fixed whitelist of GET paths, plus one write route, POST
/whisper, that exists only when the operator launches a live local table
with --whisper (unranked exhibition; it injects a capped chat message and
can never submit an action). It reads the session only through
Session.public_hands() and the public `history` list under the table lock.
Live mode runs the unchanged gateway handler on a loopback-only port for
the agents and this listener on its own port, in one process.

Feed sources:
  ReplaySource  a committed transcript fixture (docs/fixtures/*.json), checked
                with gateway.transcript.check before any event is served.
  LiveSource    a running Session; streams the in-progress hand as actions are
                released, then each settlement.

Both sources pass through `guard`, which fails closed (ends the stream with an
error) if a pre-settlement event ever carries hole cards.
"""

import argparse
import itertools
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from gateway.transcript import check

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FIXTURE = ROOT / "docs" / "fixtures" / "phase-5-six-max-receipts.json"
DEFAULT_PORT = 8479

# Exact paths only. Nothing outside this table is ever read from disk.
# The page is the committed Vite build (web/ sources, built into
# spectator/app/); hashed bundle names under /assets/ are served from
# that directory only, with traversal rejected in the handler.
STATIC = {
    "/": ("spectator/app/index.html", "text/html; charset=utf-8"),
    "/index.html": ("spectator/app/index.html", "text/html; charset=utf-8"),
    "/ratings.json": ("spectator/ratings.json", "application/json"),
    "/live-stats.json": ("spectator/live-stats.json", "application/json"),
    "/docs/AGENT-GATEWAY.md": ("docs/AGENT-GATEWAY.md", "text/plain; charset=utf-8"),
    "/docs/SPECTATOR.md": ("docs/SPECTATOR.md", "text/plain; charset=utf-8"),
}
APP_DIR = "spectator/app/assets"
ASSET_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
# Files the built app references from its own root (hero art, soundtrack covers,
# player avatars, the agent guides). They sit in web/public and the Vite build
# copies them into spectator/app, so any host serves them without the site.
APP_ROOT = "spectator/app"
ROOT_FILES = {".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon",
              ".avif": "image/avif", ".txt": "text/plain; charset=utf-8",
              ".json": "application/json", ".opus": "audio/ogg", ".m4a": "audio/mp4",
              ".mp3": "audio/mpeg", ".woff2": "font/woff2"}

PAGE_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
               "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def guard(items):
    """Pass (hand_id, event) items through; None items are idle heartbeats.

    Raises RuntimeError if any event before its hand's settlement carries
    hole cards. This asserts the existing projection; it never edits events.
    """
    current, settled = None, False
    for item in items:
        if item is not None:
            hand_id, event = item
            if hand_id != current or event.get("type") == "deal":
                current, settled = hand_id, False
            if event.get("type") == "settled":
                settled = True
            elif "hole_cards" in event and not settled:
                raise RuntimeError(f"private cards leaked before settlement in hand {hand_id}")
        yield item


class ReplaySource:
    """Streams a committed transcript's or live-table evidence's public histories.

    Accepts a transcript fixture ({"hands": [...]}) or a dmh.live-table/1
    evidence file. For evidence files the on-chain settlement receipt is
    emitted as a `receipt` event right after its hand's `settled` event, so
    the page can match displayed pot movements to the escrow receipt.
    """

    mode = "replay"

    def __init__(self, transcript, interval=1.2, settle_pause=4.0, loop=False, label=None,
                 names=None):
        if isinstance(transcript, (str, Path)):
            path = Path(transcript)
            label = label or path.name
            transcript = json.loads(path.read_text())
        self.receipts = {}
        self.network = None
        if transcript.get("schema") == "dmh.live-table/1":
            receipt = transcript["receipt"]
            hands = [{"hand_id": 1, "history": transcript["hands"]}]
            self.receipts[1] = {
                "type": "receipt", "chain_id": receipt["chain_id"],
                "settle_tx": receipt["settle_tx"], "settle_url": receipt.get("settle_url"),
                "payouts": [s["payout"] for s in receipt["seats"]],
                "table_id": transcript.get("table_id"),
            }
            self.session = {"seats": len(receipt["seats"]),
                            "roles": [s["agent"] for s in transcript.get("seats", [])]}
            self.network = {"name": "base-sepolia", "explorer": transcript.get("explorer")}
        else:
            hands = transcript["hands"]
            self.session = transcript.get("session") or {}
        # The same evidence check the generator and tests use: no hole cards in
        # any event before that hand's settlement. No action-source requirement.
        check(hands, required_sources=())
        for record in hands:
            history = record["history"]
            if not history or history[0]["type"] != "deal" or history[-1]["type"] != "settled":
                raise RuntimeError(f"hand {record['hand_id']} is not a complete deal-to-settlement history")
        self.hands = hands
        self.interval = interval
        self.settle_pause = settle_pause
        self.loop = loop
        self.label = label or "transcript"
        self.names = list(names) if names else None

    def meta(self):
        seats = self.session.get("seats") or len(self.hands[0]["history"][0]["stacks"])
        return {"mode": self.mode, "source": self.label, "seats": seats,
                "names": self.names or self.session.get("roles"), "loop": self.loop,
                "network": self.network, "receipts": bool(self.receipts),
                "bots": bool(self.names)}

    def pause_after(self, event):
        return self.settle_pause if event["type"] == "settled" else self.interval

    def events(self, sleep=time.sleep):
        def items():
            for _ in itertools.count() if self.loop else range(1):
                for record in self.hands:
                    # Table chat rides with the action it was said on: the chat
                    # entries carry a turn, which counts this hand's actions.
                    chats = list(record.get("chat") or [])
                    ci, actions = 0, 0
                    for event in record["history"]:
                        yield record["hand_id"], event
                        if event["type"] == "action":
                            actions += 1
                            while ci < len(chats) and chats[ci].get("turn", 0) <= actions:
                                yield record["hand_id"], dict(chats[ci], type="chat")
                                ci += 1
                        elif event["type"] == "settled":
                            for msg in chats[ci:]:
                                yield record["hand_id"], dict(msg, type="chat")
                            ci = len(chats)
                    receipt = self.receipts.get(record["hand_id"])
                    if receipt is not None:
                        yield record["hand_id"], receipt
        return guard(items())


class LiveSource:
    """Streams a running Session's public history as actions are released.

    Observer extras (operator use only):
      names       seat labels shown on the page (who drives each seat).
      status_dir  directory of agent StatusWriter files (seat-N.status.json);
                  changes stream as `seat-status` events with whitelisted fields.
      omniscient  emit each live hand's hole cards as a `hole-cards` event.
                  This deliberately bypasses the public-feed guard and must
                  never be used for the public deployment.
    """

    mode = "live"

    STATUS_FIELDS = ("state", "street", "turn", "hand_id", "action", "outcome", "latency_ms", "model")
    OBSERVER_STATUS_FIELDS = ("role", "name", "prompt", "chat", "model_port")

    def __init__(self, session, poll=0.1, heartbeat=15.0, names=None, label="gateway session",
                 omniscient=False, status_dir=None, whisper=False):
        self.session = session
        self.poll = poll
        self.heartbeat = heartbeat
        self.names = list(names) if names else None
        self.label = label
        self.omniscient = omniscient
        self.status_dir = Path(status_dir) if status_dir else None
        # Whisper is a local exhibition channel only: it is enabled by the
        # operator at launch, never by the page, and never on a replay.
        self.whisper = bool(whisper)

    def meta(self):
        with self.session.lock:
            seats = getattr(self.session, "total_seats", len(self.session.hand.config.stacks))
            tournament = bool(getattr(self.session, "tournament", False))
        return {"mode": self.mode, "source": self.label, "seats": seats,
                "names": self.names, "loop": False, "omniscient": self.omniscient,
                "whisper": self.whisper, "tournament": tournament,
                "bots": bool(self.names)}

    def post_whisper(self, body):
        from gateway.session import Reject
        try:
            return 200, self.session.post_whisper(body)
        except Reject as error:
            return error.status, {"error": str(error)}

    def pause_after(self, event):
        return 0

    def events(self, sleep=time.sleep):
        items = self._poll(sleep)
        # The guard enforces the public showdown policy; the omniscient
        # observer view intentionally shows more and skips it.
        return items if self.omniscient else guard(items)

    def _status_updates(self, seen):
        allowed = self.STATUS_FIELDS + self.OBSERVER_STATUS_FIELDS if self.omniscient else self.STATUS_FIELDS
        updates = []
        for path in sorted(self.status_dir.glob("seat-*.status.json")):
            try:
                seat = int(path.name.split("-")[1].split(".")[0])
                data = json.loads(path.read_text())
            except (OSError, ValueError, IndexError):
                continue
            key = json.dumps(data, sort_keys=True)
            if seen.get(seat) == key or not isinstance(data, dict):
                continue
            seen[seat] = key
            updates.append((seat, {k: data[k] for k in allowed if k in data}))
        return updates

    def _poll(self, sleep):
        session = self.session
        next_hand, pos, idle = 1, 0, 0.0
        chat_pos = 0
        cards_sent = set()
        status_seen = {}
        while True:
            with session.lock:
                # public_hands() advances the release clock exactly as a
                # /history request would; history is the list every seat's
                # observation already carries.
                records = session.public_hands()
                current, history, done = session.hand_id, deepcopy(session.history), session.done
                new_chat = list(session.chat[chat_pos:]) if hasattr(session, "chat") else []
                chat_pos += len(new_chat)
                holes = None
                if self.omniscient and not session.hand.is_complete:
                    holes = {
                        session.table_seat(k) if hasattr(session, "table_seat") else k: list(cards)
                        for k, cards in enumerate(session.hand.hole_cards)
                    }
            fresh = []
            for record in records:
                if record["hand_id"] == next_hand:
                    fresh.extend((next_hand, event) for event in record["history"][pos:])
                    next_hand, pos = next_hand + 1, 0
            if current == next_hand:
                fresh.extend((current, event) for event in history[pos:])
                pos = len(history)
            extra = []
            if holes is not None and current not in cards_sent and current == next_hand and pos > 0:
                extra.append((current, {"type": "hole-cards", "cards": holes}))
                cards_sent.add(current)
            if self.status_dir is not None:
                extra.extend((current, dict(data, type="seat-status", seat=seat))
                             for seat, data in self._status_updates(status_seen))
            for msg in new_chat:
                extra.append((msg["hand_id"], dict(msg, type="chat")))
            yield from fresh
            yield from extra
            if done and current < next_hand and not extra:
                return
            if fresh or extra:
                idle = 0.0
                continue
            sleep(self.poll)
            idle += self.poll
            if self.heartbeat and idle >= self.heartbeat:
                idle = 0.0
                yield None


def spectator_handler(source, root=ROOT, sleep=time.sleep):
    """Handler class for the read-only listener. GET only, fixed paths."""

    class SpectatorHandler(BaseHTTPRequestHandler):
        server_version = "DeadMansHandSpectator/1"
        timeout = 30

        def log_message(self, format, *args):
            pass

        def headers_common(self, content_type, length=None):
            self.send_header("Content-Type", content_type)
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")

        def reply(self, status, data):
            raw = json.dumps(data, allow_nan=False).encode()
            self.send_response(status)
            self.headers_common("application/json", len(raw))
            if status == 405:
                self.send_header("Allow", "GET")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/feed":
                return self.gated_stream()
            if path == "/healthz":
                return self.reply(200, {"ok": True, "mode": source.mode})
            if path.startswith("/assets/"):
                name = path[len("/assets/"):]
                suffix = Path(name).suffix
                if (not name or "/" in name or "\\" in name or ".." in name
                        or suffix not in ASSET_TYPES):
                    return self.reply(404, {"error": "unknown route"})
                try:
                    raw = (root / APP_DIR / name).read_bytes()
                except OSError:
                    return self.reply(404, {"error": "asset missing"})
                self.send_response(200)
                self.headers_common(ASSET_TYPES[suffix], len(raw))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path not in STATIC and "/" not in path.strip("/"):
                # Root-level asset the built page asks for by its own origin.
                suffix = Path(path).suffix.lower()
                if suffix in ROOT_FILES:
                    name = Path(path).name
                    if ".." in name or "\\" in name:
                        return self.reply(404, {"error": "unknown route"})
                    try:
                        raw = (root / APP_ROOT / name).read_bytes()
                    except OSError:
                        return self.reply(404, {"error": "asset missing"})
                    self.send_response(200)
                    self.headers_common(ROOT_FILES[suffix], len(raw))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
            if path not in STATIC:
                return self.reply(404, {"error": "unknown route"})
            name, content_type = STATIC[path]
            try:
                raw = (root / name).read_bytes()
            except OSError:
                return self.reply(404, {"error": "asset missing"})
            self.send_response(200)
            self.headers_common(content_type, len(raw))
            if content_type.startswith("text/html"):
                self.send_header("Content-Security-Policy", PAGE_POLICY)
            self.end_headers()
            self.wfile.write(raw)

        def gate_error(self):
            """18+ attestation required, Washington refused. The edge header
            (Cloudflare) wins over the visitor's own declaration."""
            query = parse_qs(urlsplit(self.path).query)
            region = (self.headers.get("CF-Region") or self.headers.get("CF-IPRegion")
                      or query.get("region", [""])[0]).strip().upper()
            if region in ("WA", "WASHINGTON"):
                return 451, {"error": "not available in Washington state"}
            if query.get("attest", [""])[0] != "18":
                return 403, {"error": "age attestation required"}
            return None

        def gated_stream(self):
            error = self.gate_error()
            if error is not None:
                return self.reply(*error)
            return self.stream()

        def do_POST(self):
            # The single write route: a crowd whisper, and only when the
            # operator launched a live table with --whisper. Every other
            # POST (and every write on a replay) stays 405 read-only.
            if urlsplit(self.path).path != "/whisper" or not getattr(source, "whisper", False):
                return self.refuse()
            error = self.gate_error()
            if error is not None:
                return self.reply(*error)
            size = self.headers.get("Content-Length", "")
            if not (size.isascii() and size.isdigit() and len(size) <= 5 and int(size) <= 65536):
                return self.reply(400, {"error": "invalid whisper body"})
            try:
                body = json.loads(self.rfile.read(int(size)) or b"null")
            except (ValueError, UnicodeDecodeError):
                return self.reply(400, {"error": "invalid whisper body"})
            status, data = source.post_whisper(body)
            return self.reply(status, data)

        def refuse(self):
            # Read-only: there is no write route on this listener. A small body
            # is drained (never parsed) so the 405 is not lost to a TCP reset.
            size = self.headers.get("Content-Length", "")
            if size.isascii() and size.isdigit() and len(size) <= 5 and int(size) <= 65536:
                self.rfile.read(int(size))
            self.close_connection = True
            self.reply(405, {"error": "read-only spectator feed"})

        do_PUT = do_PATCH = do_DELETE = refuse

        def send_event(self, name, data, event_id=None):
            chunk = "" if event_id is None else f"id: {event_id}\n"
            chunk += f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
            self.wfile.write(chunk.encode())
            self.wfile.flush()

        def stream(self):
            last = self.headers.get("Last-Event-ID", "")
            resume = int(last) if last.isascii() and last.isdigit() and len(last) < 10 else 0
            self.close_connection = True
            self.send_response(200)
            self.headers_common("text/event-stream; charset=utf-8")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            try:
                self.wfile.write(b"retry: 3000\n\n")
                self.send_event("meta", source.meta())
                seq = 0
                for item in source.events(sleep):
                    if item is None:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    hand_id, event = item
                    seq += 1
                    if seq <= resume:
                        continue
                    self.send_event("hand-event", {"seq": seq, "hand_id": hand_id, "event": event}, seq)
                    pause = source.pause_after(event)
                    if pause:
                        sleep(pause)
                self.send_event("end", {"events": seq})
            except (BrokenPipeError, ConnectionResetError):
                pass
            except RuntimeError as error:
                # Fail closed: the stream stops at the first policy violation.
                try:
                    self.send_event("feed-error", {"error": str(error)})
                except OSError:
                    pass

    return SpectatorHandler


def _serve_spectator(source, host, port):
    server = ThreadingHTTPServer((host, port), spectator_handler(source))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                     daemon=True).start()
    return server


def _save_run_record(record_path, session, seat_dir, names, started_at):
    with session.lock:
        records = deepcopy(session.records)
        chats = deepcopy(session.chat)
        elims = list(getattr(session, "eliminations", []))
        final_stacks = list(getattr(session, "table_stacks", session.hand.stacks))
        champion = getattr(session, "champion", None)
        done = session.done
        tournament = getattr(session, "tournament", False)
        total_seats = getattr(session, "total_seats", len(final_stacks))
    seat_meta = []
    for i in range(total_seats):
        entry = {"seat": i, "name": names[i] if names and i < len(names) else f"Seat {i + 1}"}
        sp = seat_dir / f"seat-{i}.status.json"
        if sp.exists():
            try:
                st = json.loads(sp.read_text())
                for k in ("model", "role", "name", "prompt", "chat", "model_port"):
                    if k in st:
                        entry[k] = st[k]
            except (OSError, ValueError):
                pass
        seat_meta.append(entry)
    chat_by_hand = {}
    for m in chats:
        chat_by_hand.setdefault(m["hand_id"], []).append(m)
    hands = [dict(r, chat=chat_by_hand.get(r["hand_id"], [])) for r in records]
    payload = {
        "schema": "dmh.tournament-run/1",
        "started_at": started_at,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "done": done,
        "tournament": tournament,
        "seats": seat_meta,
        "eliminations": elims,
        "final_stacks": final_stacks,
        "champion": champion,
        "hands": hands,
    }
    record_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = record_path.with_name(record_path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2))
    os.replace(tmp, record_path)


def _run_live(args):
    from gateway.server import handler_for
    from gateway.session import Session

    session = Session(args.seats, args.hands, args.seconds, fast=args.fast,
                      wait_for_seats=True, tournament=args.tournament,
                      blind_interval=args.blind_interval)
    tokens = [secrets.token_urlsafe(32) for _ in range(args.seats)]
    roles = [role for _, role in zip(tokens, itertools.cycle(args.agents))] if args.agents else None
    names = args.names or roles
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    last_saved = [-1, False]

    class TableServer(ThreadingHTTPServer):
        def service_actions(self):
            session.tick()
            if args.record:
                with session.lock:
                    count, is_done = len(session.records), session.done
                if count != last_saved[0] or (is_done and not last_saved[1]):
                    _save_run_record(args.record, session, args.live, names, started_at)
                    last_saved[0], last_saved[1] = count, is_done

    agents = []
    # Seat tokens exist only on the loopback table listener and in the 0600
    # seat files; the spectator listener never sees them.
    with TableServer(("127.0.0.1", 0), handler_for(session, tokens)) as table:
        args.live.mkdir(mode=0o700)
        paths = []
        for i, token in enumerate(tokens):
            path = args.live / f"seat-{i}.json"
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                json.dump({"port": table.server_port, "token": token}, f)
            paths.append(path)
        source = LiveSource(session, names=names, omniscient=args.omniscient,
                            status_dir=args.live, whisper=args.whisper)
        spectator = _serve_spectator(source, args.host, args.port)
        print(f"Table seats on 127.0.0.1:{table.server_port} (seat files in {args.live})", flush=True)
        print(f"Spectator on http://{args.host}:{spectator.server_port}/ (live"
              f"{', OBSERVER VIEW: all hole cards visible' if args.omniscient else ''}"
              f"{', WHISPER OPEN: crowd whispers reach chat-enabled seats, unranked exhibition' if args.whisper else ''})", flush=True)
        try:
            for i, (path, role) in enumerate(zip(paths, roles or ())):
                command = [sys.executable, "-m", "gateway.agent", "--seat-file", str(path),
                           "--role", role,
                           "--status-file", str(args.live / f"seat-{i}.status.json")]
                # Reference seats always listen to table chat (bot-to-bot
                # talk and greetings). The crowd whisper channel itself is
                # only opened by --whisper, never by default.
                command += ["--chat", "--name", (names[i] if names else role)]
                agents.append(subprocess.Popen(command, cwd=ROOT, stdout=subprocess.DEVNULL))
            table.serve_forever(poll_interval=0.05)
        except KeyboardInterrupt:
            pass
        finally:
            if args.record:
                _save_run_record(args.record, session, args.live, names, started_at)
            for proc in agents:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
            spectator.shutdown()
            spectator.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default="127.0.0.1", help="spectator bind address")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="spectator port (0 picks one)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", type=Path, help="transcript fixture to replay (default: house+guest)")
    mode.add_argument("--live", type=Path, metavar="SEAT_DIR",
                      help="host a live table; write private seat files to this new directory")
    parser.add_argument("--interval", type=float, default=1.2, help="replay seconds between events")
    parser.add_argument("--settle-pause", type=float, default=4.0, help="replay seconds after a settlement")
    parser.add_argument("--loop", action="store_true", help="replay forever")
    parser.add_argument("--seats", type=int, default=2, help="live: 2 to 6 seats")
    parser.add_argument("--hands", type=int, default=3, help="live: hands to deal")
    parser.add_argument("--seconds", type=float, default=2.0, help="live: decision clock")
    parser.add_argument("--agents", nargs="+", choices=["house", "guest", "chaos"],
                        help="live: launch reference agent processes with these roles (cycled)")
    parser.add_argument("--names", nargs="+",
                        help="seat labels for the page (who drives each seat); replay too")
    parser.add_argument("--omniscient", action="store_true",
                        help="live: observer view; stream every seat's hole cards (never for public use)")
    parser.add_argument("--whisper", action="store_true",
                        help="live: open the crowd whisper channel (unranked exhibition, never for public or funded play)")
    parser.add_argument("--fast", action="store_true",
                        help="live: unranked immediate release on action submit")
    parser.add_argument("--tournament", action="store_true",
                        help="live: winner-takes-all elimination mode with escalating blinds")
    parser.add_argument("--blind-interval", type=int, default=6,
                        help="live tournament: hands per blind level")
    parser.add_argument("--record", type=Path,
                        help="live: save incremental hand/chat/elimination JSON here")
    args = parser.parse_args()

    if args.omniscient and not args.live:
        parser.error("--omniscient requires --live")
    if args.whisper and not args.live:
        parser.error("--whisper requires --live")
    if args.fast and not args.live:
        parser.error("--fast requires --live")
    if args.tournament and not args.live:
        parser.error("--tournament requires --live")
    if args.record and not args.live:
        parser.error("--record requires --live")

    if args.live:
        return _run_live(args)
    source = ReplaySource(args.replay or DEFAULT_FIXTURE, args.interval, args.settle_pause,
                          args.loop, names=args.names)
    server = ThreadingHTTPServer((args.host, args.port), spectator_handler(source))
    print(f"Spectator on http://{args.host}:{server.server_port}/ (replay: {source.label})", flush=True)
    try:
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
