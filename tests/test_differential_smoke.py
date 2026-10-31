"""Smoke test: small fixed differential batch must agree with PokerKit."""

from tests.differential.run_differential import run_batch, run_evaluator


def test_differential_smoke_sixty_hands():
    summary = run_batch(hands=60, seed=42, start=0, players=[2, 3, 6])
    assert summary["hands_run"] == 60
    assert summary["agreements"] == 60
    assert summary["disagreements"] == []


def test_evaluator_smoke():
    result = run_evaluator(200, seed=7)
    assert result["comparisons"] == 200
    assert result["mismatches"] == 0
