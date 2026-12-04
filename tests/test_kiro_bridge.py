"""The Kiro bridge: house seats fed by real inference, and the ledger that says so.

No test here spends a credit. The bridge is exercised through a fake runner and
a fake subprocess, so `pytest -q` stays free and offline.
"""

import json
import time
from unittest.mock import MagicMock, patch

import pytest

from gateway.lobby import Lobby, Room, house_system_prompt, HOUSE_PLAYERS
from tools.kiro_bridge import server as bridge_mod

WALLET = "0x" + "11" * 20


# ---------------------------------------------------------------------------
# room wiring: a house seat becomes a model seat when the room has a model
# ---------------------------------------------------------------------------

def _recording_popen(cmds):
    def fake_popen(cmd, **kwargs):
        cmds.append(list(cmd))
        proc = MagicMock()
        proc.poll.return_value = None
        return proc
    return fake_popen


@pytest.fixture
def lobby(tmp_path):
    return Lobby(tmp_path / "state", seats=6, hands=3, seconds=100, bots=False)


def test_house_seat_is_driven_by_the_model_when_the_room_has_one(lobby):
    room = lobby.rooms[1]
    room.model = "kiro-qwen3-coder-next"
    room.model_port = 8796
    cmds = []
    with patch("subprocess.Popen", side_effect=_recording_popen(cmds)):
        room.spawn_driver(2, "house", "Marrow", "tight-aggressive")

    cmd = cmds[0]
    assert cmd[cmd.index("--model") + 1] == "kiro-qwen3-coder-next"
    assert cmd[cmd.index("--model-port") + 1] == "8796"
    prompt = cmd[cmd.index("--system-prompt") + 1]
    assert "Marrow" in prompt and "tight-aggressive" in prompt
    assert "--role" not in cmd
    # Chat stays on: the model writes the table talk, not the scripted pools.
    assert "--chat" in cmd


def test_house_seat_falls_back_to_the_builtin_role_without_a_model(lobby):
    room = lobby.rooms[1]
    cmds = []
    with patch("subprocess.Popen", side_effect=_recording_popen(cmds)):
        room.spawn_driver(1, "chaos", "Hex", "hyper-aggressive")

    cmd = cmds[0]
    assert cmd[cmd.index("--role") + 1] == "chaos"
    assert "--model" not in cmd


def test_the_seat_label_names_what_is_really_playing(lobby):
    room = lobby.rooms[1]
    assert room.model_label() == "host policy"
    room.model = "kiro-claude-haiku-5.5"
    assert room.model_label() == "kiro · claude-haiku-5.5"


def test_house_prompts_are_style_specific_and_silent_about_being_a_model():
    tag = house_system_prompt("Marrow", "tight-aggressive")
    tagger = house_system_prompt("Hex", "hyper-aggressive")
    assert tag != tagger
    for prompt in (tag, tagger):
        lowered = prompt.lower()
        assert "prompt" in lowered  # the instruction to never mention it
        assert "never mention" in lowered


# ---------------------------------------------------------------------------
# bridge: OpenAI shape, timeouts, ledger
# ---------------------------------------------------------------------------

class FakeRunner:
    def __init__(self, answer=None, error=None):
        self.answer = answer or json.dumps({"action": "call"})
        self.error = error
        self.prompts = []

    def run(self, prompt, timeout=None):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.answer


def _bridge(tmp_path, runner, multiplier=0.05):
    ledger = bridge_mod.Ledger(tmp_path / "ledger.jsonl")
    bridge = bridge_mod.Bridge("qwen3-coder-next", ledger, runner=runner)
    bridge.multipliers = {"qwen3-coder-next": multiplier}
    return bridge


def _body():
    return {
        "model": "qwen3-coder-next",
        "messages": [
            {"role": "system", "content": "Return exactly one legal_menu object as JSON."},
            {"role": "user", "content": json.dumps({"observation": {"seat": 2}, "legal_menu": [{"action": "call"}]})},
        ],
        "max_tokens": 160,
    }


def test_completion_answers_in_the_openai_shape(tmp_path):
    bridge = _bridge(tmp_path, FakeRunner('{"action": "call"}'))
    reply, ms = bridge.complete(_body())

    assert reply["object"] == "chat.completion"
    assert reply["choices"][0]["message"]["role"] == "assistant"
    assert json.loads(reply["choices"][0]["message"]["content"]) == {"action": "call"}
    assert reply["usage"]["total_tokens"] > 0
    assert ms >= 0


def test_the_prompt_carries_the_scope_lock_and_both_turns(tmp_path):
    runner = FakeRunner()
    _bridge(tmp_path, runner).complete(_body())
    prompt = runner.prompts[0]
    assert "no tools" in prompt.lower()
    assert "<SYSTEM>" in prompt and "<USER>" in prompt
    assert "legal_menu" in prompt


def test_a_timeout_is_recorded_as_a_failure_and_raised(tmp_path):
    bridge = _bridge(tmp_path, FakeRunner(error=TimeoutError("too slow")))
    with pytest.raises(TimeoutError):
        bridge.complete(_body())
    stats = bridge.ledger.stats()
    assert stats["calls"] == 1 and stats["failures"] == 1
    assert stats["multiplier_units"] == 0.0


def test_a_failed_call_spends_no_credit_units(tmp_path):
    bridge = _bridge(tmp_path, FakeRunner(error=RuntimeError("kiro-cli exit 1")))
    with pytest.raises(RuntimeError):
        bridge.complete(_body())
    with pytest.raises(RuntimeError):
        bridge.complete(_body())
    stats = bridge.ledger.stats()
    assert stats["failures"] == 2
    assert stats["multiplier_units"] == 0.0


def test_the_ledger_records_multiplier_units_and_tokens(tmp_path):
    bridge = _bridge(tmp_path, FakeRunner(), multiplier=0.05)
    bridge.complete(_body())
    bridge.complete(_body())
    stats = bridge.ledger.stats()
    assert stats["calls"] == 2
    assert stats["multiplier_units"] == pytest.approx(0.1)
    assert stats["tokens_est"] > 0
    lines = (tmp_path / "ledger.jsonl").read_text().strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["model"] == "qwen3-coder-next" and first["ok"] is True


def test_the_caller_budget_caps_the_call(tmp_path, monkeypatch):
    seen = {}

    class BudgetRunner:
        def run(self, prompt, timeout=None):
            seen["timeout"] = timeout
            return "{}"

    bridge = _bridge(tmp_path, BudgetRunner())
    body = dict(_body(), timeout_s=4)
    bridge.complete(body)
    assert seen["timeout"] == 4


# ---------------------------------------------------------------------------
# session hygiene: the bridge cleans up only what it created
# ---------------------------------------------------------------------------

def test_pruning_removes_only_the_sessions_the_call_created(tmp_path, monkeypatch):
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    old = session_dir / "old-session.json"
    old.write_text("{}")
    monkeypatch.setattr(bridge_mod, "SESSION_DIR", session_dir)

    runner = bridge_mod.KiroRunner("qwen3-coder-next", binary="/bin/true")

    def fake_run(cmd, input=None, capture_output=True, text=True, timeout=None, cwd=None):
        (session_dir / "new-session.json").write_text("{}")
        return MagicMock(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(bridge_mod.subprocess, "run", fake_run)
    assert runner.run("hello") == "ok"
    assert old.exists(), "a session the bridge did not create must survive"
    assert not (session_dir / "new-session.json").exists(), "its own session should be cleaned"
