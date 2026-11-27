"""Run the preregistered Phase 6 evaluation and publish spectator/ratings.json."""

import argparse
import json
from pathlib import Path

from evaluation.harness import run_evaluation

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deals", type=int, default=200, help="mirrored deals per matchup")
    parser.add_argument("--lbr-deals", type=int, default=80, help="mirrored deals per LBR audit")
    parser.add_argument("--seed", type=int, default=20261126, help="preregistered deal seed")
    parser.add_argument("--report", type=Path, default=ROOT / "docs" / "fixtures" / "phase-6-eval-report.json")
    parser.add_argument("--ratings", type=Path, default=ROOT / "spectator" / "ratings.json")
    args = parser.parse_args()

    report, ratings = run_evaluation(n_deals=args.deals, lbr_deals=args.lbr_deals, seed=args.seed)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    args.ratings.write_text(json.dumps(ratings, indent=2) + "\n", encoding="utf-8")

    print(f"Wrote {args.report} and {args.ratings}")
    for entry in ratings["entries"]:
        print(
            f"  {entry['agent_id']:10s}  elo={entry['elo']:6.1f}  "
            f"nash={entry['nash_avg_mbb_hand']:+7.1f} mbb/h (w={entry['nash_weight']:.2f})  "
            f"lbr_lb={entry['lbr_lower_bound_mbb_hand']:+7.1f} +/- {entry['lbr_ci95_mbb_hand']:.1f} mbb/h"
        )
    hm = ratings.get("headline_matchup")
    if hm:
        r = hm["raw"]
        a = hm["aivat"]
        print(f"Headline (blueprint vs guest, {hm['hands_played']} hands):")
        print(f"  raw:   {r['mean_mbb_hand']:+.1f} +/- {r['ci95_mbb_hand']:.1f} mbb/h ({r['mean_bb_100']:+.1f} bb/100)")
        if a.get("available"):
            print(
                f"  aivat: {a['mean_mbb_hand']:+.1f} +/- {a['ci95_mbb_hand']:.1f} mbb/h "
                f"(var reduction {a['variance_reduction_pct']:+.1f}%)"
            )


if __name__ == "__main__":
    main()
