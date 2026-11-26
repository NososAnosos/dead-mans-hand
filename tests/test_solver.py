"""Calibration ladder gates: Kuhn and Leduc under tabular CFR+.

The strict exit-criterion run (more iterations, tighter epsilon) is committed
as docs/fixtures/solver-calibration.json; regenerate with
scripts/calibrate_solver.py. These tests keep the ladder honest on every run.
"""

import json
from pathlib import Path

import pytest

from solver.games import Kuhn, Leduc
from solver.tree import Compiled, cfr_plus, exploitability, nash_conv, policy_value

EVIDENCE = Path(__file__).parent.parent / "docs" / "fixtures" / "solver-calibration.json"


def uniform(compiled):
    rows = []
    for nodes in compiled.infoset_nodes:
        n = len(compiled.children[nodes[0]])
        rows.append([1 / n] * n)
    return rows


def test_kuhn_cfr_plus_converges_to_the_exact_game_value():
    game = Compiled(Kuhn())
    assert len(game.infoset_nodes) == 12
    strategy = cfr_plus(game, 10000)
    assert policy_value(game, strategy) == pytest.approx(-1 / 18, abs=1e-3)
    assert exploitability(game, strategy) < 5e-3


def test_leduc_cfr_plus_value_and_exploitability_regression():
    game = Compiled(Leduc())
    assert len(game.infoset_nodes) == 936
    strategy = cfr_plus(game, 500)
    assert -0.090 < policy_value(game, strategy) < -0.083  # literature: about -0.0856
    assert exploitability(game, strategy) < 0.07


def test_uniform_policy_nashconv_matches_openspiel_exactly():
    pyspiel = pytest.importorskip("pyspiel")
    from open_spiel.python import policy as policy_mod
    from open_spiel.python.algorithms import exploitability as ospiel_exploitability

    for name, ours in (("kuhn_poker", Compiled(Kuhn())), ("leduc_poker", Compiled(Leduc()))):
        game = pyspiel.load_game(name)
        theirs = ospiel_exploitability.nash_conv(game, policy_mod.UniformRandomPolicy(game))
        assert nash_conv(ours, uniform(ours)) == pytest.approx(theirs, abs=1e-12)


def test_committed_calibration_evidence_meets_the_stated_epsilon():
    evidence = json.loads(EVIDENCE.read_text())
    kuhn = evidence["kuhn"]
    assert kuhn["exploitability"] < kuhn["epsilon"] <= 1e-3
    assert kuhn["game_value"] == pytest.approx(-1 / 18, abs=1e-3)
    leduc = evidence["leduc"]
    assert leduc["exploitability"] < leduc["regression_gate"]
    assert -0.090 < leduc["game_value"] < -0.083
    assert evidence["cross_check"]["kuhn_nashconv_delta"] < 1e-12
    assert evidence["cross_check"]["leduc_nashconv_delta"] < 1e-12
