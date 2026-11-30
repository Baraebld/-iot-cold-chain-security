# Normal-operation baseline (Task 1.3, PROJECT_PLAN §1.4)

> **All data in this document is SIMULATED.** It comes from the Python refrigerator model in
> `pc/simulation/` ([`simulation_model.md`](simulation_model.md)), published over MQTT and stored by
> the Pi ingestion service ([`mqtt_schema.md`](mqtt_schema.md)). There are no attacks and no
> manipulation. The reporting layer is the identity mapping, and every run's metadata has
> `"attack": null, "reporter": "identity", "data_origin": "simulated"`. There are no physical
> measurements here.

## 1. How the data was collected

```
index.csv row ──► run_simulator (PC) ──MQTT QoS1──► Mosquitto ──► ingestion (Pi) ──► coldchain.db
                     │ ground_truth.csv                                                  │
                     │ published_messages.jsonl                     export_run (Pi) ◄────┘
                     ▼                                                   │ ssh/scp
              datasets/baseline/<run_id>/ ◄──── received_*.csv ◄─────────┘
```

* Orchestrator: `python -m pc.tools.run_baseline`. For each row of [`datasets/baseline/index.csv`](../datasets/baseline/index.csv):
  1. measure the Pi−PC clock offset
  2. run the simulator, which publishes as user `simulator` to the Pi broker
  3. measure the clock offset again
  4. export the rows stored on the Pi (`pc/tools/export_from_pi.py`)
* **Speedup 1000** for every run. One 10 s simulation step every 10 ms gives 300 MQTT messages per
  second, so 7 sim-days take 10 wall-minutes. The model is deterministic for a given config and seed,
  so the speedup changes only the wall-clock columns, never the simulated behaviour (§6).
* Collected 2026-11-30 00:51–01:10 local (23:51–00:10 UTC), in one session, with no code changes between runs.
  Source fingerprint `1b8c2c567cc9…` is in every `run_metadata.json`.

## 2. Parameters

Common to all runs (`shared/config/simulation.yaml`, derivation in [`simulation_model.md`](simulation_model.md)):

| parameter | value | parameter | value |
|---|---|---|---|
| time step `dt_s` | 10 s | thermostat setpoint / band | 4.0 °C ± 1.0 K (ON > 5 °C, OFF < 3 °C) |
| heat-leak time constant | 16 200 s (4.5 h) | min ON / min OFF | 180 s / 300 s |
| compressor cooling rate | 0.00306 K/s (11 K/h) | defrost | every 8 h for 20 min, first at 6 h |
| defrost heating rate | 0.00139 K/s (5 K/h) | compressor / standby / heater power | 100 W / 5 W / 300 W |
| sensor noise σ | 0.1 °C (measured value only) | publish | 3 topics per step, QoS 1 |

Varied per run (one YAML per run in `experiments/configurations/baseline/`, identical to the default
apart from these three keys, checked against the index by `run_baseline`):

| run_id | split | seed | sim duration | initial T [°C] | ambient [°C] | messages | wall time |
|---|---|---:|---|---:|---:|---:|---:|
| baseline-001 | development | 1001 | 24 h | 6.0 | 22 | 25 920 | 1.4 min |
| baseline-002 | development | 1002 | 48 h | 8.0 | 25 | 51 840 | 2.9 min |
| baseline-003 | development | 1003 | **7 d** | 5.0 | 20 | 181 440 | 10.1 min |
| baseline-004 | **evaluation** | 2001 | 48 h | 7.0 | 23 | 51 840 | 2.9 min |
| baseline-005 | **evaluation** | 2002 | 24 h | 3.5 | 21 | 25 920 | 1.4 min |

### Development / evaluation split

* **Development** (001–003): may be used freely in Part 3 to design detectors and choose thresholds.
  `baseline_stats.json` is computed from these runs only.
* **Evaluation** (004–005): **held out**. Use them only for the final false-positive measurement of the
  finished detectors. Never tune, plot for tuning or compute thresholds on them. Their ambient
  temperatures (23 °C, 21 °C) lie inside the development range (20–25 °C), and baseline-005 adds an
  unseen cold start (3.5 °C, below the OFF threshold). For that reason this document reports only
  their quality results, not their behaviour statistics.

