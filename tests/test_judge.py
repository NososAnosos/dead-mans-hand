"""Tests for the objective poker judge (All-In EV, math blunders, and fixed gauntlet)."""

from engine.actions import AllIn, Call, Fold
from engine.engine import Hand, HandConfig
from gateway.session import Session
from scripts.judge_gauntlet import run_gauntlet
from solver.judge import all_in_equity, all_in_ev_deltas, judge_decision


def test_all_in_equity_exact_turn_and_deterministic_preflop():
    # Turn board with 9 outs to a flush (only the 9 clubs win) vs top pair: exact 9/44.
    board = ["2c", "7c", "Kh", "9d"]
    eq = all_in_equity({0: ["4c", "3c"], 1: ["Ks", "Qd"]}, board)
    assert abs(eq[0] - (9 / 44)) < 1e-9
    assert abs((eq[0] + eq[1]) - 1.0) < 1e-9

    # Preflop AA vs KK is deterministic and around ~82%.
    aa_kk_1 = all_in_equity({0: ["As", "Ah"], 1: ["Ks", "Kh"]}, [], samples=400)
    aa_kk_2 = all_in_equity({0: ["As", "Ah"], 1: ["Ks", "Kh"]}, [], samples=400)
    assert aa_kk_1 == aa_kk_2
    assert 0.76 <= aa_kk_1[0] <= 0.88


def test_all_in_ev_deltas_separates_luck_from_ev_zero_sum():
    # Seat 0 has AA, Seat 1 has KK; KK spikes a King on the river.
    fixed = ["As", "Ks", "Ah", "Kh", "2c", "7d", "9h", "4s", "Kd"]
    deck = fixed + [
        f"{r}{s}" for s in "shdc" for r in "23456789TJQKA" if f"{r}{s}" not in set(fixed)
    ]
    hand = Hand(HandConfig(["0", "1"], [1000, 1000], button=0, small_blind=5, big_blind=10), deck=deck)
    hand.apply(AllIn())
    hand.apply(Call())
    assert hand.is_complete

    res = all_in_ev_deltas(hand, board_at_all_in=[])
    assert res["actual"][0] == -1000.0
    assert res["actual"][1] == 1000.0
    assert res["ev"][0] > 500.0
    assert res["ev"][1] < -500.0
    assert abs(sum(res["ev"].values())) < 1e-6
    assert res["luck"][0] < -1500.0

    # Fold-out with returned excess: contributions already exclude returned_excess.
    fold_hand = Hand(HandConfig(["0", "1"], [1000, 1000], button=0, small_blind=5, big_blind=10), deck=deck)
    fold_hand.apply(AllIn())
    fold_hand.apply(Fold())
    fold_res = all_in_ev_deltas(fold_hand)
    assert fold_hand.returned_excess == {0: 990}
    assert fold_res["actual"] == {0: 10.0, 1: -10.0}
    assert fold_res["ev"] == {0: 10.0, 1: -10.0}
    assert fold_res["luck"] == {0: 0.0, 1: 0.0}


def test_judge_decision_flags_objective_math_blunders():
    base_obs = {
        "hand_id": 1,
        "turn": 0,
        "seat": 0,
        "street": "river",
        "hole_cards": ["7h", "2c"],
        "board": ["As", "Kd", "Qs", "Jc", "9d"],
        "pot_total": 100,
        "stacks": [500, 500],
        "folded": [False, False],
    }

    # 1. Folding when check is free.
    obs_free = dict(base_obs, legal={"can_check": True, "call_amount": 0, "raise_to_range": [10, 500]})
    v1 = judge_decision(obs_free, {"action": "fold"})
    assert v1["blunder_type"] == "fold_when_check_free"
    assert v1["blunder_bb"] > 0

    # 2. Calling a big river bet with 7-high air (terrible pot odds).
    obs_call = dict(base_obs, legal={"can_check": False, "call_amount": 400, "raise_to_range": None})
    v2 = judge_decision(obs_call, {"action": "call"})
    assert v2["blunder_type"] == "bad_pot_odds_call"
    assert v2["blunder_bb"] > 20.0

    # 3. Folding a monster hand cheaply postflop.
    obs_fold_nuts = dict(
        base_obs,
        hole_cards=["Ah", "Ac"],
        board=["Ad", "As", "2c", "7d", "9s"],
        pot_total=200,
        legal={"can_check": False, "call_amount": 20, "raise_to_range": [40, 500]},
    )
    v3 = judge_decision(obs_fold_nuts, {"action": "fold"})
    assert v3["blunder_type"] == "fold_strong_hand_cheap"
    assert v3["blunder_bb"] > 15.0

    # 4. Checking back the nuts on the river.
    obs_check_nuts = dict(
        obs_fold_nuts,
        legal={"can_check": True, "call_amount": 0, "raise_to_range": [10, 500]},
    )
    v4 = judge_decision(obs_check_nuts, {"action": "check"})
    assert v4["blunder_type"] == "missed_nuts_river_value"
    assert v4["blunder_bb"] == 5.0

    # 5. Reasonable fold with 7-high facing a river bet is NOT a blunder.
    v5 = judge_decision(obs_call, {"action": "fold"})
    assert v5["blunder_type"] is None and v5["blunder_bb"] == 0.0


def test_run_gauntlet_separates_solid_from_blunderer_and_is_reproducible(tmp_path):
    from solver.judge import _EquityBot

    tag_bot = _EquityBot("tag", seed=99)

    def stub_chooser(obs, model, port, instructions, report=None, *, chat_context=None):
        legal = obs["legal"]
        if report is not None:
            report["outcome"] = "model"
            report["latency_ms"] = 1
        if "BLUNDER_BOT" in instructions:
            return {"action": "fold"}
        if "CALL_FISH" in instructions:
            return {"action": "check" if legal["can_check"] else "call"}
        return tag_bot(obs)

    candidates = [
        ("Solid Stub", "SOLID_STUB"),
        ("Blunder Bot", "BLUNDER_BOT"),
        ("Call Fish", "CALL_FISH"),
    ]
    r1 = run_gauntlet(candidates, deals=2, seed_base=42, out_path=tmp_path / "j1.json",
                      chooser=stub_chooser, verbose=False)
    r2 = run_gauntlet(candidates, deals=2, seed_base=42, out_path=tmp_path / "j2.json",
                      chooser=stub_chooser, verbose=False)

    by_name_1 = {e["name"]: e for e in r1["entries"]}
    by_name_2 = {e["name"]: e for e in r2["entries"]}
    assert by_name_1 == by_name_2
    assert by_name_1["Blunder Bot"]["blunder_count"] > 0
    assert by_name_1["Blunder Bot"]["blunder_bb_per_100"] > by_name_1["Solid Stub"]["blunder_bb_per_100"]
    assert by_name_1["Call Fish"]["blunder_bb_per_100"] > by_name_1["Solid Stub"]["blunder_bb_per_100"]
    assert by_name_1["Solid Stub"]["judge_rating"] > by_name_1["Call Fish"]["judge_rating"]
