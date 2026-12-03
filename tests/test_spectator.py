"""Slim spectator: the read-only SSE feed (live and replay) and the static page."""

import http.client
import itertools
import json
import random
import re
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from gateway import spectator
from gateway.session import Session
from gateway.transcript import _EvidenceSession, check

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "docs" / "fixtures"
GUEST_FIXTURE = FIXTURES / "phase-3-hu-guest-transcript.json"
CHAOS_FIXTURE = FIXTURES / "phase-3-hu-transcript.json"
PAGE = ROOT / "spectator"
CARD = re.compile(r'"([2-9TJQKA][cdhs])"')


def regroup(items):
    """(hand_id, event) stream -> transcript-style records, in stream order."""
    records = []
    for hand_id, event in items:
        if not records or records[-1]["hand_id"] != hand_id:
            records.append({"hand_id": hand_id, "history": []})
        records[-1]["history"].append(event)
    return records


def assert_cards_follow_showdown_policy(records, hands):
    """Every card string in a hand's public events is on the board or in a tabled hand."""
    assert len(records) == len(hands)
    for record, hand in zip(records, hands):
        visible = set(hand.board)
        for seat in hand.showdown_reveals:
            visible.update(hand.hole_cards[seat])
        settled = False
        for event in record["history"]:
            settled = settled or event["type"] == "settled"
            cards = set(CARD.findall(json.dumps(event)))
            if not settled:
                assert cards <= set(hand.board), event
            assert cards <= visible, event


class RecordingSession(_EvidenceSession):
    """The evidence session plus a handle on each finished engine Hand."""

    def __init__(self, *args, **kwargs):
        self.finished = []
        super().__init__(*args, **kwargs)

    def _finish(self):
        super()._finish()
        self.finished.append(self.hand)


# ---- (a) live feed: only the public projection, no hole cards before settlement ----

@pytest.mark.parametrize("seats", [2, 3, 6])
def test_live_feed_streams_the_public_projection_verbatim(seats):
    now = [0.0]
    room = RecordingSession(seats, hands=3, seconds=1, clock=lambda: now[0])
    rng = random.Random(seats)
    steps = itertools.count()

    def step(_seconds):
        # The feed is idle: play one random legal decision, then pass its deadline.
        if next(steps) > 5000:
            raise AssertionError("session never finished")
        hand = room.hand
        if not hand.is_complete:
            actor = hand.actor
            legal = room.observe(actor)["legal"]
            choices = [{"action": "check" if legal["can_check"] else "call"}, {"action": "fold"}]
            if legal["can_all_in"]:
                choices.append({"action": "all_in"})
            if legal["raise_to_range"]:
                choices.append({"action": legal["wager_type"], "amount": legal["raise_to_range"][0]})
            room.submit(actor, dict(schema="holdem.act/1", hand_id=room.hand_id, turn=room.turn,
                                    **rng.choice(choices)))
        now[0] += 1

    streamed, live_before_settlement = [], 0
    for item in spectator.LiveSource(room, poll=0).events(sleep=step):
        assert item is not None
        hand_id, event = item
        if hand_id == room.hand_id and not room.hand.is_complete:
            # Streamed while the hand was still being played.
            live_before_settlement += 1
            assert "hole_cards" not in event
        streamed.append(item)

    assert room.done
    assert live_before_settlement > 0
    records = regroup(streamed)
    # The feed is the existing projection, event for event: no second filter.
    assert records == [{"hand_id": r["hand_id"], "history": r["history"]} for r in room.records]
    assert [r["hand_id"] for r in records] == list(range(1, len(room.records) + 1))
    # The existing evidence check: no hole cards, seed or salt before settlement.
    check(records, required_sources={"agent"}, reveals=room.reveals, observations=room.observed)
    assert_cards_follow_showdown_policy(records, room.finished)


def test_live_feed_fails_closed_on_a_pre_settlement_card_leak():
    room = Session(2, hands=1, fast=True)
    room.history.append({"type": "action", "seat": 0, "street": "preflop", "action": "call",
                         "source": "agent", "hole_cards": ["As", "Ah"]})
    events = spectator.LiveSource(room, poll=0).events(sleep=lambda _: None)
    with pytest.raises(RuntimeError, match="leaked before settlement"):
        list(itertools.islice(events, 10))


