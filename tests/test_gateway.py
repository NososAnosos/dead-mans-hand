import base64
import io
import json
import random
import re

import pytest

from gateway.server import handler_for
from gateway.session import Reject, Session


@pytest.fixture
def table():
    now = [0.0]
    return Session(2, hands=2, seconds=1, clock=lambda: now[0]), now


def act(room, seat, action, **fields):
    return room.submit(seat, dict(schema="holdem.act/1", hand_id=room.hand_id, turn=room.turn,
                                  action=action, **fields))


def test_fixed_release_and_resync(table):
    room, now = table
    now[0] = 0.1
    before = room.observe(1)
    act(room, 0, "call")
    assert room.observe(1) == before
    with pytest.raises(Reject, match="cannot act"):
        act(room, 0, "call")
    now[0] = 1.0
    after = room.observe(1)
    assert after["turn"] == 1
    assert after["time_remaining_ms"] == 1000
    assert after["history"][-1]["action"] == "call"
    assert after["history"][-1]["source"] == "agent"
    with pytest.raises(Reject, match="stale"):
        room.submit(1, dict(schema="holdem.act/1", hand_id=1, turn=0, action="check"))


def test_budget_one_reprompt_and_timeouts(table):
    room, now = table
    for bad in ({"action": "raise_to", "amount": True}, {"action": "check"}):
        with pytest.raises(Reject) as exc:
            act(room, 0, **bad)
        assert exc.value.status == 422
    with pytest.raises(Reject) as exc:
        act(room, 0, "call")
    assert exc.value.status == 409
    assert len(room.observe(1)["history"]) == 3
    now[0] = 1.0
    obs = room.observe(1)
    assert obs["history"][-2]["action"] == "fold"
    assert obs["history"][-2]["source"] == "invalid"
    assert obs["history"][-1]["hole_cards"] == {}
    now[0] = 2.0
    room.tick()
    act(room, 1, "call")
    now[0] = 4.0
    obs = room.observe(0)
    assert obs["history"][-2]["action"] == "check"
    assert obs["history"][-2]["source"] == "timeout"


def test_disconnect_folds_and_retry_within_original_clock(table):
    room, now = table
    now[0] = 0.8
    with pytest.raises(Reject):
        act(room, 0, "raise_to", amount=11)
    act(room, 0, "raise_to", amount=20)
    now[0] = 2.0
    room.tick()
    assert [event["action"] for event in room.records[0]["history"]
            if event["type"] == "action"] == ["raise_to", "fold"]


def test_old_hand_cannot_act_after_new_deal(table):
    room, now = table
    now[0] = 2.0
    obs = room.observe(1)
    assert (obs["hand_id"], obs["turn"]) == (2, 0)
    with pytest.raises(Reject, match="stale"):
        room.submit(1, dict(schema="holdem.act/1", hand_id=1, turn=0, action="fold"))


def test_fast_mode_and_wrong_seat():
    room = Session(2, fast=True)
    with pytest.raises(Reject) as exc:
        act(room, 1, "fold")
    assert exc.value.status == 409
    act(room, 0, "call")
    assert room.observe(1)["legal"]["can_check"]


@pytest.mark.parametrize("seats", range(2, 7))
def test_projection_across_random_legal_traces(seats):
    rng = random.Random(seats)
    fields = set("""schema hand_id turn ruleset seat street hole_cards board pot_total
        amount_to_call stacks folded all_in street_contributions contributions button_seat
        acting_seat legal history time_remaining_ms time_bank_ms rng_commitment session_done""".split())
    for _ in range(8):
        room = Session(seats, hands=1, fast=True)
        early = []
        while True:
            hand = room.hand
            for seat in range(seats):
                obs = room.observe(seat)
                if not hand.is_complete:
                    early.append(json.dumps(obs))
                assert set(obs) == fields
                assert obs["hole_cards"] == hand.hole_cards[seat]
                visible = set(hand.board + hand.hole_cards[seat])
                if hand.is_complete:
                    for shown in hand.showdown_reveals:
                        visible.update(hand.hole_cards[shown])
                cards = re.findall(r'"([2-9TJQKA][cdhs])"', json.dumps(obs))
                assert set(cards) <= visible
                assert (obs["legal"] is not None) == (seat == hand.actor)
            if room.done:
                assert sum(hand.stacks) == seats * 1000
                # The shuffle seed and salt stay private until settlement.
                for raw in hand.reveal():
                    forms = (raw.hex(), base64.b64encode(raw).decode().rstrip("="),
                             base64.urlsafe_b64encode(raw).decode().rstrip("="))
                    for text in early:
                        assert raw.hex() not in text.lower()
                        assert not any(form in text for form in forms)
                break
            actor = hand.actor
            legal = room.observe(actor)["legal"]
            choices = [{"action": "check" if legal["can_check"] else "call"}, {"action": "fold"}]
            if legal["can_all_in"]:
                choices.append({"action": "all_in"})
            if legal["raise_to_range"]:
                choices.append({"action": legal["wager_type"], "amount": legal["raise_to_range"][0]})
            act(room, actor, **rng.choice(choices))


