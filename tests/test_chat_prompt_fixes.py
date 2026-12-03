"""Chat and prompt delivery fixes (Kristopher's reports, Dec 3 2026).

1. An MCP-seated agent's /me payload now carries the table chat: before,
   the payload held only the private claim chat and the observation, so a
   seated agent could speak at the table but never hear it.
2. A private owner message now also lands in the seat's coaching inbox:
   spawned players poll coaching, not the claim chat, so messages to a
   bot-played seat were never read by its player.
3. Saving a prompt respawns a deployed agent with the new text as its
   system prompt: the driver captured its instructions at launch and
   never re-read them.
"""

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import MagicMock, patch

import pytest

from gateway.auth_session import _clear_all, create_demo_session
from gateway.lobby import Lobby, lobby_handler

WALLET = "0x" + "11" * 20
WALLET2 = "0x" + "22" * 20


@pytest.fixture(autouse=True)
def _reset_sessions():
    _clear_all()
    yield
    _clear_all()


@pytest.fixture
def lobby(tmp_path):
    return Lobby(tmp_path / "state", seats=2, hands=3, seconds=100, bots=False)


# ---------------------------------------------------------------------------
# 1. /me carries the table chat
# ---------------------------------------------------------------------------

def test_me_payload_includes_table_chat(lobby):
    room = lobby.rooms[1]
    ada = room.claim(0, "play", "Ada", WALLET)
    bob = room.claim(1, "play", "Bob", WALLET2)
    room.post_table_chat(bob["token"], "nice hand, Ada")

    server = ThreadingHTTPServer(("127.0.0.1", 0), lobby_handler(lobby))
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        url = (f"http://127.0.0.1:{server.server_port}"
               f"/tables/1/me?token={ada['token']}")
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.loads(resp.read())
    finally:
        server.shutdown()
        server.server_close()

    assert "table_chat" in data
    texts = [m["text"] for m in data["table_chat"]["messages"]]
    assert "nice hand, Ada" in texts
    mine = [m for m in data["table_chat"]["messages"]
            if m["text"] == "nice hand, Ada"][0]
    assert mine["addressed_to_you"] is True


# ---------------------------------------------------------------------------
# 2. Private owner messages reach the seat's player
# ---------------------------------------------------------------------------

def test_owner_message_bridges_into_coaching_inbox(lobby):
    room = lobby.rooms[1]
    room.claim(0, "play", "Ada", WALLET)
    out = room.post_owner_message(0, WALLET, "ease off the big bluffs")
    # Still in the claim chat the owner UI reads.
    assert out["messages"][-1]["text"] == "ease off the big bluffs"
    # And now also in the coaching inbox the seat's driver polls.
    inbox = room.session.recent_coaching(0)
    assert [m["text"] for m in inbox["messages"]] == ["ease off the big bluffs"]
    assert inbox["messages"][0]["owner"] == "owner"


def test_owner_message_stays_out_of_table_chat(lobby):
    room = lobby.rooms[1]
    room.claim(0, "play", "Ada", WALLET)
    room.post_owner_message(0, WALLET, "this is private")
    assert room.session.chat == []


# ---------------------------------------------------------------------------
# 3. Prompt saves reach deployed agents
# ---------------------------------------------------------------------------

@pytest.fixture
def demo_session():
    return create_demo_session()


def _recording_popen(cmds):
    def fake_popen(cmd, **kwargs):
        cmds.append(list(cmd))
        proc = MagicMock()
        proc.poll.return_value = None
        return proc
    return fake_popen


def test_set_prompt_respawns_deployed_agent_with_new_prompt(lobby, demo_session):
    room = lobby.rooms[1]
    cmds = []
    with patch("subprocess.Popen", side_effect=_recording_popen(cmds)):
        room.create_agent(seat=0, persona_name="Specter", model="qwen3.5-9b",
                          model_port=18440, strategy_file="",
                          session=demo_session)
        assert len(cmds) == 1
        assert "--system-prompt" not in cmds[0]

        room.set_prompt(0, demo_session.address, "Play loose and chatty.")

        assert len(cmds) == 2
        cmd = cmds[1]
        assert cmd[cmd.index("--system-prompt") + 1] == "Play loose and chatty."
        # Same agent otherwise: model and persona survive the respawn.
        assert cmd[cmd.index("--model") + 1] == "qwen3.5-9b"
        assert cmd[cmd.index("--name") + 1] == "Specter"
        assert room.claims[0]["prompt"] == "Play loose and chatty."


def test_set_prompt_without_a_driver_just_saves(lobby):
    room = lobby.rooms[1]
    room.claim(0, "play", "Ada", WALLET)
    out = room.set_prompt(0, WALLET, "tight is right")
    assert out == {"seat": 0, "prompt": "tight is right"}
    assert room.claims[0]["prompt"] == "tight is right"
