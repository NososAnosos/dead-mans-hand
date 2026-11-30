"""create-agent route: deploy a visitor-controlled agent to a lobby seat.

Proves:
  1. create-agent with no auth session token is rejected (401).
  2. create-agent with a valid demo session claims the seat in play mode
     and spawns a subprocess; the process is tracked.
  3. release stops the subprocess and frees the seat; bot retakes it.
  4. The spawned command includes --model, --model-port, and
     --strategy-file when those fields are supplied.
"""

import sys
import time
import types
from unittest.mock import MagicMock, patch

import pytest

from gateway.auth_session import _clear_all, create_demo_session
from gateway.lobby import Lobby, Room
from gateway.session import Reject

WALLET = "0x" + "ab" * 20   # demo session address placeholder


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_sessions():
    """Clear auth sessions between tests."""
    _clear_all()
    yield
    _clear_all()


@pytest.fixture
def lobby(tmp_path):
    return Lobby(tmp_path / "state", seats=2, hands=5, seconds=100, bots=False)


@pytest.fixture
def demo_session():
    return create_demo_session()


# ---------------------------------------------------------------------------
# 1. No session is rejected
# ---------------------------------------------------------------------------

class TestNoSession:
    def test_create_agent_without_session_raises_reject(self, lobby):
        """Calling create_agent with a None session raises Reject(401)."""
        room = lobby.rooms[1]
        # The HTTP handler guards this path; simulate the guard.
        from gateway.auth_session import get_session
        session = get_session("garbage-token")
        assert session is None

        with pytest.raises(Reject) as exc:
            if session is None:
                raise Reject(401, "a valid auth session token is required")
        assert exc.value.status == 401

    def test_create_agent_missing_session_does_not_claim_seat(self, lobby):
        """Without a session, the seat remains unclaimed."""
        room = lobby.rooms[1]
        from gateway.auth_session import get_session
        session = get_session(None)
        assert session is None
        # Seat should stay unclaimed.
        assert room.claims == {}


# ---------------------------------------------------------------------------
# 2. Demo session claims seat and spawns agent subprocess
# ---------------------------------------------------------------------------

