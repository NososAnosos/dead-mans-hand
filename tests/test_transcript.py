import base64
import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent.parent / "docs" / "fixtures"
FIXTURE = FIXTURES / "phase-3-hu-transcript.json"
GUEST_FIXTURE = FIXTURES / "phase-3-hu-guest-transcript.json"


def assert_fixed_cadence_heads_up(result, roles):
    session = result["session"]
    assert session["fast"] is False
    assert session["seats"] == 2
    assert session["hands"] == 3
    assert 0 < session["seconds"] <= 300
    assert session["roles"] == list(roles)
    assert [agent["role"] for agent in result["agents"]] == list(roles)
    assert all(agent["accepted"] > 0 for agent in result["agents"])


def public_sources_without_early_cards(hands):
    assert [record["hand_id"] for record in hands] == [1, 2, 3]
    sources = set()
    for record in hands:
        settled = False
        for event in record["history"]:
            if event["type"] == "settled":
                settled = True
            if event["type"] == "action":
                sources.add(event["source"])
            assert settled or "hole_cards" not in event
        assert settled
    return sources


def test_committed_transcript_covers_fallbacks_cadence_and_card_policy():
    result = json.loads(FIXTURE.read_text())
    assert {agent["role"] for agent in result["agents"]} == {"house", "chaos"}
    assert_fixed_cadence_heads_up(result, ("house", "chaos"))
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
    assert public_sources_without_early_cards(hands) == sources
    showdown, = [e for e in hands[-1]["history"] if e["type"] == "settled"]
    assert set(showdown["hole_cards"]) <= {"0", "1"}


def test_committed_house_guest_transcript_is_clean_fixed_cadence_session():
    result = json.loads(GUEST_FIXTURE.read_text())
    assert_fixed_cadence_heads_up(result, ("house", "guest"))
    # A cooperative guest legitimately produces only accepted agent actions; the
    # invalid and timeout fallbacks are asserted on the chaos fixture above.
    assert public_sources_without_early_cards(result["hands"]) == {"agent"}


def test_generator_rejects_leaked_cards():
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


def clean_record():
    return {"hand_id": 1, "history": [
        {"type": "deal", "button": 0, "stacks": [1000, 1000]},
        {"type": "action", "seat": 0, "street": "preflop", "action": "call", "source": "agent"},
        {"type": "action", "seat": 1, "street": "preflop", "action": "check", "source": "agent"},
        {"type": "settled", "stacks": [1000, 1000], "hole_cards": {}},
    ]}


def test_generator_rejects_fast_session_metadata():
    from gateway.transcript import check

    record = clean_record()
    check([record], required_sources={"agent"}, session={"fast": False, "seconds": 0.25})
    for meta in ({"fast": True, "seconds": 0.25}, {"seconds": 0.25}, {"fast": 0}):
        with pytest.raises(RuntimeError, match="fixed-cadence"):
            check([record], required_sources={"agent"}, session=meta)


@pytest.mark.parametrize("encode", [
    bytes.hex,
    lambda raw: raw.hex().upper(),
    lambda raw: base64.b64encode(raw).decode(),
    lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip("="),
])
@pytest.mark.parametrize("secret", ["seed", "salt"])
def test_generator_rejects_seed_or_salt_before_settlement(encode, secret):
    from gateway.transcript import check

    seed, salt = bytes(range(32)), bytes(range(100, 116))
    leaked = encode(seed if secret == "seed" else salt)
    reveals = [(seed, salt)]
    check([clean_record()], required_sources={"agent"}, reveals=reveals,
          observations={1: [json.dumps({"rng_commitment": "00" * 32})]})

    record = clean_record()
    record["history"][1]["note"] = leaked
    with pytest.raises(RuntimeError, match="seed or salt leaked before settlement"):
        check([record], required_sources={"agent"}, reveals=reveals)

    with pytest.raises(RuntimeError, match="seed or salt leaked in a hand 1 observation"):
        check([clean_record()], required_sources={"agent"}, reveals=reveals,
              observations={1: [json.dumps({"history": [{"x": leaked}]})]})

    # Commit-reveal may publish the seed at settlement; only earlier values count.
    record = clean_record()
    record["history"][-1]["seed"] = leaked
    check([record], required_sources={"agent"}, reveals=reveals)

    with pytest.raises(RuntimeError, match="one seed/salt reveal per recorded hand"):
        check([clean_record()], required_sources={"agent"}, reveals=[])
