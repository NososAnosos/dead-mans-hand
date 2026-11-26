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


def test_provisioned_seats_get_full_clock_after_join():
    now = [0.0]
    room = Session(2, clock=lambda: now[0], wait_for_seats=True)
    assert http_request(room, "GET", "/observation", "a") == (202, {"waiting_for_seats": 1})
    now[0] = 60
    room.tick()
    _, obs = http_request(room, "GET", "/observation", "b")
    assert obs["turn"] == 0
    assert obs["time_remaining_ms"] == 5000
