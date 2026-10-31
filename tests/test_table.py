"""Dead-button table procedure tests."""

from engine.table import Table


def test_seat_unseat_and_active():
    t = Table(max_seats=6)
    assert t.seat("a") == 0
    assert t.seat("b") == 1
    assert t.seat("c") == 2
    assert t.active_players() == [0, 1, 2]
    t.unseat("b")
    assert t.active_players() == [0, 2]
    assert t.seat("d") == 1


def test_first_setup_three_plus_button_lowest():
    t = Table(6)
    t.seat("a")
    t.seat("b")
    t.seat("c")
    btn, sb, bb = t.next_setup()
    assert (btn, sb, bb) == (0, 1, 2)


def test_dead_button_advances_onto_empty_seat():
    t = Table(6)
    t.seat("a")  # 0
    t.seat("b")  # 1
    t.seat("c")  # 2
    t.next_setup()  # button ring 0
    t.unseat("a")
    t.seat("d")  # re-fills seat 0
    # prev button ring 0 -> advance to 1; SB=2, BB=0
    btn, sb, bb = t.next_setup()
    assert btn == 1
    assert sb == 2
    assert bb == 0


def test_heads_up_button_alternation_against_previous_bb():
    t = Table(6)
    t.seat("a")
    t.seat("b")
    b1, s1, bb1 = t.next_setup()
    assert b1 == 0 and s1 == 0 and bb1 == 1
    assert t.seats[bb1] == "b"
    b2, s2, bb2 = t.next_setup()
    # Previous BB (b) becomes button/SB; a posts BB.
    assert b2 == 1 and s2 == 1 and bb2 == 0
    b3, s3, bb3 = t.next_setup()
    assert b3 == 0 and s3 == 0 and bb3 == 1


def test_three_to_two_sb_leaves():
    # a=0 btn, b=1 sb, c=2 bb. SB (b) leaves. Remaining a,c.
    # Previous BB was c -> c becomes button/SB; a is BB.
    t = Table(6)
    t.seat("a")
    t.seat("b")
    t.seat("c")
    btn, sb, bb = t.next_setup()
    assert (btn, sb, bb) == (0, 1, 2)
    assert t.seats[bb] == "c"
    t.unseat("b")
    btn2, sb2, bb2 = t.next_setup()
    assert t.seats[btn2] == "c"
    assert sb2 == btn2
    assert t.seats[bb2] == "a"
    # Next: previous BB was a -> a becomes button; c is BB. No double BB.
    btn3, sb3, bb3 = t.next_setup()
    assert t.seats[btn3] == "a"
    assert t.seats[bb3] == "c"
    assert t.seats[bb2] != t.seats[bb3]


def test_three_to_two_button_leaves():
    # a btn, b sb, c bb. Button (a) leaves. Remaining b,c.
    # Previous BB c becomes button/SB; b is BB.
    t = Table(6)
    t.seat("a")
    t.seat("b")
    t.seat("c")
    t.next_setup()
    t.unseat("a")
    btn, sb, bb = t.next_setup()
    assert t.seats[btn] == "c"
    assert sb == btn
    assert t.seats[bb] == "b"
    # No one pays BB twice: next BB should be c.
    btn2, sb2, bb2 = t.next_setup()
    assert t.seats[bb2] == "c"
    assert t.seats[btn2] == "b"


def test_two_to_three_no_double_bb():
    t = Table(6)
    t.seat("a")
    t.seat("b")
    t.next_setup()  # a BTN, b BB
    t.seat("c")
    # Now 3 players: dead-button advances one ring seat from prev button 0 -> 1.
    # button=1 (b), SB=2 (c), BB=0 (a). Previous BB was b; not BB again.
    _btn, _sb, bb = t.next_setup()
    assert t.seats[bb] != "b"
