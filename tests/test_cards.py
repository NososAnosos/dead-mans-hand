"""Unit tests for the 7-card evaluator."""

from engine.cards import CAT_HIGH, CANONICAL_DECK, best_five, evaluate5, evaluate7


def test_canonical_deck_size_and_order():
    assert len(CANONICAL_DECK) == 52
    assert len(set(CANONICAL_DECK)) == 52
    assert CANONICAL_DECK[0] == "2s"
    assert CANONICAL_DECK[12] == "As"
    assert CANONICAL_DECK[13] == "2h"
    assert CANONICAL_DECK[-1] == "Ac"


def test_straight_flush_beats_quads():
    sf = evaluate7(["As", "Ks", "Qs", "Js", "Ts", "2d", "3c"])
    quads = evaluate7(["Ah", "Ad", "Ac", "As", "Kh", "Kd", "2c"])
    assert sf > quads


def test_quads_beats_full_house():
    quads = evaluate7(["9s", "9h", "9d", "9c", "As", "2h", "3d"])
    boat = evaluate7(["8s", "8h", "8d", "7c", "7s", "As", "Kh"])
    assert quads > boat


def test_full_house_beats_flush():
    boat = evaluate7(["Qs", "Qh", "Qd", "2c", "2s", "3h", "4d"])
    flush = evaluate7(["As", "Ks", "9s", "5s", "3s", "2h", "2d"])
    assert boat > flush


def test_flush_beats_straight():
    flush = evaluate7(["Ah", "Jh", "9h", "5h", "3h", "2c", "2d"])
    straight = evaluate7(["9s", "8h", "7d", "6c", "5s", "2h", "2d"])
    assert flush > straight


def test_straight_beats_trips():
    straight = evaluate7(["9s", "8h", "7d", "6c", "5s", "2h", "3d"])
    trips = evaluate7(["As", "Ah", "Ad", "Kc", "Qs", "2h", "3d"])
    assert straight > trips


def test_wheel_straight():
    wheel = evaluate7(["As", "2h", "3d", "4c", "5s", "Kd", "Qc"])
    # Steel wheel / A-5 high is 5; broadway beats it.
    broadway = evaluate7(["As", "Kh", "Qd", "Jc", "Ts", "2d", "3c"])
    assert broadway > wheel
    # Wheel beats trips.
    trips = evaluate7(["Ks", "Kh", "Kd", "9c", "8s", "2h", "3d"])
    assert wheel > trips
    # Wheel key category is straight.
    assert wheel[0] == evaluate5(["As", "2h", "3d", "4c", "5s"])[0]


def test_wheel_straight_flush():
    wsf = evaluate7(["As", "2s", "3s", "4s", "5s", "Kh", "Qd"])
    plain_sf = evaluate7(["9h", "8h", "7h", "6h", "5h", "2c", "3d"])
    assert plain_sf > wsf


def test_two_pair_tiebreaker():
    a = evaluate7(["As", "Ah", "Kd", "Kc", "2s", "3h", "4d"])
    b = evaluate7(["As", "Ah", "Qd", "Qc", "2s", "3h", "4d"])
    assert a > b
    c = evaluate7(["As", "Ah", "Kd", "Kc", "5s", "3h", "4d"])
    d = evaluate7(["As", "Ah", "Kd", "Kc", "2s", "3h", "4d"])
    assert c > d


def test_pair_kicker_tiebreaker():
    a = evaluate7(["As", "Ah", "Kd", "Qc", "9s", "2h", "3d"])
    b = evaluate7(["As", "Ah", "Kd", "Qc", "8s", "2h", "3d"])
    assert a > b


def test_split_pot_equality():
    # Same board both play top pair same kickers via different suits.
    board = ["As", "Kd", "7c", "2h", "3d"]
    h1 = evaluate7(board + ["Ah", "9s"])
    h2 = evaluate7(board + ["Ac", "9d"])
    assert h1 == h2


def test_best_five_matches_evaluate7():
    cards = ["As", "Ks", "Qs", "Js", "Ts", "2d", "3c"]
    five = best_five(cards)
    assert len(five) == 5
    assert evaluate5(five) == evaluate7(cards)


def test_high_card_ordering():
    a = evaluate7(["As", "Kh", "9d", "8c", "6s", "3h", "2d"])
    b = evaluate7(["As", "Qh", "9d", "8c", "6s", "3h", "2d"])
    assert a[0] == CAT_HIGH
    assert b[0] == CAT_HIGH
    assert a > b
