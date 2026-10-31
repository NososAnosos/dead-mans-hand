"""Showdown information policy: reveals, mucks, cards speak."""

from engine.actions import AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.cards import CANONICAL_DECK
from engine.engine import Hand, HandConfig


def _deck_with(prefix: list[str]) -> list[str]:
    used = set(prefix)
    rest = [c for c in CANONICAL_DECK if c not in used]
    return prefix + rest


def test_all_in_tables_all_hands():
    prefix = [
        "Ah",
        "Kh",
        "Ad",
        "Kd",  # HU holes: SB AhAd, BB KhKd
        "2c",
        "3c",
        "4c",
        "5d",
        "7s",
    ]
    h = Hand(
        HandConfig(["a", "b"], [50, 50], 0, 5, 10),
        deck=_deck_with(prefix),
        seed=b"\x30" * 32,
    )
    h.apply(AllIn())
    h.apply(AllIn())
    assert h.is_complete
    assert set(h.showdown_reveals) == {0, 1}
    rec = h.public_record()
    assert 0 in rec["hole_cards"] and 1 in rec["hole_cards"]


def test_uncontested_winner_cards_absent():
    h = Hand(
        HandConfig(["a", "b"], [1000, 1000], 0, 5, 10),
        seed=b"\x31" * 32,
    )
    h.apply(Fold())
    assert h.is_complete
    assert h.showdown_reveals == []
    assert h.public_record()["hole_cards"] == {}


def test_checked_through_reveal_order_left_of_button():
    # Board plays for both (same straight). Both reveal (tie >=).
    prefix = [
        "2c",
        "3c",
        "2d",
        "3d",
        "As",
        "Kh",
        "Qd",
        "Jc",
        "Ts",
    ]
    h = Hand(
        HandConfig(["a", "b"], [1000, 1000], 0, 5, 10),
        deck=_deck_with(prefix),
        seed=b"\x32" * 32,
    )
    h.apply(Call())
    h.apply(Check())
    for _ in range(3):
        h.apply(Check())
        h.apply(Check())
    assert h.is_complete
    # Checked through: first left of button = seat 1 reveals first; both tie.
    assert h.showdown_reveals[0] == 1
    assert set(h.showdown_reveals) == {0, 1}


def test_last_aggressor_tables_first_beaten_mucks():
    # River: seat 0 (button) bets; seat 1 calls. Seat 0 is last aggressor.
    # Seat 0 has weak hand; seat 1 has best. Seat 0 reveals first (aggressor);
    # seat 1 beats it and reveals. (Both reveal because seat1 >=.)
    # Better muck case: aggressor has the BEST hand; later player mucks.
    # HU river: BB (1) acts first, checks. Button (0) bets. BB calls.
    # Last aggressor = 0. Seat 0 has AA (best). Seat 1 has 72o and mucks.
    # HU deal order seat0, seat1, seat0, seat1: seat0=Ah Ad, seat1=7h 2c.
    prefix = [
        "Ah",
        "7h",
        "Ad",
        "2c",
        "Ks",
        "9d",
        "5c",
        "3h",
        "8s",
    ]
    h = Hand(
        HandConfig(["a", "b"], [1000, 1000], 0, 5, 10),
        deck=_deck_with(prefix),
        seed=b"\x33" * 32,
    )
    h.apply(Call())
    h.apply(Check())
    # check flop and turn
    for _ in range(2):
        h.apply(Check())
        h.apply(Check())
    assert h.street == "river"
    assert h.actor == 1
    h.apply(Check())
    assert h.actor == 0
    h.apply(BetTo(50))
    h.apply(Call())
    assert h.is_complete
    assert h.showdown_reveals == [0]  # aggressor wins; BB mucks
    rec = h.public_record()
    assert 0 in rec["hole_cards"]
    assert 1 not in rec["hole_cards"]


def test_cards_speak_weaker_looking_best_wins():
    # Aggressor tables a hand that looks weak (low pair) but is best;
    # awards go by actual strength. (Policy still reveals aggressor.)
    prefix = [
        "Ah",
        "Kh",
        "Ad",
        "Kd",
        "2c",
        "3c",
        "4c",
        "5d",
        "9s",
    ]
    h = Hand(
        HandConfig(["a", "b"], [200, 200], 0, 5, 10),
        deck=_deck_with(prefix),
        seed=b"\x34" * 32,
    )
    # Go all-in so both table; AA wins.
    h.apply(AllIn())
    h.apply(AllIn())
    assert h.is_complete
    assert h.awards[0] > h.awards.get(1, 0)
    # AA is seat0; verified by hole cards
    assert h.hole_cards[0] == ["Ah", "Ad"]


def test_muck_absent_from_public_record_multiway():
    # 3 players check to river; seat1 bets; others call.
    # seat1 has nuts; seat2 worse mucks; seat0 worse mucks.
    # Deal SB=1, BB=2, UTG=0 order: 1,2,0,1,2,0
    # seat1: As Ah; seat2: 7c 2d; seat0: 8c 3d
    # board: Kd 9h 5s 4c 2h
    prefix = [
        "As",
        "7c",
        "8c",
        "Ah",
        "2d",
        "3d",
        "Kd",
        "9h",
        "5s",
        "4c",
        "2h",
    ]
    h = Hand(
        HandConfig(["u", "s", "b"], [1000, 1000, 1000], 0, 5, 10),
        deck=_deck_with(prefix),
        seed=b"\x35" * 32,
    )
    h.apply(Call())
    h.apply(Call())
    h.apply(Check())
    for _ in range(2):
        # flop/turn check around: actor starts at seat 1
        h.apply(Check())
        h.apply(Check())
        h.apply(Check())
    assert h.street == "river"
    assert h.actor == 1
    h.apply(BetTo(50))
    h.apply(Call())
    h.apply(Call())
    assert h.is_complete
    assert h.showdown_reveals == [1]
    rec = h.public_record()
    assert set(rec["hole_cards"].keys()) == {1}