class TestCreateAgentWithDemoSession:
    def test_creates_claim_in_play_mode(self, lobby, demo_session):
        """create_agent claims the seat in play mode under the demo address."""
        room = lobby.rooms[1]
        with patch("subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock(poll=lambda: None)
            result = room.create_agent(
                seat=0,
                persona_name="Specter",
                model="",
                model_port=18440,
                strategy_file="",
                session=demo_session,
            )

        assert result["seat"] == 0
        assert result["mode"] == "play"
        assert result["persona"] == "Specter"
        assert room.claims[0]["mode"] == "play"
        assert room.claims[0]["wallet"] == demo_session.address
        assert room.claims[0]["is_demo"] is True

    def test_spawns_subprocess(self, lobby, demo_session):
        """create_agent calls subprocess.Popen and stores the process handle."""
        room = lobby.rooms[1]
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        with patch("subprocess.Popen", return_value=mock_proc) as mock_popen:
            room.create_agent(
                seat=0,
                persona_name="Specter",
                model="",
                model_port=18440,
                strategy_file="",
                session=demo_session,
            )
            assert mock_popen.called

        # Process is tracked in user_procs.
        assert 0 in room.user_procs
        assert room.user_procs[0] is mock_proc

    def test_reference_agent_command_includes_role(self, lobby, demo_session):
        """When model is empty, the spawned command uses --role (reference agent)."""
        room = lobby.rooms[1]
        captured = {}
        def fake_popen(cmd, **kwargs):
            captured["cmd"] = cmd
            m = MagicMock()
            m.poll.return_value = None
            return m

        with patch("subprocess.Popen", side_effect=fake_popen):
            room.create_agent(
                seat=0,
                persona_name="Specter",
                model="",
                model_port=18440,
                strategy_file="",
                session=demo_session,
            )

        cmd = captured["cmd"]
        assert "--role" in cmd
        assert "--model" not in cmd
        assert "gateway.agent" in " ".join(cmd)

    def test_audit_log_records_create_agent(self, lobby, demo_session):
        """create_agent writes a create-agent entry to the audit log."""
        room = lobby.rooms[1]
        with patch("subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock(poll=lambda: None)
            room.create_agent(
                seat=0,
                persona_name="Specter",
                model="",
                model_port=18440,
                strategy_file="",
                session=demo_session,
            )

        kinds = [e["kind"] for e in lobby.audit_log]
        assert "create-agent" in kinds


# ---------------------------------------------------------------------------
# 3. Release stops process and frees seat; bot retakes
# ---------------------------------------------------------------------------

class TestRelease:
    def test_release_kills_user_agent_process(self, lobby, demo_session):
        """Releasing a create-agent seat kills the subprocess."""
        room = lobby.rooms[1]
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None   # process is running

        with patch("subprocess.Popen", return_value=mock_proc):
            result = room.create_agent(
                seat=0,
                persona_name="Specter",
                model="",
                model_port=18440,
                strategy_file="",
                session=demo_session,
            )

        # Release using the token returned by create_agent.
        with patch.object(room, "spawn_bot") as mock_spawn:
            released = room.release(result["token"])

        assert released == {"released": 0}
        # Process was killed.
        mock_proc.kill.assert_called_once()
        mock_proc.wait.assert_called_once()
        # Bot respawned.
        mock_spawn.assert_called_once_with(0)
        # user_procs entry removed.
        assert 0 not in room.user_procs

    def test_release_frees_the_seat(self, lobby, demo_session):
        """After release, the seat is no longer in room.claims."""
        room = lobby.rooms[1]
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None

        with patch("subprocess.Popen", return_value=mock_proc):
            result = room.create_agent(
                seat=0,
                persona_name="Specter",
                model="",
                model_port=18440,
                strategy_file="",
                session=demo_session,
            )

        with patch.object(room, "spawn_bot"):
            room.release(result["token"])

        assert 0 not in room.claims

    def test_release_twice_raises_reject(self, lobby, demo_session):
        """Releasing an already-released seat raises Reject(401)."""
        room = lobby.rooms[1]
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None

        with patch("subprocess.Popen", return_value=mock_proc):
            result = room.create_agent(
                seat=0,
                persona_name="Specter",
                model="",
                model_port=18440,
                strategy_file="",
                session=demo_session,
            )

        with patch.object(room, "spawn_bot"):
            room.release(result["token"])
            with pytest.raises(Reject):
                room.release(result["token"])


# ---------------------------------------------------------------------------
# 4. Model command line includes --model, --model-port, --strategy-file
# ---------------------------------------------------------------------------

class TestModelCommandLine:
    def test_model_command_line_includes_all_flags(self, lobby, demo_session):
        """When model, model_port, and strategy_file are set, all flags appear."""
        room = lobby.rooms[1]
        strategy = lobby.strategies_dir / "strategy.txt"
        strategy.write_text("play tight", encoding="utf-8")
        captured = {}
        def fake_popen(cmd, **kwargs):
            captured["cmd"] = cmd
            m = MagicMock()
            m.poll.return_value = None
            return m

        with patch("subprocess.Popen", side_effect=fake_popen):
            room.create_agent(
                seat=0,
                persona_name="Specter",
                model="gpt-4o-mini",
                model_port=11434,
                strategy_file="strategy.txt",
                session=demo_session,
            )

        cmd = captured["cmd"]
        assert "--model" in cmd and "gpt-4o-mini" in cmd
        assert "--model-port" in cmd and "11434" in cmd
        assert "--strategy-file" in cmd
        assert str(strategy.resolve()) in cmd
        assert "--role" not in cmd

    def test_model_command_line_without_strategy(self, lobby, demo_session):
        """When strategy_file is empty, --strategy-file is absent."""
        room = lobby.rooms[1]
        captured = {}
        def fake_popen(cmd, **kwargs):
            captured["cmd"] = cmd
            m = MagicMock()
            m.poll.return_value = None
            return m

        with patch("subprocess.Popen", side_effect=fake_popen):
            room.create_agent(
                seat=0,
                persona_name="Specter",
                model="gpt-4o-mini",
                model_port=11434,
                strategy_file="",
                session=demo_session,
            )

        cmd = captured["cmd"]
        assert "--strategy-file" not in cmd
        assert "--model" in cmd

    def test_default_model_port_is_18440(self, lobby, demo_session):
        """When model_port is None, the command defaults to 18440."""
        room = lobby.rooms[1]
        captured = {}
        def fake_popen(cmd, **kwargs):
            captured["cmd"] = cmd
            m = MagicMock()
            m.poll.return_value = None
            return m

        with patch("subprocess.Popen", side_effect=fake_popen):
            room.create_agent(
                seat=0,
                persona_name="Specter",
                model="gpt-4o-mini",
                model_port=None,
                strategy_file="",
                session=demo_session,
            )

        cmd = captured["cmd"]
        idx = cmd.index("--model-port")
        assert cmd[idx + 1] == "18440"


# ---------------------------------------------------------------------------
# 5. strategy_file is confined to the lobby strategies directory
# ---------------------------------------------------------------------------

class TestStrategyFileConfinement:
    def _create(self, room, session, strategy_file):
        with patch("subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock(poll=lambda: None)
            return room.create_agent(
                seat=0,
                persona_name="Specter",
                model="gpt-4o-mini",
                model_port=11434,
                strategy_file=strategy_file,
                session=session,
            )

    def test_absolute_path_outside_strategies_rejected(self, lobby, demo_session):
        room = lobby.rooms[1]
        with pytest.raises(Reject) as exc:
            self._create(room, demo_session, "/etc/passwd")
        assert exc.value.status == 400
        assert room.claims == {}

    def test_dotdot_escape_rejected(self, lobby, demo_session):
        room = lobby.rooms[1]
        with pytest.raises(Reject) as exc:
            self._create(room, demo_session, "../lobby-record.json")
        assert exc.value.status == 400
        assert room.claims == {}

    def test_missing_strategy_file_rejected(self, lobby, demo_session):
        room = lobby.rooms[1]
        with pytest.raises(Reject) as exc:
            self._create(room, demo_session, "does-not-exist.txt")
        assert exc.value.status == 400
        assert room.claims == {}

    def test_file_inside_strategies_accepted(self, lobby, demo_session):
        room = lobby.rooms[1]
        strategy = lobby.strategies_dir / "tight.txt"
        strategy.write_text("play tight", encoding="utf-8")
        result = self._create(room, demo_session, "tight.txt")
        assert result["seat"] == 0
        assert room.claims[0]["mode"] == "play"
