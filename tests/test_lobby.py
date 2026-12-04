"""Lobby: seat claims (play and coach), isolated spectator chat, coaching."""

import json
import time
from unittest.mock import PropertyMock, patch

import pytest

from gateway.lobby import Lobby, Room
from gateway.session import Reject, Session

WALLET = "0x" + "11" * 20
WALLET2 = "0x" + "22" * 20


@pytest.fixture
def lobby(tmp_path):
    return Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False)


def test_claim_modes_and_wallet_validation(lobby):
    room = lobby.rooms[1]
    with pytest.raises(Reject, match="wallet"):
        room.claim(0, "play", "Ada", "not-a-wallet")
    with pytest.raises(Reject, match="mode"):
        room.claim(0, "watch", "Ada", WALLET)
    got = room.claim(0, "coach", "Ada", WALLET)
    assert got["mode"] == "coach" and got["token"]
    with pytest.raises(Reject, match="already claimed"):
        room.claim(0, "play", "Bob", WALLET2)
    kinds = [e["kind"] for e in lobby.audit_log]
    assert "claim" in kinds


def test_full_table_spawns_a_new_table(lobby):
    room = lobby.rooms[1]
    room.claim(0, "play", "Ada", WALLET)
    got = room.claim(1, "coach", "Bob", WALLET2)
    assert got["table_full"] is True
    assert got["new_table"] == 2 and 2 in lobby.rooms


def test_coaching_is_private_and_delivered_on_fetch(lobby):
    room = lobby.rooms[1]
    got = room.claim(1, "coach", "Ada", WALLET)
    msg = room.post_coaching(got["token"], "play tight and fold more")
    assert msg["seat"] == 1
    # Private: coaching never appears in table chat.
    assert room.session.chat == []
    assert room.session.coaching_status(1)["delivered"] == 0
    inbox = room.session.recent_coaching(1)
    assert inbox["messages"][0]["text"] == "play tight and fold more"
    assert room.session.coaching_status(1)["delivered"] == 1
    # A play-mode claim cannot coach, and a coach cannot act.
    play = room.claim(0, "play", "Bob", WALLET2)
    with pytest.raises(Reject):
        room.post_coaching(play["token"], "go")
    with pytest.raises(Reject):
        room.act_for(got["token"], "fold")


def test_spectator_chat_is_isolated_from_the_table(lobby):
    room = lobby.rooms[1]
    room.post_spectator_chat("watcher", "that bot is bluffing")
    assert room.spectator_chat[-1]["text"] == "that bot is bluffing"
    assert room.session.chat == []  # agents never see spectator chat
    assert room.session.coaching == []


def test_table_chat_requires_a_claimed_seat(lobby):
    room = lobby.rooms[1]
    with pytest.raises(Reject, match="claimed seat"):
        room.post_table_chat("nope", "hello table")
    got = room.claim(0, "coach", "Ada", WALLET)
    out = room.post_table_chat(got["token"], "hello table")
    assert out["accepted"] is True
    assert room.session.chat[-1]["seat"] == 0
    assert room.session.chat[-1]["name"] == "Ada"


def test_release_frees_the_seat(lobby):
    room = lobby.rooms[1]
    got = room.claim(0, "play", "Ada", WALLET)
    assert room.release(got["token"]) == {"released": 0}
    assert room.claims == {}
    with pytest.raises(Reject, match="claim token"):
        room.release(got["token"])


def test_idle_claim_expires_and_frees_the_seat(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False, claim_ttl=60)
    room = lobby.rooms[1]
    got = room.claim(0, "play", "Ada", WALLET)
    room.claims[0]["last_act"] = time.time() - 61  # silent past the TTL
    assert room.expire_idle_claims() == [0]
    assert 0 not in room.claims
    assert any(e["kind"] == "claim-expired" for e in lobby.audit_log)
    with pytest.raises(Reject, match="play-mode claim"):
        room.act_for(got["token"], "fold")


def test_claim_activity_survives_the_ttl_sweep(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False, claim_ttl=60)
    room = lobby.rooms[1]
    got = room.claim(0, "play", "Ada", WALLET)
    room.claims[0]["last_act"] = time.time() - 61
    room.post_table_chat(got["token"], "still here")  # activity resets the idle clock
    assert room.expire_idle_claims() == []
    assert 0 in room.claims