def test_replay_rejects_a_fixture_that_leaks_cards(tmp_path):
    transcript = json.loads(GUEST_FIXTURE.read_text())
    transcript["hands"][1]["history"][3]["hole_cards"] = {"0": ["As", "Ah"]}
    path = tmp_path / "leaky.json"
    path.write_text(json.dumps(transcript))
    with pytest.raises(RuntimeError, match="leaked"):
        spectator.ReplaySource(path)


# ---- (c) replay: complete 3-hand sequence ending in settlement ----

@pytest.mark.parametrize("fixture", [GUEST_FIXTURE, CHAOS_FIXTURE], ids=["guest", "chaos"])
def test_replay_yields_three_complete_hands_ending_in_settlement(fixture):
    transcript = json.loads(fixture.read_text())
    items = list(spectator.ReplaySource(fixture).events())
    records = regroup(items)
    assert [r["hand_id"] for r in records] == [1, 2, 3]
    assert records == [{"hand_id": r["hand_id"], "history": r["history"]} for r in transcript["hands"]]
    for record in records:
        types = [event["type"] for event in record["history"]]
        assert types[0] == "deal" and types[-1] == "settled"
        assert types.count("settled") == 1
    assert items[-1][1]["type"] == "settled"
    check(records, required_sources={"agent"})


# ---- HTTP: the listener, the SSE wire format and the page ----

@contextmanager
def serving(source):
    server = ThreadingHTTPServer(("127.0.0.1", 0), spectator.spectator_handler(source))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()


