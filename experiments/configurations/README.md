# experiments/configurations

Versioned experiment configurations.

* `baseline/<run_id>.yaml`: simulation config of each baseline run (Task 1.3). Each one is a copy of
  `shared/config/simulation.yaml` with only the seed and the initial and ambient temperature changed.
  They are registered in `datasets/baseline/index.csv`. Don't edit them after the run was recorded.
* `attacks/<experiment_id>.yaml`: attack experiments (Part 2), one attack each. Schema in
  `docs/attack_framework.md`; run with `python -m pc.attacks.attack_runner <experiment_id>`.