## 3. Files per run (`datasets/baseline/<run_id>/`)

| file | content |
|---|---|
| `ground_truth.csv` | **ACTUAL** simulator state per step: `wall_time, step, sim_time_s, true_temperature_c, measured_temperature_c, compressor_actual, defrost_actual, power_w, energy_wh_step, energy_wh_cumulative, defrost_source`. Never sent over MQTT. |
| `received_primary_temperature.csv`, `received_controller_telemetry.csv`, `received_energy.csv` | what the **Pi stored**: `id, receive_time (Pi clock), topic, device_id, run_id, sequence, timestamp (PC publish clock), sim_time_s` + values |
| `received_invalid_messages.csv` | invalid messages the Pi received during the run window (empty for all runs) |
| `run_metadata.json` | run_id, seed, speedup, start/finish, published/acked counts, git + source fingerprint, argv |
| `config/` | exact `simulation.yaml` + `default.yaml` copies, `params_resolved.json` |
| `clock_offset.json` | Pi−PC clock offset before/after the run (`pc/tools/clock_offset.py`) |
| `export_metadata.json` | export filter (run_id + receive window) and row counts |
| `published_messages.jsonl` | local copy of every published payload (not in git, large; identical to received, see §5) |

Ground truth and received data stay in separate files. Analysis code compares them and never merges them.

## 4. Plots

Each figure (`pc/analysis/plot_run.py`): the left column covers the whole run, the right column a 4–10 sim-h zoom that
contains the first defrost. Rows: temperature, compressor state, power, cumulative energy. Defrost is shaded.
Over the whole run, the compressor and power rows are sim-hour aggregates (duty %, mean W). In the zoom they are the
raw reported values.

![baseline-001](../experiments/results/baseline/baseline-001.png)
![baseline-002](../experiments/results/baseline/baseline-002.png)
![baseline-003](../experiments/results/baseline/baseline-003.png)

Evaluation runs (quality inspection only): [baseline-004](../experiments/results/baseline/baseline-004.png),
[baseline-005](../experiments/results/baseline/baseline-005.png).

How to read them:
* **Normal cycles:** a saw-tooth between the 3 °C and 5 °C thresholds, about 15 min ON / 28 min OFF.
  Received points sit on the measured (noisy) line, and the true temperature runs through their middle.
* **Defrost (every 8 h):** compressor off, heater on (305 W), temperature rises about 2.8 K, then a long
  recovery ON period (about 32 min).
  * The peak varies between about 6.2 and 8.1 °C. It depends on where in its cycle the compressor was
    when the defrost started.
  * When a defrost falls due while the compressor has been ON for less than 3 min, it waits until
    the minimum ON time ends. This is visible at 6.0–6.05 h in the baseline-003 zoom.
* **Hourly duty bars alternate** (about 25 % / 45 %): the ~43 min cycle is aliased against 1 h bins. This is not instability.
* **Start-up:** baseline-002 starts at 8 °C and pulls down for 44 min before the first normal cycle.

## 5. Data quality

Full report: [`experiments/results/baseline/quality_report.md`](../experiments/results/baseline/quality_report.md)
(machine-readable: `quality_summary.json`). Generator: `pc/analysis/quality_check.py`.

| run | published | received at Pi | missing seq | duplicate seq | invalid rx | impossible values | ≠ ground truth | result |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| baseline-001 | 25 920 | 25 920 | 0 | 0 | 0 | 0 | 0 | PASS |
| baseline-002 | 51 840 | 51 840 | 0 | 0 | 0 | 0 | 0 | PASS |
| baseline-003 | 181 440 | 181 440 | 0 | 0 | 0 | 0 | 0 | PASS |
| baseline-004 | 51 840 | 51 840 | 0 | 0 | 0 | 0 | 0 | PASS |
| baseline-005 | 25 920 | 25 920 | 0 | 0 | 0 | 0 | 0 | PASS |