def test_claim_ttl_zero_disables_the_sweep(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False, claim_ttl=0)
    room = lobby.rooms[1]
    room.claim(0, "play", "Ada", WALLET)
    room.claims[0]["last_act"] = time.time() - 10_000
    assert room.expire_idle_claims() == []
    assert 0 in room.claims


def test_claim_ttl_rejects_negative_values(tmp_path):
    with pytest.raises(ValueError, match="claim_ttl"):
        Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False, claim_ttl=-5)


def test_tournament_mode_reaches_the_table_session(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    assert room.tournament is True
    assert room.session.tournament is True
    plain = Lobby(tmp_path / "plain", seats=2, hands=3, seconds=100, bots=False)
    assert plain.rooms[1].session.tournament is False


def test_coaching_guides_scripted_seats():
    from gateway.agent import apply_coaching

    obs = {"legal": {"can_check": True, "raise_to_range": [20, 100], "wager_type": "bet_to"},
           "amount_to_call": 0}
    ctx = {"messages": [{"text": "be aggressive, put pressure on"}]}
    assert apply_coaching([{"action": "check"}], obs, ctx)[0]["action"] == "bet_to"
    obs2 = {"legal": {"can_check": False, "raise_to_range": None, "wager_type": "raise_to"},
            "amount_to_call": 60}
    ctx2 = {"messages": [{"text": "play tight, fold more"}]}
    assert apply_coaching([{"action": "call"}], obs2, ctx2) == [{"action": "fold"}]
    assert apply_coaching([{"action": "check"}], obs, None) == [{"action": "check"}]


def test_lobby_exposes_persona_names_and_bot_wallets(tmp_path):
    personas = [("Marrow (TAG)", "play tight"), ("Vesper (LAG)", "play loose")]
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False,
                  model="test-model", personas=personas)
    summary = lobby.summary()["tables"][0]
    assert summary["names"] == ["Marrow (TAG)", "Vesper (LAG)"]
    assert summary["roles"] == ["model", "model"]
    assert "bot_wallets" in summary


def test_lobby_restart_with_existing_state_dir(tmp_path):
    """A service restart reuses the state dir: stale seat dirs and seat
    files must not crash startup (regression: mkdir without exist_ok and
    O_EXCL seat files crashed the systemd restart path)."""
    state = tmp_path / "state"
    stale = state / "table-1"
    stale.mkdir(parents=True)
    (stale / "seat-0.json").write_text(json.dumps({"port": 1, "token": "stale"}))
    with patch.object(Room, "spawn_bot"):
        lobby = Lobby(state, seats=2, hands=2, seconds=100, bots=True)
    try:
        data = json.loads((stale / "seat-0.json").read_text())
        assert data["token"] != "stale"
        assert isinstance(data["port"], int) and data["port"] > 0
    finally:
        lobby.rooms[1].gateway.shutdown()


