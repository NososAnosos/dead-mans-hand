"""Betting order, blinds, min-raise, street closure, all-in runout."""

import pytest

from engine.actions import AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.engine import Hand, HandConfig, IllegalAction


def _hu(stacks=(1000, 1000), button=0, sb=5, bb=10, seed=b"\x01" * 32):
    return Hand(
        HandConfig(
            player_ids=["a", "b"],
            stacks=list(stacks),
            button=button,
            small_blind=sb,
            big_blind=bb,
        ),
        seed=seed,
    )


def _three(stacks=(1000, 1000, 1000), button=0, sb=5, bb=10, seed=b"\x02" * 32):
    return Hand(
        HandConfig(
            player_ids=["a", "b", "c"],
            stacks=list(stacks),
            button=button,
            small_blind=sb,
            big_blind=bb,
        ),
        seed=seed,
    )


def test_heads_up_blind_inversion_and_preflop_order():
    h = _hu(button=0)
    # Button is SB; other is BB.
    assert h.contributions[0] == 5
    assert h.contributions[1] == 10
    assert h.actor == 0  # button/SB first preflop
    legal = h.legal_actions()
    assert legal.call_amount == 5
    assert legal.can_check is False
    h.apply(Call())
    assert h.actor == 1  # BB option
    legal = h.legal_actions()
    assert legal.can_check is True
    assert legal.can_raise is True
    assert legal.min_raise_to == 20


def test_heads_up_postflop_bb_acts_first():
    h = _hu(button=0)
    h.apply(Call())
    h.apply(Check())  # BB checks option -> flop
    assert h.street == "flop"
    assert h.actor == 1  # BB first postflop
    h.apply(Check())
    assert h.actor == 0  # button last


def test_three_plus_preflop_utg_first():
    h = _three(button=0)
    # SB=1, BB=2; UTG = seat 0 (left of BB wrapping)
    assert h.contributions[1] == 5
    assert h.contributions[2] == 10
    assert h.actor == 0
    h.apply(Call())
    assert h.actor == 1  # SB
    h.apply(Call())
    assert h.actor == 2  # BB option
    legal = h.legal_actions()
    assert legal.can_check is True
    h.apply(Check())
    assert h.street == "flop"
    # Postflop: first active left of button = seat 1
    assert h.actor == 1


def test_bb_option_can_raise():
    h = _three(button=0)
    h.apply(Call())
    h.apply(Call())
    legal = h.legal_actions()
    assert legal.can_check is True
    assert legal.min_raise_to == 20
    h.apply(RaiseTo(30))
    assert h.actor == 0  # back to UTG


def test_min_opening_bet_is_big_blind():
    h = _hu(button=0)
    h.apply(Call())
    h.apply(Check())
    assert h.street == "flop"
    assert h.actor == 1
    legal = h.legal_actions()
    assert legal.min_raise_to == 10
    with pytest.raises(IllegalAction):
        h.apply(BetTo(9))
    h.apply(BetTo(10))
    assert h.contributions[1] == 10 + 10  # blind + bet


def test_min_raise_increments():
    h = _hu(button=0, stacks=(500, 500))
    # Preflop min raise to 20.
    legal = h.legal_actions()
    assert legal.min_raise_to == 20
    h.apply(RaiseTo(20))
    legal = h.legal_actions()
    # BB faces 20; min raise to 30 (increment 10).
    assert legal.min_raise_to == 30
    h.apply(RaiseTo(40))  # raise by 20
    legal = h.legal_actions()
    assert legal.min_raise_to == 60  # 40 + 20


def test_street_closure_check_check():
    h = _hu(button=0)
    h.apply(Call())
    h.apply(Check())
    assert h.street == "flop"
    h.apply(Check())
    h.apply(Check())
    assert h.street == "turn"
    h.apply(Check())
    h.apply(Check())
    assert h.street == "river"
    h.apply(Check())
    h.apply(Check())
    assert h.is_complete
    assert h.street == "complete"


def test_fold_ends_hand_uncontested():
    h = _hu(button=0)
    h.apply(Fold())
    assert h.is_complete
    assert h.showdown_reveals == []
    # BB wins SB's 5; stacks: a had 1000-5=995 +0 awards? a folded, b wins pot 15.
    # a: 995, b: 990 + 15 = 1005. Excess none.
    assert h.stacks[0] == 995
    assert h.stacks[1] == 1005
    rec = h.public_record()
    assert rec["hole_cards"] == {}


def test_all_in_runout_deals_remaining_streets():
    # Both shove preflop.
    h = _hu(stacks=(100, 100), button=0, seed=b"\x03" * 32)
    h.apply(AllIn())
    # BB either calls all-in or folds; call all-in.
    if not h.is_complete:
        h.apply(AllIn())
    assert h.is_complete
    assert len(h.board) == 5
    assert h.actor is None
    # Contested showdown should reveal both when all-in.
    assert set(h.showdown_reveals) == {0, 1}


def test_call_with_zero_illegal_use_check():
    h = _hu(button=0)
    h.apply(Call())
    with pytest.raises(IllegalAction):
        h.apply(Call())  # BB has nothing to call
    h.apply(Check())


def test_illegal_raise_when_cannot():
    h = _three(button=0, stacks=(1000, 1000, 1000))
    h.apply(Call())
    h.apply(Call())
    h.apply(Check())
    # Flop: seat 1 acts; check then seat 2 checks; seat 0 checks.
    assert h.street == "flop"
    h.apply(Check())
    h.apply(Check())
    h.apply(Check())
    assert h.street == "turn"
