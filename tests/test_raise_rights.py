"""Short all-in reopen / cumulative reopen / raise rights."""

from engine.actions import AllIn, Call, Check, Fold, RaiseTo
from engine.engine import Hand, HandConfig


def _hand(n, stacks, button=0, sb=5, bb=10, seed=b"\x10" * 32):
    ids = [f"p{i}" for i in range(n)]
    return Hand(
        HandConfig(
            player_ids=ids,
            stacks=list(stacks),
            button=button,
            small_blind=sb,
            big_blind=bb,
        ),
        seed=seed,
    )


def test_short_all_in_does_not_reopen_for_acted_players():
    # 3 players. BB=10. UTG opens to 30 (full raise). SB short all-in for 40
    # (only +10 over 30, less than min raise to 50). BB has already... wait BB
    # hasn't acted. Need: player who already acted should not regain raise rights.
    #
    # Flow: UTG (0) raises to 30. SB (1) calls 30. BB (2) raises to 50.
    # UTG short all-in for 55 (only +5). SB already acted at 30; faced +25 from
    # BB's raise to 50 so SB can face BB; after UTG short to 55, SB's
    # bet_at_last=30, current=55, faced=25, last_full was 20 (50-30). 25>=20 so
    # that WOULD reopen. Need a clearer case.
    #
    # Classic: A bets 100. B calls. C short all-in 150 when min raise is 200.
    # A should NOT be able to raise (only call/fold). B same.
    h = _hand(3, (1000, 1000, 160), button=0, bb=10)
    # seats: btn=0, sb=1, bb=2. Actor UTG=0.
    h.apply(RaiseTo(100))  # UTG opens to 100; increment 90? prev current=10,
    # increment = 90 >= 10, last_full=90, min next = 190.
    # Actually opening from bring-in 10 to 100 is raise by 90.
    assert h.actor == 1
    h.apply(Call())  # SB calls 100
    assert h.actor == 2
    # BB short all-in for 160 (theoretical min 190; clamped min == max == 160)
    legal = h.legal_actions()
    assert legal.max_raise_to == 160
    assert legal.min_raise_to == 160
    assert legal.can_raise is True
    h.apply(AllIn())
    assert h._current_bet == 160
    # Back to UTG who already acted: should NOT have raise rights.
    assert h.actor == 0
    legal = h.legal_actions()
    assert legal.can_raise is False
    assert legal.call_amount == 60  # 160-100
    h.apply(Call())
    # SB also no raise rights
    assert h.actor == 1
    legal = h.legal_actions()
    assert legal.can_raise is False
    h.apply(Call())


def test_cumulative_short_all_ins_reopen():
    # A opens to 50. B short all-in 70. C short all-in 90. Min full raise from
    # 50 was to 90 (increment 40, since last_full starts at 10... wait).
    # Preflop current=10, last_full=10. A raises to 50: increment 40, last_full=40.
    # min_raise_to = 90. B all-in 70: short. C all-in 90: increment from 70 is 20,
    # still short vs last_full 40; but A faced: current 90 - bet_at_last 50 = 40
    # >= 40, so A regains raise rights (cumulative).
    h = _hand(3, (1000, 70, 90), button=0, bb=10, seed=b"\x11" * 32)
    h.apply(RaiseTo(50))  # UTG
    assert h.actor == 1
    h.apply(AllIn())  # SB to 70 short
    assert h.actor == 2
    h.apply(AllIn())  # BB to 90 short vs min 90? 90-50=40, min was 90 so
    # all-in to 90 equals min_raise_to exactly -> FULL raise actually!
    # Adjust stacks so second short stays below min.
    # After raise to 50, min=90. First short to 70. Second short to 85 (<90).
    h = _hand(3, (1000, 70, 85), button=0, bb=10, seed=b"\x12" * 32)
    h.apply(RaiseTo(50))
    h.apply(AllIn())  # 70
    h.apply(AllIn())  # 85
    assert h._current_bet == 85
    assert h._last_full_raise_increment == 40
    assert h.actor == 0
    legal = h.legal_actions()
    # faced = 85 - 50 = 35 < 40: should NOT reopen yet
    assert legal.can_raise is False

    # Stronger cumulative case: two shorts that sum to full increment.
    # Open to 50 (inc 40). Short to 70 (+20). Short to 90 (+20). faced from 50
    # = 40 >= 40 -> reopen.
    h = _hand(3, (1000, 70, 90), button=0, bb=10, seed=b"\x13" * 32)
    h.apply(RaiseTo(50))
    h.apply(AllIn())
    # BB all-in 90: increment from current 70 is 20 < 40, short; current=90.
    h.apply(AllIn())
    assert h._current_bet == 90
    assert h._last_full_raise_increment == 40
    assert h.actor == 0
    legal = h.legal_actions()
    assert legal.can_raise is True


def test_unacted_player_keeps_raise_rights_after_short_all_in():
    # UTG raises to 40 (inc 30 over BB 10). SB short all-in to 50.
    # BB has not acted: keeps raise rights. Min raise = current 50 + last full 30 = 80.
    h = _hand(3, (1000, 50, 1000), button=0, bb=10, seed=b"\x14" * 32)
    h.apply(RaiseTo(40))
    h.apply(AllIn())  # SB short; does not update last_full_raise_increment
    assert h.actor == 2
    legal = h.legal_actions()
    assert legal.can_raise is True
    assert legal.min_raise_to == 80


def test_short_of_a_call_is_legal_all_in():
    h = _hand(2, (1000, 25), button=0, bb=10, seed=b"\x15" * 32)
    # Button/SB raises to 100; BB only has 25 total (posted 10, 15 behind).
    h.apply(RaiseTo(100))
    assert h.actor == 1
    legal = h.legal_actions()
    assert legal.can_raise is False
    assert legal.call_amount == 15  # all remaining
    assert legal.can_all_in is True
    h.apply(AllIn())
    assert h.is_complete or h.street in ("flop", "turn", "river", "complete")
    # Hand should proceed to runout/showdown.
    while not h.is_complete and h.actor is not None:
        h.apply(Check() if h.legal_actions().can_check else Call())
    assert h.is_complete
    assert h.contributions[1] == 25
