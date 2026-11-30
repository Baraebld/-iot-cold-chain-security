# datasets/baseline

Normal-operation runs (Part 1, Task 1.3). All values are **simulated**; there are no attacks.

* `index.csv`: the run registry. Each row has its config, seed, duration, speedup and **split**:
  * `development`: free to use for designing and tuning Part 3 detectors
  * `evaluation`: **held out**; use only for the final false-positive measurement, never for tuning
* `<run_id>/`: one folder per run: `ground_truth.csv` (actual state), `received_*.csv` (what the Pi
  stored), `run_metadata.json`, `config/`, `clock_offset.json`, `export_metadata.json`.

Description, plots and quality results: [`docs/baseline.md`](../../docs/baseline.md).
Collect or extend: `python -m pc.tools.run_baseline` (add a row to `index.csv` first).