def test_mcp_lobby_server_lists_claims_speaks_and_releases(tmp_path):
    import asyncio
    from gateway.mcp_seat import build_lobby_server

    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False)
    room = lobby.rooms[1]

    def fake_http(_base, method, path, body=None):
        from gateway.auth_session import create_wallet_session, get_session
        from gateway.session import Reject
        from gateway.siwe import build_message

        if method == "GET" and path == "/lobby.json":
            return lobby.summary()
        if method == "GET" and path.startswith("/auth/siwe-nonce"):
            address = path.split("address=")[1].split("&")[0]
            message, nonce = build_message(address, "kbird.ai")
            return {"message": message, "nonce": nonce}
        if method == "POST" and path.startswith("/auth/siwe-verify"):
            sess = create_wallet_session(body["message"], body["signature"])
            return {"token": sess.token, "address": sess.address, "is_demo": False}
        if method == "POST" and path.startswith("/tables/1/claim"):
            # Mirror the lobby handler's session gate.
            session = get_session(body.get("auth_token"))
            if session is None:
                raise Reject(401, "a valid auth session token is required")
            return room.claim(body["seat"], body["mode"], body["name"], session.address)
        if method == "GET" and path.startswith("/tables/1/me"):
            token = path.split("token=")[1]
            seat, claim = room.claim_for_token(token)
            return {"seat": seat, "mode": claim["mode"], "observation": room.observe_for(seat)}
        if method == "POST" and path.startswith("/tables/1/table-chat"):
            return room.post_table_chat(body["token"], body["text"])
        if method == "POST" and path.startswith("/tables/1/release"):
            return room.release(body["token"])
        raise AssertionError((method, path))

    server = build_lobby_server("http://127.0.0.1:8479", http_call=fake_http,
                                key_file=tmp_path / "agent-key")

    async def exercise():
        def parse(res):
            return res[1] if isinstance(res, tuple) else json.loads(res[0].text)

        tools = {t.name for t in await server.list_tools()}
        assert {"list_tables", "claim_seat", "read_observation", "submit_action",
                "speak_table_chat", "coach_seat", "release_seat"} <= tools
        tables = parse(await server.call_tool("list_tables", {}))
        assert len(tables["tables"]) == 1
        claimed = parse(await server.call_tool("claim_seat", {
            "table_id": 1, "seat": 0, "name": "MCPBot", "wallet": WALLET, "mode": "play",
        }))
        assert claimed["seat"] == 0 and "token" not in claimed
        obs = parse(await server.call_tool("read_observation", {}))
        assert obs["seat"] == 0
        spoke = parse(await server.call_tool("speak_table_chat", {"text": "MCP agent seated."}))
        assert spoke["accepted"] is True
        rel = parse(await server.call_tool("release_seat", {}))
        assert rel == {"released": 0}

    asyncio.run(exercise())


def test_no_bots_opens_an_empty_table(tmp_path):
    """--no-bots: seats exist and are claimable, but no house process is
    spawned and no hand has been played, so the table sits empty."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False)
    room = lobby.rooms[1]
    try:
        assert room.procs == {}
        assert room.gateway is not None
        assert room.session.waiting == {0, 1}
        assert room.claims == {}
        assert room.session.records == []
        assert (room.seat_dir / "seat-0.json").exists()
    finally:
        room.gateway.shutdown()


def test_no_bots_table_deals_only_after_every_seat_connects(tmp_path):
    """The first hand waits for the last seat to poll an observation."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False)
    room = lobby.rooms[1]
    try:
        assert room.session.observe(0) == {"waiting_for_seats": 1}
        assert room.session.records == []
        observation = room.session.observe(1)
        assert "waiting_for_seats" not in observation
        assert "legal_actions" in observation or "hole_cards" in observation
    finally:
        room.gateway.shutdown()


def test_spawn_table_takes_a_seat_count(tmp_path):
    """A two-seat test table can be opened next to the six-seat default."""
    lobby = Lobby(tmp_path / "state", seats=6, hands=3, seconds=100, bots=False)
    try:
        assert lobby.spawn_table(2) == 2
        assert lobby.rooms[2].seats == 2
        assert lobby.rooms[2].gateway is not None
        with pytest.raises(ValueError):
            lobby.spawn_table(1)
        with pytest.raises(ValueError):
            lobby.spawn_table(7)
    finally:
        for room in lobby.rooms.values():
            room.gateway.shutdown()


def test_stale_table_is_pruned_but_the_newest_and_claimed_ones_stay(tmp_path):
    """A quiet table past its TTL is closed; a claimed one and the newest stay."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False, table_ttl=60)
    try:
        first = lobby.rooms[1]
        second_id = lobby.spawn_table()
        third_id = lobby.spawn_table()
        # age the two older tables past the TTL
        first.created_at -= 120
        lobby.rooms[second_id].created_at -= 120
        lobby.rooms[second_id].claim(0, "play", "Ada", WALLET)

        closed = lobby.prune_tables(now=time.time())

        assert closed == [1]
        assert 1 not in lobby.rooms
        assert second_id in lobby.rooms            # has a claim
        assert third_id in lobby.rooms             # newest table
        assert [e["kind"] for e in lobby.audit_log].count("table-closed") == 1
    finally:
        for room in lobby.rooms.values():
            room.gateway.shutdown()


def test_table_ttl_zero_disables_pruning(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False, table_ttl=0)
    try:
        lobby.spawn_table()
        for room in lobby.rooms.values():
            room.created_at -= 10 ** 6
        assert lobby.prune_tables(now=time.time()) == []
        assert len(lobby.rooms) == 2
    finally:
        for room in lobby.rooms.values():
            room.gateway.shutdown()


def test_table_ttl_rejects_negative_values(tmp_path):
    with pytest.raises(ValueError):
        Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False, table_ttl=-1)


def test_claiming_counts_as_connected(tmp_path):
    """A claimed seat shows as connected without waiting for a first poll."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False)
    room = lobby.rooms[1]
    try:
        room.claim(0, "play", "Hark", WALLET)
        table = lobby.summary()["tables"][0]
        assert (table["waiting"], table["connected"]) == (1, 1)
        assert room.session.waiting == {1}
    finally:
        room.gateway.shutdown()


