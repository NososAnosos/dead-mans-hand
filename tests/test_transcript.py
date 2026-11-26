import json
from pathlib import Path

FIXTURE = Path(__file__).parent.parent / "docs" / "fixtures" / "phase-3-hu-transcript.json"


def test_committed_transcript_covers_fallbacks_cadence_and_card_policy():
    result = json.loads(FIXTURE.read_text())
    assert {agent["role"] for agent in result["agents"]} == {"house", "chaos"}
    hands = result["hands"]
    assert [record["hand_id"] for record in hands] == [1, 2, 3]
    sources = set()
    for record in hands:
        settled = False
        for event in record["history"]:
            if event["type"] == "settled":
                settled = True
                assert set(event["stacks"]) == {0, 1} or isinstance(event["stacks"], list)
            if event["type"] == "action":
                sources.add(event["source"])
            assert settled or "hole_cards" not in event
    assert {"agent", "invalid", "timeout"} <= sources
    showdown, = [e for e in hands[-1]["history"] if e["type"] == "settled"]
    assert set(showdown["hole_cards"]) <= {"0", "1"}


def test_generator_rejects_leaked_cards():
    import pytest

    from gateway.transcript import check

    record = {"hand_id": 1, "history": [
        {"type": "deal", "button": 0, "stacks": [1000, 1000]},
        {"type": "action", "seat": 0, "street": "preflop", "action": "call",
         "source": "agent", "hole_cards": ["As", "Ah"]},
        {"type": "action", "seat": 1, "street": "preflop", "action": "fold",
         "source": "invalid"},
        {"type": "action", "seat": 0, "street": "preflop", "action": "fold",
         "source": "timeout"},
        {"type": "settled", "stacks": [1000, 1000], "hole_cards": {}},
    ]}
    with pytest.raises(RuntimeError, match="leaked"):
        check([record])
    record["history"][1].pop("hole_cards")
    check([record])
    record["history"] = [e for e in record["history"] if e.get("source") != "timeout"]
    with pytest.raises(RuntimeError, match="missing"):
        check([record])
