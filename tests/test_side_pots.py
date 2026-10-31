"""Side pots, uncalled excess, odd chip, dead money."""

from engine.actions import AllIn, Call, Check, Fold, RaiseTo
from engine.cards import CANONICAL_DECK
from engine.engine import Hand, HandConfig


def _deck_with(prefix: list[str]) -> list[str]:
    """Build a 52-card deck starting with prefix; rest fill from canonical."""
    used = set(prefix)
    rest = [c for c in CANONICAL_DECK if c not in used]
    return prefix + rest


def test_uncalled_excess_returned_before_pots():
    # HU: button SB shoves 200; BB has 1000 and just calls? If BB folds excess
    # returns. Better: SB bets 200, BB folds -> SB gets 10 BB blind back as
    # uncalled plus wins SB's? 
    # SB posts 5, raises to 200. BB folds. Uncalled excess = 200 - 10 = 190
    # returned to SB. Pot = 5+10=15? Contributions after return: SB 10, BB 10.
    # SB wins 20.
    h = Hand(
        HandConfig(["a", "b"], [1000, 1000], button=0, small_blind=5, big_blind=10),
        seed=b"\x20" * 32,
    )
    h.apply(RaiseTo(200))
    h.apply(Fold())
    assert h.is_complete
    assert h.returned_excess.get(0, 0) == 190
    assert h.stacks[0] == 1000 - 10 + 20  # net +10 (won BB)
    assert h.stacks[1] == 990


def test_multi_way_side_pots_by_levels():
    # 3 players. Stacks 50, 100, 300. All in preflop.
    # button=0, SB=1 (100), BB=2 (300), UTG=0 (50).
    # Deal fixed cards so winners are known.
    # Holes SB-first: seat1,2,0,1,2,0
    # seat0 (UTG): Ah Ac
    # seat1 (SB): Kh Kd
    # seat2 (BB): 2c 3c
    # Board: Qs 9d 8c 4h 7s (AA > KK > Q-high; not a board straight)
    prefix = [
        "Kh",
        "2c",
        "Ah",
        "Kd",
        "3c",
        "Ac",  # holes
        "Qs",
        "9d",
        "8c",
        "4h",
        "7s",  # board: AA > KK > Q-high
    ]
    deck = _deck_with(prefix)
    h = Hand(
        HandConfig(["u", "s", "b"], [50, 100, 300], 0, 5, 10),
        deck=deck,
        seed=b"\x21" * 32,
    )
    # UTG all-in 50, SB all-in 100, BB calls 100 (or all-in).
    h.apply(AllIn())  # 0 -> 50
    h.apply(AllIn())  # 1 -> 100
    h.apply(Call())  # 2 calls 100 (street to 100); may need raise/call
    # After SB all-in to 100, BB faces call. Call() should work.
    if not h.is_complete and h.actor is not None:
        la = h.legal_actions()
        if la.can_check:
            h.apply(Check())
        elif la.call_amount > 0:
            h.apply(Call())
        else:
            h.apply(AllIn())
    assert h.is_complete
    # Levels after uncalled: contribs 50, 100, 100. No excess.
    # Main pot 150 eligible all three; seat0 wins with AA.
    # Side pot 100 eligible 1,2; seat1 wins with KK.
    assert h.awards[0] == 150
    assert h.awards[1] == 100
    assert 2 not in h.awards or h.awards.get(2, 0) == 0
    # Stacks: 0: 0+150=150; 1: 0+100=100; 2: 200+0=200
    assert h.stacks[0] == 150
    assert h.stacks[1] == 100
    assert h.stacks[2] == 200


def test_odd_chip_to_left_of_button():
    # 3-way: UTG calls, SB folds (5 dead), BB checks; check down.
    # Board broadway — seat0 and seat2 both play the board and tie.
    # Pot 25 (10+5+10); odd chip to first winner left of button = seat2.
    # Deal order SB=1, BB=2, UTG=0, then repeat.
    prefix = [
        "2c",
        "3c",
        "2d",
        "3d",
        "2h",
        "3h",  # holes
        "As",
        "Kh",
        "Qd",
        "Jc",
        "Ts",  # board
    ]
    deck = _deck_with(prefix)
    h = Hand(
        HandConfig(["u", "s", "b"], [1000, 1000, 1000], 0, 5, 10),
        deck=deck,
        seed=b"\x22" * 32,
    )
    h.apply(Call())  # seat0 UTG
    h.apply(Fold())  # seat1 SB; 5 is dead money
    h.apply(Check())  # seat2 BB
    # Postflop first actor is seat2; both live players check down.
    while not h.is_complete:
        if h.actor is None:
            break
        h.apply(Check())
    assert h.is_complete
    assert h.awards[2] == 13
    assert h.awards[0] == 12


def test_folded_players_chips_are_dead_money():
    # 3-way: UTG raises, SB folds (blinds die), BB calls, showdown.
    prefix = [
        "Kh",
        "2c",
        "Ah",
        "Kd",
        "3c",
        "Ac",
        "Qs",
        "9d",
        "8c",
        "4h",
        "7s",
    ]
    deck = _deck_with(prefix)
    h = Hand(
        HandConfig(["u", "s", "b"], [1000, 1000, 1000], 0, 5, 10),
        deck=deck,
        seed=b"\x23" * 32,
    )
    h.apply(RaiseTo(50))
    h.apply(Fold())  # SB folds; 5 is dead
    h.apply(Call())
    # Check down
    while not h.is_complete:
        if h.actor is None:
            break
        la = h.legal_actions()
        if la.can_check:
            h.apply(Check())
        else:
            h.apply(Call())
    assert h.is_complete
    # Seat 0 has AA wins pot including SB's 5.
    total_awards = sum(h.awards.values())
    assert total_awards == 50 + 50 + 5  # both put 50, SB 5
    assert h.awards[0] == total_awards
    assert 1 not in h.awards


def test_folded_players_win_nothing():
    h = Hand(
        HandConfig(["a", "b", "c"], [500, 500, 500], 0, 5, 10),
        seed=b"\x24" * 32,
    )
    h.apply(Fold())  # UTG
    h.apply(Fold())  # SB
    assert h.is_complete
    assert h.awards.get(1, 0) == 0
    assert h.awards.get(0, 0) == 0
    assert h.awards[2] > 0