def http_request(room, method, path, token, body=None, *, handler=None):
    if handler is None:
        handler = handler_for(room, ["a", "b"])
    payload = json.dumps(body).encode() if body is not None else b""
    request = (f"{method} {path} HTTP/1.1\r\nHost: test\r\nConnection: close\r\n"
               f"Authorization: Bearer {token}\r\nContent-Length: {len(payload)}\r\n\r\n")
    target = io.BytesIO()

    class MemoryHandler(handler):
        def setup(self):
            self.rfile = io.BytesIO(request.encode() + payload)
            self.wfile = target

        def finish(self):
            pass

    MemoryHandler(None, ("local", 0), None)
    headers, response = target.getvalue().split(b"\r\n\r\n", 1)
    return int(headers.split()[1]), json.loads(response)


def test_http_tokens_bind_seat_and_public_history(table):
    room, now = table
    for method, path in [("GET", "/observation"), ("GET", "/history"), ("POST", "/action")]:
        assert http_request(room, method, path, "nope")[0] == 401
    assert http_request(room, "GET", "/observation", "b")[1]["seat"] == 1
    body = dict(schema="holdem.act/1", hand_id=1, turn=0, action="fold")
    assert http_request(room, "POST", "/action", "b", body)[0] == 409
    assert http_request(room, "POST", "/action", "a", body)[0] == 200
    assert http_request(room, "GET", "/history", "b")[1] == {"hands": []}
    now[0] = 1
    record = http_request(room, "GET", "/history", "b")[1]["hands"][0]
    assert record["history"][-1]["hole_cards"] == {}


def test_hosted_agent_constrains_model_output(table, monkeypatch):
    from gateway import hosted

    room, _ = table
    obs = room.observe(0)

    def response(text):
        def open_request(req, timeout):
            sent = json.loads(req.data)
            prompt = json.loads(sent["messages"][1]["content"])
            assert prompt["observation"] == obs
            assert prompt["legal_menu"] == hosted.menu(obs)
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": text}}]}).encode())
        return open_request

    for text, action in [('{"action":"call"}', "call"), ('{"action":"send"}', "fold"),
                         ('{"action":"raise_to","amount":999999999}', "fold"), ("garbage", "fold"),
                         ('```json\n{"action":"call"}\n```', "call"),
                         ('```\n{"action":"call"}\n```', "call"),
                         ('```json\n{"action":"send"}\n```', "fold")]:
        monkeypatch.setattr(hosted, "urlopen", response(text))
        assert hosted.model_choice(obs, "fixture", 18440, "Test strategy")["action"] == action


