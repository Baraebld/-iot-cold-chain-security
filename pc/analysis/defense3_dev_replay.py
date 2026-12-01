"""Offline replay of the DEVELOPMENT experiments through the Pi detectors (Task 3.5, Defense 3 report).

Same procedure and classification as pc/analysis/defense2_dev_replay.py (sim-time windows: attack, ground-truth
override, scenario fault; "after" = recovery; everything else, and every alert on the event-free controls and the
Part 1 development baselines, is a FALSE POSITIVE), restricted to the energy_monitor detector.
Output: experiments/results/defense3/dev_replay.json + dev_replay.md (+ the alert JSONL per experiment).

    python -m pc.analysis.defense3_dev_replay [--only <experiment_id> ...]
"""

from __future__ import annotations

import sys

from pc.analysis.defense2_dev_replay import main as replay_main
from shared.config_loader import REPO_ROOT

DEFENSE3 = ("energy_monitor",)
OUT = REPO_ROOT / "experiments" / "results" / "defense3"


def main(argv: list[str] | None = None) -> int:
    return replay_main(argv, detectors=DEFENSE3, out=OUT, name="Defense 3", task="3.5",
                       module="pc.analysis.defense3_dev_replay")


if __name__ == "__main__":
    sys.exit(main())
