"""Train the heads-up Hold'em blueprint and write training evidence.

The blueprint artifact is regenerable (fixed seed, fixed iterations) and is
NOT a converged strategy; docs/SOLVER.md states what is and is not proven.
The evidence JSON records the run: iterations, infosets visited, wall time,
and the average strategy at a few named spots so drift is visible in diffs.
"""

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from scripts import REPO

SPOTLIGHTS = ["P:AA:", "P:72o:", "P:AKs:", "P:AKo:b", "F:eq7:c", "F:eq0:c", "F:eq7:p", "F:eq0:p"]


def main(argv=None) -> None:
    from solver.blueprint import Blueprint

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20261126)
    parser.add_argument("--out", type=Path, default=REPO / "solver" / "data" / "blueprint-hu.json")
    parser.add_argument("--evidence", type=Path,
                        default=REPO / "docs" / "fixtures" / "blueprint-training.json")
    args = parser.parse_args(argv)

    blueprint = Blueprint()
    started = time.monotonic()
    blueprint.train(args.iterations, seed=args.seed)
    elapsed = time.monotonic() - started
    args.out.parent.mkdir(parents=True, exist_ok=True)
    blueprint.save(args.out)

    spots = {}
    for key in SPOTLIGHTS:
        row = blueprint.ssum.get(key)
        if row:
            total = sum(row.values())
            spots[key] = {label: round(v / total, 4) for label, v in sorted(row.items())}
    evidence = {
        "schema": "dmh.blueprint-training/1",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "algorithm": "external-sampling MCCFR, regret matching, check/call off-tree fallback",
        "abstraction": "169 canonical preflop classes; 8 equity buckets vs one random holding; "
                       "bet menu fold / check-call / pot-sized / all-in",
        "players": blueprint.players, "stacks": blueprint.stacks,
        "blinds": [blueprint.small_blind, blueprint.big_blind],
        "iterations": blueprint.iterations, "seed": args.seed,
        "infosets_visited": len(blueprint.ssum),
        "wall_seconds": round(elapsed, 1),
        "spotlight_strategies": spots,
        "artifact": str(args.out.relative_to(REPO)),
        "honesty": "short training run for the pipeline exit criterion; no equilibrium or "
                   "exploitability claim (docs/SOLVER.md)",
    }
    args.evidence.write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"trained {blueprint.iterations} iterations in {elapsed:.0f}s, "
          f"{len(blueprint.ssum)} infosets -> {args.out}")
    print(f"evidence: {args.evidence}")


if __name__ == "__main__":
    main()