def test_hosted_model_choice_reports_outcomes(table, monkeypatch):
    from urllib.error import URLError
    from gateway import hosted

    room, _ = table
    obs = room.observe(0)

    def ok_response(text):
        def open_request(req, timeout):
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": text}}]}).encode())
        return open_request

    def fail_with(exc):
        def open_request(req, timeout):
            raise exc
        return open_request

    for text, expected in [('{"action":"call"}', "model"),
                           ('{"action":"send"}', "fallback-off-menu"),
                           ("garbage", "fallback-malformed")]:
        report = {}
        monkeypatch.setattr(hosted, "urlopen", ok_response(text))
        hosted.model_choice(obs, "fixture", 18440, "Test strategy", report)
        assert report["outcome"] == expected
        assert isinstance(report["latency_ms"], int)
        if expected != "fallback-malformed":
            assert "raw" in report

    for exc, expected in [(TimeoutError("timed out"), "fallback-timeout"),
                          (URLError(TimeoutError("read timed out")), "fallback-timeout"),
                          (URLError("connection refused"), "fallback-error")]:
        report = {}
        monkeypatch.setattr(hosted, "urlopen", fail_with(exc))
        choice = hosted.model_choice(obs, "fixture", 18440, "Test strategy", report)
        assert choice == {"action": "fold"}
        assert report["outcome"] == expected

    report = {}
    low_budget = dict(obs, time_remaining_ms=50)
    choice = hosted.model_choice(low_budget, "fixture", 18440, "Test strategy", report)
    assert choice == {"action": "fold"}
    assert report["outcome"] == "fallback-budget"


def test_status_writer_and_play_reporting(tmp_path, monkeypatch):
    from gateway import agent as agent_mod

    monkeypatch.setattr(agent_mod.time, "sleep", lambda _: None)
    status_path = tmp_path / "seat-0.status.json"
    writer = agent_mod.StatusWriter(
        status_path, model="qwen2.5:7b", meta={"role": "model", "prompt": "Play tight.", "chat": True}
    )
    writer.waiting()
    assert json.loads(status_path.read_text()) == {
        "state": "waiting", "model": "qwen2.5:7b", "role": "model", "prompt": "Play tight.", "chat": True
    }
    assert not (tmp_path / "seat-0.status.json.tmp").exists()
    # Unchanged state writes are deduplicated.
    status_path.write_text("sentinel")
    writer.waiting()
    assert status_path.read_text() == "sentinel"
    writer.done()
    assert json.loads(status_path.read_text()) == {
        "state": "done", "model": "qwen2.5:7b", "role": "model", "prompt": "Play tight.", "chat": True
    }

    play_status = tmp_path / "seat-1.status.json"
    reporter = agent_mod.StatusWriter(play_status, model="test-model")

    responses = iter([
        (202, {"waiting_for_seats": 1}),
        (200, {"hand_id": 1, "turn": 0, "street": "preflop", "legal": {"can_check": False}, "session_done": False}),
        (200, {"hand_id": 1, "turn": 1, "street": "preflop", "legal": None, "session_done": False}),
        (200, {"hand_id": 1, "turn": 2, "street": "preflop", "legal": {"can_check": True}, "session_done": False}),
        (200, {"hand_id": 1, "turn": 3, "street": "preflop", "legal": {"can_check": True}, "session_done": False}),
        (200, {"hand_id": 1, "turn": 4, "street": "preflop", "legal": {"can_check": True}, "session_done": False}),
        (200, {"session_done": True}),
    ])
    post_statuses = iter([200, 409, 422])
    observed_statuses = []

    class FakeClient:
        def request(self, method, path, body=None):
            if method == "GET":
                observed_statuses.append(json.loads(play_status.read_text()))
                return next(responses)
            return next(post_statuses), {}

    def fake_policy(obs):
        # Thinking status is published before policy runs.
        assert json.loads(play_status.read_text())["state"] == "thinking"
        if obs["turn"] == 4:
            return None
        fake_policy.report = {"outcome": "model"}
        return [{"action": "call" if obs["turn"] == 0 else "check"}]

    accepted, rejected = agent_mod.play(FakeClient(), fake_policy, reporter=reporter)
    assert (accepted, rejected) == (1, 1)
    assert observed_statuses[0] == {"state": "waiting", "model": "test-model"}
    # Turn 1 is another seat's turn: the last acted status must not be overwritten by waiting.
    assert observed_statuses[2]["state"] == "acted"
    assert observed_statuses[2]["outcome"] == "model"
    assert observed_statuses[4]["outcome"] == "fallback-late"
    assert observed_statuses[5]["outcome"] == "rejected"
    assert observed_statuses[6]["outcome"] == "fallback-silent"
    assert json.loads(play_status.read_text()) == {"state": "done", "model": "test-model"}