What is checked, per topic:
* **completeness:** count = published, sequences 1..N with no gaps or duplicates, arrival order
* **impossible values:**
  * schema ranges, and temperatures outside −30…50 °C
  * states not 0/1, or compressor and defrost both ON (the model forbids it)
  * power not one of 5 / 105 / 305 W, or not matching the reported states of the same step
  * energy decreasing, or its increment ≠ power × dt
* **time:** publish `timestamp` non-decreasing, `sim_time_s = sequence × dt`, `receive_time` non-decreasing
* **ground truth:**
  * reported temperature equals `round(measured, 3)` at every step
  * compressor, defrost, power and energy are identical to the true state
  * reported − true has mean ≈ 0.000 °C and std 0.100 °C, matching the configured sensor noise. That noise
    is the only difference between ground truth and the reported data.

**Publish → receive latency.** The PC clock was 0.89–0.91 s ahead of the Pi, measured by
`clock_offset.py` with ±5 ms uncertainty, and drifted about 1 ms per wall-minute. Raw latency
(Pi receive time − PC timestamp) is therefore about −0.9 s. Corrected for the offset:

| condition | p50 | p95 | p99 | max |
|---|---:|---:|---:|---:|
| baseline runs, speedup 1000 (300 msg/s) | −3 to −4 ms | 133–146 ms | 269–300 ms | 459–608 ms |
| reference run, speedup 10 (3 msg/s, `experiments/results/latency_reference/`) | −1.7 ms | 2.3–3.3 ms | 3.3–4.1 ms | 43 ms |

The median is about 0 ms (within the offset uncertainty). The 1000× tail comes from short backlog episodes
(about 15 per 24 h run, a few seconds each) while the Pi ingests 300 msg/s, with one SQLite commit per message.
At 3 msg/s it disappears. Part 3 runs at real time (0.3 msg/s), so its freshness thresholds should be based on
the low-rate numbers, plus the clock-offset problem (see limitations).

## 6. Baseline statistics for Part 3

File: [`datasets/processed/baseline_stats.json`](../datasets/processed/baseline_stats.json)
(generator `pc/analysis/baseline_stats.py`). It uses **development runs only** and is computed from data received at the Pi,
except for the sensor noise, which is ground truth. The first and last compressor segment of every run are censored.
Steady state starts at the first compressor transition.

| quantity | n | mean | std | min | median | p5–p95 | max |
|---|---:|---:|---:|---:|---:|---:|---:|
| compressor ON, normal cycle [min] | 276 | 15.1 | 1.3 | 11.7 | 14.8 | 13.3–17.7 | 18.8 |
| compressor ON, post-defrost recovery [min] | 30 | 32.1 | 4.3 | 23.5 | 31.4 | 25.9–40.8 | 42.3 |
| compressor ON, ended by a defrost start [min] | 8 | 6.9 | 3.9 | 3.0 | 5.3 | 3.0–12.1 | 12.2 |
| compressor OFF, normal cycle [min] | 285 | 28.5 | 3.2 | 21.0 | 29.5 | 22.6–32.2 | 33.5 |
| compressor OFF, containing defrost [min] | 30 | 33.5 | 10.9 | 20.0 | 33.1 | 20.0–49.1 | 51.0 |
| switches per sim-hour | 237 | 2.64 | 0.55 | 1 | 3 | 2–3 | 4 |
| duty cycle per sim-hour [%] | 237 | 36.3 | 11.2 | 22.2 | 33.3 | 23.6–55.9 | 66.7 |
| defrost duration [min] | 30 | 20.0 | 0.0 | 20.0 | 20.0 | 20.0–20.0 | 20.0 |
| interval between defrost starts [h] | 27 | 8.00 | 0.01 | 7.96 | 8.00 | 7.99–8.00 | 8.02 |
| temperature rise during defrost [K] | 30 | 2.77 | 0.18 | 2.46 | 2.74 | 2.51–3.06 | 3.13 |
| daily energy, excl. start-up day [kWh] | 7 | 1.269 | 0.092 | 1.230 | 1.235 | 1.231–1.406 | 1.478 |
| temperature, steady state [°C] | 85 989 | 4.12 | 0.74 | 2.70 | 4.06 | 3.16–5.44 | 7.83 |
| dT/dt over 10 min, compressor ON [K/h] | 12 451 | −7.2 | 1.0 | −10.6 | −7.2 | −8.8 to −5.5 | −3.0 |
| dT/dt over 10 min, compressor OFF [K/h] | 32 849 | 3.8 | 0.9 | 0.1 | 3.7 | 2.2–5.4 | 7.8 |
| dT/dt over 10 min, defrost [K/h] | 1 800 | 8.5 | 0.9 | 5.8 | 8.5 | 6.9–10.0 | 12.6 |
| sensor noise, measured − true [°C] (ground truth) | 86 400 | 0.000 | 0.100 | −0.41 | 0.000 | −0.165–0.165 | 0.45 |

