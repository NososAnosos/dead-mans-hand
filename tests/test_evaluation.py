"""Phase 6 evaluation harness tests: duplicate mirroring, AIVAT, Nash averaging, LBR."""

import json
from pathlib import Path

from evaluation.harness import (
    build_default_pool,
    compute_elo_ratings,
    compute_nash_averaging,
    generate_deal_seeds,
    run_duplicate_match,
    run_evaluation,
    run_lbr_audit,
)

ROOT = Path(__file__).resolve().parent.parent


def test_generate_deal_seeds_is_deterministic():
    s1, d1 = generate_deal_seeds(10, seed=42)
    s2, d2 = generate_deal_seeds(10, seed=42)
    assert s1 == s2 and d1 == d2
    assert len(s1) == 10 and all(len(x) == 16 for x in s1)


def test_duplicate_match_is_antisymmetric_and_logs_aivat_for_blueprint():
    pool = {a.agent_id: a for a in build_default_pool()}
    seeds, _ = generate_deal_seeds(12, seed=99)
    res_ab = run_duplicate_match(pool["house"], pool["guest"], seeds, rng_seed=7)
    res_ba = run_duplicate_match(pool["guest"], pool["house"], seeds, rng_seed=7)
    assert abs(res_ab["raw"]["mean_mbb_hand"] + res_ba["raw"]["mean_mbb_hand"]) < 1e-6
    assert res_ab["hands_played"] == 24

    bp_res = run_duplicate_match(pool["blueprint"], pool["guest"], seeds, rng_seed=11)
    assert bp_res["aivat"]["available"] is True
    assert bp_res["aivat"]["folds"] == 5


def test_nash_averaging_is_clone_invariant_and_valid_equilibrium():
    # Rock-paper-scissors + a dominated strategy
    agents = ["R", "P", "S", "dom"]
    matrix = [
        [0.0, -100.0, 100.0, 50.0],
        [100.0, 0.0, -100.0, 50.0],
        [-100.0, 100.0, 0.0, 50.0],
        [-50.0, -50.0, -50.0, 0.0],
    ]
    w, scores = compute_nash_averaging(agents, matrix, iterations=6000)
    assert abs(sum(w.values()) - 1.0) < 1e-3
    assert w["dom"] == 0.0
    for k in ("R", "P", "S"):
        assert 0.28 <= w[k] <= 0.38
        assert abs(scores[k]) < 5.0
    assert scores["dom"] < -40.0

    # Adding a clone of R must not change the Nash-average score of dom or R
    agents_clone = ["R", "R_clone", "P", "S", "dom"]
    matrix_clone = [
        [0.0, 0.0, -100.0, 100.0, 50.0],
        [0.0, 0.0, -100.0, 100.0, 50.0],
        [100.0, 100.0, 0.0, -100.0, 50.0],
        [-100.0, -100.0, 100.0, 0.0, 50.0],
        [-50.0, -50.0, -50.0, -50.0, 0.0],
    ]
    _, scores_clone = compute_nash_averaging(agents_clone, matrix_clone, iterations=6000)
    assert abs(scores_clone["dom"] - scores["dom"]) < 5.0

    elo = compute_elo_ratings(agents, matrix)
    assert elo["R"] > elo["dom"]


def test_lbr_audit_uses_off_tree_sizes_and_reports_lower_bound():
    pool = {a.agent_id: a for a in build_default_pool()}
    seeds, _ = generate_deal_seeds(8, seed=123)
    audit = run_lbr_audit(pool["guest"], seeds, rng_seed=77)
    assert audit["defender"] == "guest"
    assert audit["hands_played"] == 16
    assert 0.5 in audit["off_tree_pot_fractions"] and 1.5 in audit["off_tree_pot_fractions"]
    assert "lower bound" in audit["note"].lower()


def test_mini_run_evaluation_produces_valid_report_and_ratings():
    report, ratings = run_evaluation(n_deals=10, lbr_deals=6, seed=7)
    assert report["schema"] == "dmh.eval-report/1"
    assert ratings["schema"] == "dmh.ratings/1"
    assert ratings["status"] == "published"
    assert len(ratings["entries"]) == 4
    assert ratings["headline_matchup"]["agent_a"] == "blueprint"
    assert ratings["headline_matchup"]["agent_b"] == "guest"


def test_committed_phase6_artifacts_exist_and_match():
    report_path = ROOT / "docs" / "fixtures" / "phase-6-eval-report.json"
    ratings_path = ROOT / "spectator" / "ratings.json"
    assert report_path.exists() and ratings_path.exists()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    ratings = json.loads(ratings_path.read_text(encoding="utf-8"))
    assert report["schema"] == "dmh.eval-report/1"
    assert ratings["schema"] == "dmh.ratings/1" and ratings["status"] == "published"
    assert len(ratings["entries"]) == len(report["agents"])