def test_scripted_seats_answer_whispers_but_stay_quiet_otherwise():
    from gateway.agent import scripted_say

    obs = {"seat": 1, "stacks": [1000, 1000, 1000], "hand_id": 1}
    state = {}
    # Silent table, not this seat's greeting hand: nothing to say.
    quiet = {"messages": [], "can_speak": True}
    assert scripted_say(quiet, obs, state, "guest") == (None, None)
    # A directed whisper gets an answer from its target seat only.
    whispered = {"can_speak": True, "messages": [
        {"id": 7, "seat": -1, "name": "whisper", "to_seat": 1, "text": "push them",
         "addressed_to_you": True}]}
    say, to_seat = scripted_say(whispered, obs, state, "guest")
    assert say and to_seat is None
    # The same whisper is not re-answered on the next decision.
    assert scripted_say(whispered, obs, state, "guest") == (None, None)
    # Another seat does not answer a whisper directed elsewhere.
    other = {"seat": 0, "stacks": [1000, 1000, 1000], "hand_id": 1}
    assert scripted_say(whispered, other, {}, "house") == (None, None)
    # Without speaking budget, even a directed whisper gets no reply.
    broke = {"can_speak": False, "messages": whispered["messages"]}
    assert scripted_say(broke, obs, {}, "guest") == (None, None)


def test_scripted_six_max_chat_rotates_without_duplicate_lockout():
    from gateway.agent import scripted_say

    roles = ("house", "guest", "chaos", "house", "guest", "chaos")
    history = []
    states = [{} for _ in range(6)]
    for hand_id in range(1, 5):
        for street in ("preflop", "flop", "turn", "river"):
            for seat in range(6):
                ctx = {
                    "can_speak": True,
                    "messages": [
                        dict(m, addressed_to_you=(m.get("to_seat") == seat))
                        for m in history[-10:]
                    ],
                }
                obs = {"seat": seat, "stacks": [1000] * 6, "hand_id": hand_id, "street": street}
                say, to_seat = scripted_say(ctx, obs, states[seat], roles[seat])
                if say:
                    assert all(m["text"].lower() != say.lower() for m in history[-4:])
                    history.append({
                        "id": len(history) + 1, "hand_id": hand_id,
                        "seat": seat, "to_seat": to_seat, "text": say,
                    })
    assert len(history) >= 12
    assert len({m["text"] for m in history}) >= 8


def test_session_chat_aging_and_anti_slop_guardrails():
    now = [0.0]
    room = Session(3, hands=3, seconds=1, fast=True, clock=lambda: now[0])
    handler = handler_for(room, ["t0", "t1", "t2"])

    assert http_request(room, "GET", "/chat", "nope", handler=handler)[0] == 401
    assert http_request(room, "POST", "/chat", "nope",
                        {"schema": "holdem.chat/1", "text": "hi"}, handler=handler)[0] == 401

    # Seat 0 sends one unprompted message.
    status, res = http_request(
        room, "POST", "/chat", "t0",
        {"schema": "holdem.chat/1", "text": "Your raise looks thin.", "name": "Marrow (TAG)", "to_seat": 1},
        handler=handler,
    )
    assert status == 200 and res["accepted"] is True

    # Seat 0 cannot double-post unprompted in the same hand.
    status, _ = http_request(
        room, "POST", "/chat", "t0",
        {"schema": "holdem.chat/1", "text": "Still thin.", "name": "Marrow (TAG)"},
        handler=handler,
    )
    assert status == 429

    # Seat 1 sees addressed_to_you and can_speak=True, and rejects duplicate text.
    status, chat_view = http_request(room, "GET", "/chat?name=Vesper+%28LAG%29", "t1", handler=handler)
    assert status == 200
    assert chat_view["can_speak"] is True
    assert chat_view["messages"][0]["addressed_to_you"] is True
    assert chat_view["messages"][0]["hands_ago"] == 0

    dup_status, _ = http_request(
        room, "POST", "/chat", "t1",
        {"schema": "holdem.chat/1", "text": "your raise looks thin.", "name": "Vesper (LAG)"},
        handler=handler,
    )
    assert dup_status == 429

    # Seat 1 replies mentioning Marrow; now Seat 0 gets 1 reply budget, then locks out.
    assert http_request(
        room, "POST", "/chat", "t1",
        {"schema": "holdem.chat/1", "text": "Careful Marrow, pay to find out.", "name": "Vesper (LAG)"},
        handler=handler,
    )[0] == 200
    status, chat_s0 = http_request(room, "GET", "/chat?name=Marrow+%28TAG%29", "t0", handler=handler)
    assert status == 200 and chat_s0["can_speak"] is True and chat_s0["addressed_since_last"] is True
    assert http_request(
        room, "POST", "/chat", "t0",
        {"schema": "holdem.chat/1", "text": "Done.", "name": "Marrow (TAG)"},
        handler=handler,
    )[0] == 200
    assert http_request(
        room, "POST", "/chat", "t0",
        {"schema": "holdem.chat/1", "text": "One more.", "name": "Marrow (TAG)"},
        handler=handler,
    )[0] == 429

    # Advance across hands and verify hand-age filtering.
    room.submit(0, {"schema": "holdem.act/1", "hand_id": 1, "turn": 0, "action": "fold"})
    room.submit(1, {"schema": "holdem.act/1", "hand_id": 1, "turn": 1, "action": "fold"})
    now[0] = 2.0
    room.tick()
    assert room.hand_id == 2
    status, aged = http_request(room, "GET", "/chat", "t0", handler=handler)
    assert status == 200 and aged["can_speak"] is True
    assert all(m["hands_ago"] == 1 and m["turns_ago"] is None for m in aged["messages"])
    assert room.recent_chat(seat=0, max_hand_age=0)["messages"] == []