def fetch(port, path, method="GET", headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        reply = conn.getresponse()
        return reply.status, {k.lower(): v for k, v in reply.getheaders()}, reply.read()
    finally:
        conn.close()


def parse_sse(raw):
    messages = []
    for block in raw.decode().split("\n\n"):
        message = {}
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            field, _, value = line.partition(": ")
            message[field] = value
        if "event" in message:
            message["data"] = json.loads(message["data"])
            messages.append(message)
    return messages


@pytest.mark.parametrize("fixture", [GUEST_FIXTURE, CHAOS_FIXTURE], ids=["guest", "chaos"])
def test_sse_replay_over_http_is_the_fixture_then_end(fixture):
    transcript = json.loads(fixture.read_text())
    source = spectator.ReplaySource(fixture, interval=0, settle_pause=0)
    with serving(source) as port:
        status, headers, raw = fetch(port, "/feed?attest=18")
    assert status == 200
    assert headers["content-type"].startswith("text/event-stream")
    messages = parse_sse(raw)
    assert messages[0]["event"] == "meta"
    assert messages[0]["data"]["mode"] == "replay"
    assert messages[0]["data"]["seats"] == 2
    assert messages[0]["data"]["names"] == transcript["session"]["roles"]
    assert messages[-1]["event"] == "end"
    events = [m for m in messages if m["event"] == "hand-event"]
    assert len(messages) == len(events) + 2
    assert [int(m["id"]) for m in events] == list(range(1, len(events) + 1))
    assert [m["data"]["seq"] for m in events] == list(range(1, len(events) + 1))
    records = regroup((m["data"]["hand_id"], m["data"]["event"]) for m in events)
    assert records == [{"hand_id": r["hand_id"], "history": r["history"]} for r in transcript["hands"]]
    assert events[-1]["data"]["event"]["type"] == "settled"
    assert messages[-1]["data"] == {"events": len(events)}
    check(records, required_sources=())


def test_sse_resumes_after_last_event_id():
    source = spectator.ReplaySource(GUEST_FIXTURE, interval=0, settle_pause=0)
    with serving(source) as port:
        _, _, full = fetch(port, "/feed?attest=18")
        _, _, resumed = fetch(port, "/feed?attest=18", headers={"Last-Event-ID": "10"})
    full_events = [m for m in parse_sse(full) if m["event"] == "hand-event"]
    resumed_events = [m for m in parse_sse(resumed) if m["event"] == "hand-event"]
    assert resumed_events == full_events[10:]


def test_sse_live_session_over_http_streams_backlog_then_end():
    room = Session(2, hands=1, fast=True)
    room.submit(0, dict(schema="holdem.act/1", hand_id=1, turn=0, action="fold"))
    assert room.done
    with serving(spectator.LiveSource(room, poll=0.01)) as port:
        status, _, raw = fetch(port, "/feed?attest=18")
    assert status == 200
    messages = parse_sse(raw)
    assert messages[0]["event"] == "meta" and messages[0]["data"]["mode"] == "live"
    assert messages[-1]["event"] == "end"
    events = [m["data"]["event"] for m in messages if m["event"] == "hand-event"]
    # Over JSON the engine's int seat keys (awards, hole_cards) become strings.
    assert events == json.loads(json.dumps(room.records[0]["history"]))
    assert [e["type"] for e in events] == ["deal", "blind", "blind", "action", "settled"]
    # A fold-out tables nothing.
    assert events[-1]["hole_cards"] == {}


def test_listener_is_read_only_and_serves_a_fixed_whitelist():
    source = spectator.ReplaySource(GUEST_FIXTURE, interval=0, settle_pause=0)
    action = json.dumps({"schema": "holdem.act/1", "hand_id": 1, "turn": 0, "action": "fold"})
    with serving(source) as port:
        for path in ("/action", "/feed", "/observation", "/"):
            for method in ("POST", "PUT", "DELETE", "PATCH"):
                status, headers, _ = fetch(port, path, method, body=action,
                                           headers={"Content-Type": "application/json",
                                                    "Authorization": "Bearer a"})
                assert status == 405, (method, path)
                assert headers["allow"] == "GET"
        for path in ("/observation", "/history", "/action", "/../gateway/server.py",
                     "/spectator/index.html", "/docs/../.env", "/deployments/base-sepolia.json",
                     "/%2e%2e/README.md", "/table.js/../../pyproject.toml"):
            status, _, _ = fetch(port, path, headers={"Authorization": "Bearer a"})
            assert status == 404, path
        assert fetch(port, "/healthz")[2] == b'{"ok": true, "mode": "replay"}'


# ---- (b) page assets served; 18+ gate and the three disclosures ----

APP_JSX = (ROOT / "web" / "src" / "App.jsx").read_text(encoding="utf-8")


def test_page_assets_are_served_with_gate_and_disclosures():
    source = spectator.ReplaySource(GUEST_FIXTURE, interval=0, settle_pause=0)
    with serving(source) as port:
        status, headers, raw = fetch(port, "/")
        assert status == 200
        assert headers["content-type"] == "text/html; charset=utf-8"
        assert "script-src 'self'" in headers["content-security-policy"]
        assert fetch(port, "/index.html")[2] == raw
        html = raw.decode()
        # The served page is the committed Vite build of web/.
        assert html == (PAGE / "app" / "index.html").read_text(encoding="utf-8")
        asset_paths = re.findall(r'(?:src|href)="(?:\./|/)(assets/[^"]+)"', html)
        assert len(asset_paths) == 2  # one JS bundle, one CSS bundle
        assets = {}
        for path in asset_paths:
            status, headers, body = fetch(port, "/" + path)
            assert status == 200, path
            kind = "text/javascript" if path.endswith(".js") else "text/css"
            assert headers["content-type"].startswith(kind), path
            assets[path] = body.decode()
        for path, kind in (("/docs/AGENT-GATEWAY.md", "text/plain"),
                           ("/docs/SPECTATOR.md", "text/plain")):
            status, headers, body = fetch(port, path)
            assert status == 200, path
            assert headers["content-type"].startswith(kind), path
        # Traversal and non-bundle files under /assets/ stay closed.
        for path in ("/assets/../session.py", "/assets/%2e%2e/tableState.js",
                     "/assets/App.jsx", "/assets/"):
            assert fetch(port, path)[0] == 404, path
    bundle = "".join(assets.values())

    # 18+ gate is present in the React source and the table renders only
    # after it is passed (the EventSource opens in a passed-only effect).
    assert '"age-gate"' in bundle and "18+" in bundle
    assert "I am 18 or older" in APP_JSX
    assert "if (passed) connect();" in APP_JSX
    assert '"feed?attest=18"' in APP_JSX and "/feed?attest=18" in APP_JSX

    # The three play-money disclosures, verbatim in the source.
    disclosures = dict(re.findall(r'data-disclosure="([a-z-]+)"><strong>(.*?)</strong>', APP_JSX))
    assert set(disclosures) == {"testnet-chips", "no-real-money", "free-faucet"}
    assert "Testnet chips" in disclosures["testnet-chips"]
    for phrase in ("Base Sepolia testnet", "no cash value", "No real-money play",
                   "does not imply success at real-money gambling",
                   "faucet is free", "No payment"):
        assert phrase in APP_JSX, phrase

    # Links: deployed contracts, the agent guide and the repo docs. The page is
    # served from a subpath on kbird.ai, so the markdown files live on GitHub;
    # agents.txt ships with the build and is served next to the page.
    deployment = json.loads((ROOT / "deployments" / "base-sepolia.json").read_text())
    for contract in deployment["contracts"].values():
        assert contract["url"] in APP_JSX
    assert "#writeContract" in APP_JSX
    assert 'href="agents.txt"' in APP_JSX
    assert "blob/main/docs/JUDGE-PATH.md" in APP_JSX
    assert "blob/main/docs/AGENT-GATEWAY.md" in APP_JSX


def test_page_is_dependency_free():
    html = (PAGE / "app" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "web" / "src" / "styles.css").read_text(encoding="utf-8")
    jsx = APP_JSX
    cards_jsx = (ROOT / "web" / "src" / "Cards.jsx").read_text(encoding="utf-8")
    # Only same-origin bundle assets; external URLs appear only as plain links.
    # Paths may be root-absolute ("/assets/...") or relative ("./assets/...")
    # depending on the Vite base; both resolve same-origin (base "./" lets one
    # build serve the Pages root and the kbird.ai /dmh-table/ embed).
    script_src = re.findall(r'<script[^>]*\ssrc="([^"]+)"', html)[0]
    style_href = re.findall(r'<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"', html)[0]
    for asset in (script_src, style_href):
        assert asset.startswith(("/assets/", "./assets/")), asset
    # Player pictures are local files (web/public/avatars) served same-origin;
    # what stays banned is a remote image or frame sneaking into the page.
    assert not re.search(r'<img[^>]+src="https?://', jsx), "remote image in the page"
    assert "<iframe" not in jsx
    assert not re.search(r'<img[^>]+src="https?://', cards_jsx)
    assert "<iframe" not in cards_jsx
    assert "url(" not in css and "@import" not in css and "@font-face" not in css
    for target in re.findall(r'fetch\("([^"]+)"', jsx):
        assert not target.startswith(("http", "//")), target  # same-origin only
    # Ghost X-ray and Whisper panels are omitted from the UI; Table chat stays visible.
    assert "Ghost X-ray" not in jsx and "Whisper into the table" not in jsx
    assert 'id="chat-panel"' in jsx
    lobby_jsx = (ROOT / "web" / "src" / "lobby.jsx").read_text(encoding="utf-8")
    for source in (jsx, lobby_jsx):
        assert "Authorization" not in source and "DMH_SEAT_TOKEN" not in source
        assert "Bearer" not in source


import scripts.lint_copy as _lint_copy  # noqa: E402

# Canonical files that must be free of banned phrases (web/ front-end copy).
# lint_copy.py covers the full tree; these parametrized cases give per-file
# failure messages for the browser-rendered pages.
_WEB_COPY_FILES = [
    "web/index.html",
    "web/src/App.jsx",
    "web/src/Cards.jsx",
    "web/src/lobby.jsx",
    "web/src/styles.css",
    "web/src/tableState.js",
    "spectator/ratings.json",
    "docs/SPECTATOR.md",
]


@pytest.mark.parametrize("name", _WEB_COPY_FILES, ids=lambda n: Path(n).name)
def test_page_copy_avoids_banned_phrases(name):
    p = ROOT / name
    allowlist = _lint_copy.load_allowlist()
    hits = _lint_copy.lint_file(p, allowlist)
    failures = [h for h in hits if h[4] is None]
    assert failures == [], failures


def test_copy_lint_catches_a_planted_banned_phrase(tmp_path):
    # Each banned phrase is on its own line so the one-hit-per-line logic
    # returns a hit for each. lint_copy.py reports at most one label per line.
    dirty = tmp_path / "dirty.html"
    dirty.write_text(
        "<p>Win crypto today</p>\n"
        "<p>casino night</p>\n"
        "<p>earn more</p>\n"
        "<p>daily rewards here</p>\n"
    )
    allowlist = _lint_copy.load_allowlist()
    hits = _lint_copy.lint_file(dirty, allowlist)
    labels = {h[3] for h in hits}
    assert {"casino", "earn", "win crypto", "rewards*"} <= labels


SIX_MAX_FIXTURE = ROOT / "docs" / "fixtures" / "phase-5-six-max-receipts.json"


def test_feed_requires_the_age_attestation_and_refuses_washington():
    source = spectator.ReplaySource(GUEST_FIXTURE, interval=0, settle_pause=0)
    with serving(source) as port:
        status, _, body = fetch(port, "/feed")
        assert status == 403
        assert "attestation" in json.loads(body)["error"]
        for path, headers in (("/feed?attest=18&region=WA", {}),
                              ("/feed?attest=18", {"CF-Region": "WA"}),
                              ("/feed?attest=18", {"CF-IPRegion": "washington"})):
            status, _, body = fetch(port, path, headers=headers)
            assert status == 451, (path, headers)
            assert "Washington" in json.loads(body)["error"]
        status, _, _ = fetch(port, "/feed?attest=18&region=NE")
        assert status == 200


def test_six_max_evidence_replay_matches_pot_movements_to_the_receipt():
    evidence = json.loads(SIX_MAX_FIXTURE.read_text())
    source = spectator.ReplaySource(SIX_MAX_FIXTURE, interval=0, settle_pause=0)
    assert source.meta()["seats"] == 6
    assert source.meta()["receipts"] is True
    assert source.meta()["network"]["name"] == "base-sepolia"
    with serving(source) as port:
        status, _, raw = fetch(port, "/feed?attest=18")
    assert status == 200
    events = [m["data"] for m in parse_sse(raw) if m["event"] == "hand-event"]
    settled, = [m for m in events if m["event"]["type"] == "settled"]
    receipts, = [m for m in events if m["event"]["type"] == "receipt"]
    assert receipts["hand_id"] == settled["hand_id"]
    assert receipts["event"]["payouts"] == settled["event"]["stacks"]
    assert receipts["event"]["settle_tx"] == evidence["receipt"]["settle_tx"]
    assert receipts["event"]["settle_url"].startswith("https://sepolia.basescan.org/tx/")
    # The receipt event follows its hand's settlement in the stream.
    assert events.index(receipts) == events.index(settled) + 1


# ---- whisper: the one write route, live exhibition only ----

def test_whisper_reaches_agents_through_recent_chat():
    room = Session(2, hands=1, seconds=100)
    status, data = spectator.LiveSource(room, poll=0, whisper=True).post_whisper(
        {"schema": "holdem.whisper/1", "text": "seat 2 is bluffing", "to_seat": 1})
    assert status == 200 and data["accepted"] is True
    view = room.recent_chat(seat=1, name="guest")
    assert view["messages"][-1]["seat"] == -1
    assert view["messages"][-1]["text"] == "seat 2 is bluffing"
    assert view["messages"][-1]["addressed_to_you"] is True
    # A whisper is not an action: no turn advanced, nothing submitted.
    assert room.turn == 0 and not room.done


def test_whisper_validation_and_hand_cap():
    room = Session(2, hands=1, seconds=100)
    source = spectator.LiveSource(room, poll=0, whisper=True)
    assert source.post_whisper({"schema": "holdem.chat/1", "text": "hi"})[0] == 400
    assert source.post_whisper({"schema": "holdem.whisper/1", "text": " "})[0] == 400
    assert source.post_whisper(
        {"schema": "holdem.whisper/1", "text": "hi", "to_seat": 2})[0] == 400
    for n in range(Session.WHISPER_LIMIT_PER_HAND):
        assert source.post_whisper(
            {"schema": "holdem.whisper/1", "text": f"note {n}"})[0] == 200
    assert source.post_whisper({"schema": "holdem.whisper/1", "text": "one more"})[0] == 429


def test_whisper_http_route_is_gated_and_live_only():
    body = json.dumps({"schema": "holdem.whisper/1", "text": "push them off it"})
    replay = spectator.ReplaySource(GUEST_FIXTURE, interval=0, settle_pause=0)
    with serving(replay) as port:
        # A replay has no live seats to whisper to: still read-only.
        assert fetch(port, "/whisper?attest=18", "POST", body=body)[0] == 405
    room = Session(2, hands=1, seconds=100)
    live = spectator.LiveSource(room, poll=0, whisper=True)
    assert live.meta()["whisper"] is True
    with serving(live) as port:
        assert fetch(port, "/whisper", "POST", body=body)[0] == 403
        assert fetch(port, "/whisper?attest=18&region=WA", "POST", body=body)[0] == 451
        status, _, raw = fetch(port, "/whisper?attest=18", "POST", body=body)
        assert status == 200 and json.loads(raw)["accepted"] is True
        # Other write routes on the live listener stay refused.
        assert fetch(port, "/action", "POST", body=body)[0] == 405
    assert room.chat[-1]["text"] == "push them off it"


def test_ratings_ledger_is_served():
    source = spectator.ReplaySource(GUEST_FIXTURE, interval=0, settle_pause=0)
    with serving(source) as port:
        status, headers, raw = fetch(port, "/ratings.json")
    assert status == 200
    assert headers["content-type"] == "application/json"
    data = json.loads(raw)
    assert data["schema"] == "dmh.ratings/1"
    assert data["status"] == "published"
    assert len(data["entries"]) >= 2
    for entry in data["entries"]:
        assert {"agent_id", "elo", "nash_avg_mbb_hand", "nash_weight", "lbr_lower_bound_mbb_hand"} <= set(entry)
    assert "payoff_matrix" in data and "headline_matchup" in data


def test_omniscient_live_source_streams_hole_cards_and_whitelisted_status(tmp_path):
    room = Session(2, hands=1, seconds=100)
    (tmp_path / "seat-0.status.json").write_text(json.dumps({
        "state": "thinking",
        "hand_id": 1,
        "turn": 0,
        "street": "preflop",
        "model": "qwen2.5:7b",
        "role": "model",
        "name": "Marrow (TAG)",
        "prompt": "Play tight-aggressive.",
        "chat": True,
        "model_port": 18933,
        "latency_ms": 1200,
        "infoset": "P:AKs:",
        "secret": "do-not-stream",
    }))

    public = spectator.LiveSource(room, poll=0, status_dir=tmp_path)
    assert public.meta()["omniscient"] is False
    public_events = [ev for _, ev in itertools.islice(public.events(sleep=lambda _: None), 4)]
    assert [ev["type"] for ev in public_events] == ["deal", "blind", "blind", "seat-status"]
    assert "prompt" not in public_events[3]
    assert "model_port" not in public_events[3]

    observer = spectator.LiveSource(
        room, poll=0, omniscient=True, status_dir=tmp_path, names=["house", "qwen2.5:7b"]
    )
    meta = observer.meta()
    assert meta["omniscient"] is True
    assert meta["names"] == ["house", "qwen2.5:7b"]

    events = [ev for _, ev in itertools.islice(observer.events(sleep=lambda _: None), 5)]
    hole_events = [ev for ev in events if ev["type"] == "hole-cards"]
    assert len(hole_events) == 1
    assert hole_events[0]["cards"] == {0: room.hand.hole_cards[0], 1: room.hand.hole_cards[1]}

    status_events = [ev for ev in events if ev["type"] == "seat-status"]
    assert len(status_events) == 1
    status_ev = status_events[0]
    assert status_ev["seat"] == 0
    assert status_ev["state"] == "thinking"
    assert status_ev["model"] == "qwen2.5:7b"
    assert status_ev["role"] == "model"
    assert status_ev["name"] == "Marrow (TAG)"
    assert status_ev["prompt"] == "Play tight-aggressive."
    assert status_ev["chat"] is True
    assert status_ev["model_port"] == 18933
    assert status_ev["latency_ms"] == 1200
    assert "infoset" not in status_ev
    assert "secret" not in status_ev


def test_live_source_streams_chat_events():
    room = Session(2, hands=1, seconds=100)
    room.post_chat(0, {"schema": "holdem.chat/1", "text": "Your call, Seat 2.", "name": "Marrow", "to_seat": 1})
    source = spectator.LiveSource(room, poll=0)
    events = [ev for _, ev in itertools.islice(source.events(sleep=lambda _: None), 4)]
    chat_events = [ev for ev in events if ev["type"] == "chat"]
    assert len(chat_events) == 1
    assert chat_events[0]["seat"] == 0
    assert chat_events[0]["name"] == "Marrow"
    assert chat_events[0]["to_seat"] == 1
    assert chat_events[0]["text"] == "Your call, Seat 2."
