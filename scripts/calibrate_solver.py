"""Run the Phase 4 calibration ladder and write the committed evidence JSON.

Kuhn: tabular CFR+ to a stated epsilon (the regret-code unit test).
Leduc: CFR+ to the known approximate game value with an exact best-response
exploitability regression gate. Both games are cross-checked against
OpenSpiel: the uniform-policy nash-convergence of our compiled trees must
match OpenSpiel's to 1e-12, which calibrates the tree compiler, the payoff
conventions and the best-response code against the reference implementation.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from scripts import REPO, fail

KUHN_ITERATIONS = 50_000
KUHN_EPSILON = 1e-3
LEDUC_ITERATIONS = 2_000
LEDUC_GATE = 0.04


def main(argv=None) -> None:
    from solver.games import Kuhn, Leduc
    from solver.tree import Compiled, cfr_plus, exploitability, nash_conv, policy_value

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=REPO / "docs" / "fixtures" / "solver-calibration.json")
    args = parser.parse_args(argv)

    evidence = {"schema": "dmh.solver-calibration/1", "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}

    kuhn = Compiled(Kuhn())
    strategy = cfr_plus(kuhn, KUHN_ITERATIONS)
    evidence["kuhn"] = {
        "algorithm": "tabular CFR+, linear averaging", "iterations": KUHN_ITERATIONS,
        "infosets": len(kuhn.infoset_nodes), "game_value": policy_value(kuhn, strategy),
        "exact_game_value": -1 / 18, "exploitability": exploitability(kuhn, strategy),
        "epsilon": KUHN_EPSILON,
    }
    print(f"kuhn: value {evidence['kuhn']['game_value']:.6f} (exact {-1/18:.6f}), "
          f"exploitability {evidence['kuhn']['exploitability']:.2e} (epsilon {KUHN_EPSILON})")

    leduc = Compiled(Leduc())
    strategy = cfr_plus(leduc, LEDUC_ITERATIONS)
    evidence["leduc"] = {
        "algorithm": "tabular CFR+, linear averaging", "iterations": LEDUC_ITERATIONS,
        "infosets": len(leduc.infoset_nodes), "game_value": policy_value(leduc, strategy),
        "literature_game_value": -0.0856, "exploitability": exploitability(leduc, strategy),
        "regression_gate": LEDUC_GATE,
    }
    print(f"leduc: value {evidence['leduc']['game_value']:.6f} (literature ~-0.0856), "
          f"exploitability {evidence['leduc']['exploitability']:.4f} (gate {LEDUC_GATE})")

    try:
        import pyspiel
        from open_spiel.python import policy as policy_mod
        from open_spiel.python.algorithms import exploitability as ospiel_exploitability
    except ImportError:
        fail("open-spiel is not installed; the cross-check is required for committed evidence")

    cross = {}
    for name, compiled in (("kuhn", kuhn), ("leduc", leduc)):
        game = pyspiel.load_game(f"{name}_poker")
        theirs = ospiel_exploitability.nash_conv(game, policy_mod.UniformRandomPolicy(game))
        uniform = []
        for nodes in compiled.infoset_nodes:
            n = len(compiled.children[nodes[0]])
            uniform.append([1 / n] * n)
        ours = nash_conv(compiled, uniform)
        cross[f"{name}_nashconv_ours"] = ours
        cross[f"{name}_nashconv_openspiel"] = theirs
        cross[f"{name}_nashconv_delta"] = abs(ours - theirs)
        print(f"{name} uniform nashconv: ours {ours:.15f}, OpenSpiel {theirs:.15f}")
    evidence["cross_check"] = cross

    ok = (evidence["kuhn"]["exploitability"] < KUHN_EPSILON
          and evidence["leduc"]["exploitability"] < LEDUC_GATE
          and cross["kuhn_nashconv_delta"] < 1e-12 and cross["leduc_nashconv_delta"] < 1e-12)
    evidence["result"] = "PASS" if ok else "FAIL"
    args.out.write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"RESULT: {evidence['result']} · evidence: {args.out}")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