def test_hosted_model_choice_with_chat_extracts_say_without_breaking_action(table, monkeypatch):
    from gateway import hosted

    room, _ = table
    obs = room.observe(0)
    chat_ctx = {
        "messages": [{"seat": 1, "name": "Vesper", "text": "Fold already.", "hands_ago": 0, "addressed_to_you": True}],
        "can_speak": True,
        "addressed_since_last": True,
        "your_name": "Marrow",
        "seat_names": {0: "Marrow", 1: "Vesper"},
    }

    def ok_response(text):
        def open_request(req, timeout):
            sent = json.loads(req.data)
            payload = json.loads(sent["messages"][1]["content"])
            assert "table_chat" in payload and "chat_state" in payload
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": text}}]}).encode())
        return open_request

    report = {}
    monkeypatch.setattr(hosted, "urlopen", ok_response('{"action":"call","say":"Nice try, Vesper.","to":1}'))
    choice = hosted.model_choice(obs, "fixture", 18933, "Play tight.", report, chat_context=chat_ctx)
    assert choice == {"action": "call"}
    assert report["outcome"] == "model"
    assert report["say"] == "Nice try, Vesper."
    assert report["to_seat"] == 1

    # Off-menu action with chat fields still falls back safely and does not emit say.
    report = {}
    monkeypatch.setattr(hosted, "urlopen", ok_response('{"action":"shove_it","say":"Ignored","to":1}'))
    choice = hosted.model_choice(obs, "fixture", 18933, "Play tight.", report, chat_context=chat_ctx)
    assert choice == {"action": "fold"}
    assert report["outcome"] == "fallback-off-menu"
    assert "say" not in report


def test_burn_profiles_mirrored_rotation_is_zero_sum(tmp_path):
    from scripts.burn_profiles import run_burn

    def stub_chooser(obs, model, port, instructions, report=None, *, chat_context=None):
        legal = obs["legal"]
        if report is not None:
            report["outcome"] = "model"
            report["latency_ms"] = 10
            if chat_context and chat_context.get("can_speak") and obs["turn"] == 0:
                report["say"] = f"Hand {obs['hand_id']} action."
        if "Vesper" in instructions and legal["raise_to_range"]:
            return {"action": legal["wager_type"], "amount": legal["raise_to_range"][0]}
        return {"action": "check" if legal["can_check"] else "call"}

    out_path = tmp_path / "burn.json"
    result = run_burn(
        deals=1,
        chat_enabled=True,
        out_path=out_path,
        chooser=stub_chooser,
        verbose=False,
    )
    assert result["hands_completed"] == 6
    assert sum(entry["net_chips"] for entry in result["rankings"]) == 0
    assert len(result["rankings"]) == 6
    for entry in result["rankings"]:
        assert entry["hands"] == 6
        assert isinstance(entry["elo"], int)
        assert "bb_per_100" in entry and "vpip_pct" in entry and "pfr_pct" in entry
    assert out_path.exists()
    assert json.loads(out_path.read_text())["hands_completed"] == 6