Power levels: 5 W (compressor off, 59.3 % of the time), 105 W (compressor on, 36.5 %), 305 W (defrost, 4.2 %).
No other value occurs. Mean power 54.0 W. Steady-state duty cycle 38.4 %.
Histograms: [`baseline_distributions.png`](../experiments/results/baseline/baseline_distributions.png).

Notes for whoever uses these numbers:
* **Ambient matters.** Per run:

  | run | ambient | steady-state duty | energy |
  |---|---:|---:|---:|
  | baseline-003 | 20 °C | 34.0 % | 1.235 kWh/day |
  | baseline-001 | 22 °C | 37.5 % | 1.346 kWh, including start-up |
  | baseline-002 | 25 °C | 43.7 % | 1.478 kWh/day |

  This is why the OFF-duration and daily-energy distributions have two peaks. Pooled values mix
  conditions; the per-run values are in the JSON.
* **Rates** use 10-min windows inside one state. Single-step (10 s) differences are dominated by sensor noise
  (σ_diff ≈ 0.14 K per step ≈ 50 K/h) and are not useful.
* The **steady-state maximum of 7.8 °C** occurs during post-defrost recovery. It is normal, not an excursion.

## 7. Reproducibility

* Every run folder holds its exact config copy, the resolved parameters, the seed and a SHA-256 of the simulator and
  shared source (`source_sha256`). The repository had **no git commit** at collection time (`"commit": "no-commit"`),
  so the source fingerprint stands in for the commit hash until the first commit.
* The model is deterministic. A 2 h run with baseline-001's config at speedup 1000 (`datasets/integration/smoke-1000x`)
  is identical to the first 720 steps of baseline-001 (`pc.tools.compare_ground_truth`).
* README → "Reproduce a normal run" gives the exact commands, from a clean clone to a matching ground truth.
  Verified 2026-11-30:
  1. took a `git clone` of a snapshot of this folder (173 tracked files; no secrets, no `published_messages.jsonl`)
  2. created a fresh venv and installed `requirements.txt`; 109 tests pass
  3. ran `deploy_pi.sh --test` (39 Pi tests pass)
  4. ran the five README commands as written: `repro-001` passed the quality check and printed
     `IDENTICAL ground truth for 8640 steps` against baseline-001.

## 8. Limitations

* **Simulated only.** Constant ambient per run; no door openings, load changes, sensor faults or network faults.
  Real appliances will be noisier and less regular.
* **One appliance model and parameter set.** The statistics are only valid for these parameters
  (`baseline_stats.json → parameters`). `baseline_stats` refuses to pool runs whose control parameters differ.
* **Accelerated collection.** At 1000× the Pi ingestion is under load, which inflates the latency tail (§5).
  Behaviour statistics are in simulated time and are unaffected.
* **PC clock error.** The PC clock is about 0.9 s fast and drifting. Message `timestamp` values are therefore 0.9 s
  ahead of the Pi clock. Part 3 freshness checks need either a fixed PC clock (`w32tm`) or an offset correction.
* **Small sample for daily energy.** Only 7 complete non-start-up days (6 at 20 °C, 1 at 25 °C).