def test_release_before_the_first_hand_frees_the_seat(tmp_path):
    """Leaving an undealt table puts the seat back on offer."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False)
    room = lobby.rooms[1]
    try:
        claim = room.claim(0, "play", "Hark", WALLET)
        room.release(claim["token"])
        table = lobby.summary()["tables"][0]
        assert (table["waiting"], table["connected"]) == (2, 0)
        assert room.claims == {}
    finally:
        room.gateway.shutdown()


def test_finished_table_clears_its_seats(tmp_path):
    """When a table is done its seats read as open again."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False)
    room = lobby.rooms[1]
    try:
        room.claim(0, "play", "Hark", WALLET)
        with room.session.lock:
            room.session.done = True
        table = lobby.summary()["tables"][0]
        assert room.claims == {}
        assert table["waiting"] == 2 and table["connected"] == 0
        assert [e["kind"] for e in lobby.audit_log].count("seats-cleared") == 1
    finally:
        room.gateway.shutdown()


def test_table_can_ask_for_house_bots(tmp_path):
    """A single agent can open a table with house bots as opponents."""
    lobby = Lobby(tmp_path / "state", seats=6, hands=2, seconds=100, bots=False)
    try:
        with patch.object(Room, "spawn_bot"):
            bot_table = lobby.spawn_table(2, True)
        assert lobby.rooms[bot_table].bots is True
        assert lobby.rooms[1].bots is False
    finally:
        for room in lobby.rooms.values():
            room.gateway.shutdown()