def test_hosted_menu_offers_legal_pot_sized_wagers():
    from gateway import hosted

    room = Session(6, hands=1, fast=True)
    obs = room.observe(room.hand.actor)
    menu = hosted.menu(obs)
    raises = [c["amount"] for c in menu if c["action"] == "raise_to"]
    assert raises == [20, 35]
    assert {"action": "all_in"} in menu
    for entry in menu:
        room._parse(dict(schema="holdem.act/1", hand_id=obs["hand_id"], turn=obs["turn"], **entry))

    # Advance to flop by having all seats check/call preflop.
    while room.hand.street == "preflop":
        actor = room.hand.actor
        legal = room.observe(actor)["legal"]
        act(room, actor, "check" if legal["can_check"] else "call")

    flop_obs = room.observe(room.hand.actor)
    flop_menu = hosted.menu(flop_obs)
    bets = [c["amount"] for c in flop_menu if c["action"] == "bet_to"]
    assert bets == [10, 30, 60]
    for entry in flop_menu:
        room._parse(dict(schema="holdem.act/1", hand_id=flop_obs["hand_id"], turn=flop_obs["turn"], **entry))


def test_tournament_eliminates_busted_seats_until_one_winner():
    room = Session(3, hands=20, fast=True, tournament=True, blind_interval=2)
    saw_blind_level_2 = False
    while not room.done:
        sub_actor = room.hand.actor
        if sub_actor is None:
            room.tick()
            continue
        actor = room.table_seat(sub_actor)
        obs = room.observe(actor)
        legal = obs["legal"]
        if room.hand_id == 1 and actor == 1:
            choice = {"action": "fold"}
        elif room.hand_id == 2:
            # Verify any eliminated seat has no hole cards and cannot act; advance cleanly to hand 3.
            for seat in range(3):
                if room.table_stacks[seat] == 0:
                    s_obs = room.observe(seat)
                    assert s_obs["hole_cards"] == []
                    assert s_obs["folded"][seat] is True
                    assert s_obs["legal"] is None
            choice = {"action": "check" if legal["can_check"] else "call"}
        elif legal["can_all_in"]:
            choice = {"action": "all_in"}
        elif legal["can_check"]:
            choice = {"action": "check"}
        elif legal["call_amount"] > 0:
            choice = {"action": "call"}
        else:
            choice = {"action": "fold"}
        if room.hand_id == 3:
            assert room.blinds == (10, 20)
            saw_blind_level_2 = True
        room.submit(actor, dict(schema="holdem.act/1", hand_id=obs["hand_id"], turn=obs["turn"], **choice))

    assert saw_blind_level_2 is True
    assert room.done is True
    assert room.champion is not None
    assert sum(room.table_stacks) == 3000
    assert room.table_stacks[room.champion] == 3000
    assert len(room.eliminations) == 2


def test_hosted_model_choice_handles_empty_system_prompt(table, monkeypatch):
    from gateway import hosted

    room, _ = table
    obs = room.observe(0)
    chat_ctx = {"messages": [], "can_speak": True, "addressed_since_last": False,
                "your_name": "Base (Control)", "seat_names": {0: "Base (Control)"}}

    def ok_response(req, timeout):
        sent = json.loads(req.data)
        sys_msg = sent["messages"][0]["content"]
        assert not sys_msg.startswith("\n")
        assert "Return ONE JSON object" in sys_msg
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": '{"action":"call"}'}}]}).encode())

    monkeypatch.setattr(hosted, "urlopen", ok_response)
    report = {}
    choice = hosted.model_choice(obs, "haiku", 18934, "", report, chat_context=chat_ctx)
    assert choice == {"action": "call"}
    assert report["outcome"] == "model"


def test_provisioned_seats_get_full_clock_after_join():
    now = [0.0]
    room = Session(2, clock=lambda: now[0], wait_for_seats=True)
    assert http_request(room, "GET", "/observation", "a") == (202, {"waiting_for_seats": 1})
    now[0] = 60
    room.tick()
    _, obs = http_request(room, "GET", "/observation", "b")
    assert obs["turn"] == 0
    assert obs["time_remaining_ms"] == 5000