def test_table_starts_with_two_players_of_six(tmp_path):
    """A signed-in wallet can start a six-seat table with two seats filled."""
    lobby = Lobby(tmp_path / "state", seats=6, hands=5, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        room.claim(0, "play", "A", WALLET)
        room.claim(3, "play", "B", WALLET2)
        out = room.start_table()
        assert out == {"started": True, "seats": [0, 3]}
        assert room.session.waiting == set()
        assert room.session._active_seats == [0, 3]
        assert room.session.table_stacks[1] == 0
        assert [e["kind"] for e in lobby.audit_log].count("table-started") == 1
    finally:
        room.gateway.shutdown()


def test_start_needs_two_seated_players(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=6, hands=5, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        room.claim(0, "play", "A", WALLET)
        with pytest.raises(Reject, match="two seated players"):
            room.start_table()
    finally:
        room.gateway.shutdown()


def test_late_claim_buys_back_in_after_the_table_started(tmp_path):
    """A seat that sat out at the start is dealt in once someone claims it."""
    lobby = Lobby(tmp_path / "state", seats=6, hands=5, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        room.claim(0, "play", "A", WALLET)
        room.claim(2, "play", "B", WALLET2)
        room.start_table()
        assert room.session.table_stacks[4] == 0
        room.claim(4, "play", "Late", "0x" + "33" * 20)
        assert room.session.table_stacks[4] == room.starting_stack
        assert [e["kind"] for e in lobby.audit_log].count("late-join") == 1
    finally:
        room.gateway.shutdown()


def test_abandoned_table_stops_once_the_hand_settles(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=5, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        a = room.claim(0, "play", "A", WALLET)
        b = room.claim(1, "play", "B", WALLET2)
        room.start_table()
        room.release(a["token"])
        room.release(b["token"])
        # mid-hand: the table keeps going until the hand it is playing ends
        assert room.end_if_abandoned() is False
        with patch("engine.engine.Hand.is_complete", new_callable=PropertyMock, return_value=True):
            assert room.end_if_abandoned() is True
        assert room.session.done is True
        assert [e["kind"] for e in lobby.audit_log].count("table-abandoned") == 1
    finally:
        room.gateway.shutdown()


def test_turn_info_names_the_acting_seat(tmp_path):
    """The turn endpoint reports the seat to act and its remaining clock."""
    lobby = Lobby(tmp_path / "state", seats=3, hands=3, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        room.claim(0, "play", "A", WALLET)
        room.claim(1, "play", "B", WALLET2)
        room.start_table()
        info = room.session.turn_info()
        assert info["acting_seat"] in (0, 1)
        assert 0 < info["time_remaining_ms"] <= 100_000
        assert info["hand_id"] == 1 and info["seconds"] == 100
    finally:
        room.gateway.shutdown()


def test_release_sits_the_seat_out_of_the_next_deal(tmp_path):
    """Leaving folds you for this hand and takes you out of the next one."""
    lobby = Lobby(tmp_path / "state", seats=3, hands=5, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        a = room.claim(0, "play", "A", WALLET)
        room.claim(1, "play", "B", WALLET2)
        room.claim(2, "play", "C", "0x" + "33" * 20)
        room.start_table()
        room.release(a["token"])
        assert 0 in room.session.sitting_out
        # the hand in progress still has the seat, so it can still fold out
        assert room.session.turn_info()["hand_id"] == 1
    finally:
        room.gateway.shutdown()


def test_next_deal_skips_seats_that_left():
    session = Session(3, hands=5, seconds=100, tournament=True, wait_for_seats=True)
    session.waiting.clear()
    session.sit_out(1)
    session._deal(list(session.table_stacks), 0)
    assert session._active_seats == [0, 2]


def test_table_stops_when_only_one_player_is_left():
    session = Session(2, hands=5, seconds=100, tournament=True, wait_for_seats=True)
    session.waiting.clear()
    session.sit_out(0)
    session._deal(list(session.table_stacks), 0)
    assert session.done is True


def test_leaving_forfeits_the_stack():
    """Walking away from a table costs the chips in front of you."""
    session = Session(3, hands=5, seconds=100, tournament=True, wait_for_seats=True)
    session.waiting.clear()
    session.sit_out(1)
    session._deal(list(session.table_stacks), 0)
    assert session.table_stacks[1] == 0
    assert 1 not in session._active_seats


def test_mid_hand_departure_forfeits_at_the_next_deal():
    session = Session(3, hands=5, seconds=100, tournament=True, wait_for_seats=True)
    session.waiting.clear()
    session._deal(list(session.table_stacks), 0)
    chips = session.table_stacks[1]
    session.sit_out(1)                       # hand in progress: stack still stands
    assert session.table_stacks[1] == chips
    session._deal(list(session.table_stacks), 0)
    assert session.table_stacks[1] == 0


def test_owner_view_prompt_and_chat(tmp_path):
    """The wallet holding a seat sees its cards, sets its prompt and talks to it."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        claim = room.claim(0, "play", "Ada", WALLET)
        view = room.owner_view(WALLET)
        assert [s["seat"] for s in view["seats"]] == [0]
        assert "observation" in view["seats"][0]

        got = room.set_prompt(0, WALLET, "Play tight, chat rarely.")
        assert got["prompt"] == "Play tight, chat rarely."
        assert room.claims[0]["prompt"] == "Play tight, chat rarely."

        room.post_owner_message(0, WALLET, "Any read on the big stack?")
        room.post_agent_message(claim["token"], "He folds to pressure.")
        chat = room.claims[0]["chat"]
        assert [m["from"] for m in chat] == ["owner", "agent"]

        with pytest.raises(Reject, match="not held by this wallet"):
            room.set_prompt(0, WALLET2, "anything")
    finally:
        room.gateway.shutdown()


def test_owner_view_is_empty_for_a_wallet_without_seats(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        room.claim(0, "play", "Ada", WALLET)
        assert room.owner_view(WALLET2)["seats"] == []
    finally:
        room.gateway.shutdown()


def test_claim_tells_the_agent_how_its_operator_signs_in(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        demo = room.claim(0, "play", "Demo seat", WALLET, is_demo=True)
        assert "Start demo session" in demo["owner_hint"]
        real = room.claim(1, "play", "Wallet seat", WALLET2, is_demo=False)
        assert "same wallet" in real["owner_hint"]
        assert "Start demo session" not in real["owner_hint"]
    finally:
        room.gateway.shutdown()


def test_house_players_fill_seats_and_start_a_table(tmp_path):
    """The room's own six can make a table deal without any outside agent."""
    lobby = Lobby(tmp_path / "state", seats=6, hands=3, seconds=60, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        seated = room.fill_house(2)
        assert [p["name"] for p in seated] == ["Baron", "Hex"]
        assert room.claims[0]["house"] and room.claims[0]["avatar"].endswith("baron.jpg")
        assert room.summary()["connected"] == 2

        started = room.start_table()
        assert started["seats"] == [0, 1]
        assert not room.session.done
    finally:
        for r in lobby.rooms.values():
            for seat in list(r.procs):
                r.kill_bot(seat)
            r.gateway.shutdown()


def test_a_house_seat_yields_to_a_waiting_wallet_at_the_hand_break(tmp_path):
    lobby = Lobby(tmp_path / "state", seats=2, hands=3, seconds=60, bots=False,
                  tournament=True)
    room = lobby.rooms[1]
    try:
        room.fill_house(2)
        room.start_table()
        assert len(room.session.records) == 0
        res = room.queue_for_seat("0x" + "ab" * 20)
        assert res["queued"] and res["position"] == 1

        room._hands_seen = 0
        room.session.records = [{"hand_id": 1}]          # a hand finished
        freed = room.tick()
        assert freed and freed["seat"] == 1
        assert 1 not in room.claims                       # the seat is on offer again
        assert 0 in room.claims                           # the other house seat stays
        assert [e["kind"] for e in lobby.audit_log].count("house-yield") == 1
    finally:
        for r in lobby.rooms.values():
            for seat in list(r.procs):
                r.kill_bot(seat)
            r.gateway.shutdown()


def test_a_claim_hands_the_agent_a_watch_link():
    """The seat response can carry a single-use link that opens the agent's wallet."""
    from gateway import auth_session
    from gateway.lobby import _watch_link

    auth_session._clear_all()
    try:
        url, ttl = _watch_link(WALLET, "https://kbird.ai/dead-mans-hand/")
        assert url.startswith("https://kbird.ai/dead-mans-hand/?handoff=")
        assert ttl == 600
        code = url.split("handoff=")[1]
        session = auth_session.redeem_handoff(code)
        assert session is not None and session.address == WALLET and not session.is_demo
        assert auth_session.redeem_handoff(code) is None      # single use
    finally:
        auth_session._clear_all()


def test_a_settled_hand_reaches_the_live_stats_exactly_once(tmp_path):
    """act_for and the poll loop share one cursor, so a hand is never recorded twice."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=50, seconds=100, bots=False, fast=True,
                  tournament=True)
    room = lobby.rooms[1]
    a = room.claim(0, "play", "Ada", WALLET)
    b = room.claim(1, "play", "Bob", WALLET2)
    room.start_table()
    tokens = {0: a["token"], 1: b["token"]}
    seen = []
    with patch("gateway.lobby._record_hand", lambda wallet, demo, delta, won: seen.append(wallet)):
        while not room.session.records:
            seat = room.session.turn_info()["acting_seat"]
            room.act_for(tokens[seat], "fold")
        room._drain_new_records(room._last_drained)      # what the poll loop does a moment later
        room._drain_new_records(room._last_drained)
    assert sorted(seen) == sorted([WALLET, WALLET2])


def test_house_claims_never_expire_on_the_ttl_sweep(tmp_path):
    """A house regular is spawned by the room and never polls the table API,
    so the idle sweep must not expire it mid-hand."""
    lobby = Lobby(tmp_path / "state", seats=2, hands=2, seconds=100, bots=False, claim_ttl=60)
    room = lobby.rooms[1]
    room.seat_house(0, {"name": "Baron", "role": "house", "style": "control",
                        "avatar": "avatars/baron.jpg"})
    try:
        room.claims[0]["last_act"] = time.time() - 10_000
        assert room.expire_idle_claims() == []
        assert 0 in room.claims
    finally:
        room.kill_bot(0)
