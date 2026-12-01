# Attack experiment framework (Task 2.1)

> All data is **SIMULATED**. Attacks run on the PC (`pc/attacks/`), never inside the simulator model.
> Detection does not exist yet; it comes in Part 3 on the Pi.

## Threat model

From [`threat_model.md`](threat_model.md): the attacker holds a **leaked/compromised MQTT credential**
with the same rights as the simulator. It can publish well-formed messages to `sensors/primary`,
`ctrl/telemetry` and `energy`, but it cannot subscribe, cannot touch the reference topic and cannot
forge alerts. In the lab this credential is the separate broker account **`attacker`**, which has
the same ACL as `simulator`. That makes broker logs traceable, but **detectors must never use the
username** (a real attacker would log in as `simulator`).

## Components

| file | role |
|---|---|
| `pc/attacks/base.py` | `Attack` interface (`start()`, `stop()`, `is_active()`, `threat_scenario`, `describe()`), `AttackSpec`, `AttackContext`, `InjectedMessage`, the two modes, the one-active-attack guard |
| `pc/attacks/null_attack.py` | `null_attack`: the control. Does nothing in either mode |
| `pc/attacks/registry.py` | attack types usable as `attack.type` |
| `pc/attacks/experiment.py` | loads and validates experiment YAML |
| `pc/attacks/attack_runner.py` | runs one experiment and writes `datasets/attacks/<experiment_id>/` |
| `pc/simulation/reporting.py` | generic `Interceptor` / `InterceptingReporter` hook. It contains no attack logic |
| `pc/simulation/mqtt_publisher.py` | `TelemetryPublisher.build()` / `send()`, so a dropped message still uses up its sequence number |

## The two injection modes

| | **inject** | **substitute** (simulated MITM) |
|---|---|---|
| Who publishes the malicious data | the attacker, on its **own** MQTT connection as user `attacker` | the **simulator's** connection, as user `simulator` |
| Legitimate messages | still published unchanged, **in parallel** | for target topics during the window: **replaced** (or dropped) |
| Hook | `inject(ctx) -> [InjectedMessage]`, called once per step while active, after the simulator's messages of that step | `substitute(ctx, topic, values) -> values \| None`, called by the reporting layer for each target topic while active |
| Envelope | built by the attack (it may copy `device_id`, invent `sequence`, ...) | added by the simulator's publisher (`device_id`, `run_id`, `sequence` continue normally) |
| Drop | n/a | `None`: nothing is sent, but the sequence number is used up, so the Pi sees a gap |
| What the attack can see | `ctx`: experiment id, device id, topics, dt, its RNG, sim time, last legitimate payload per topic | the device's reported values for that topic |
| Ground truth | unchanged | unchanged |

In both modes the **TrueState is never modified**. The model runs first, and its state goes to
`ground_truth.csv`. Only the REPORTED path is affected. The interceptor receives reported values only, never the
`TrueState` object, because a man-in-the-middle can rewrite messages but not the physics. This is checked by tests:
ground truth stays identical to a no-attack run in inject, substitute and drop modes.

`inject` matches the threat model directly (leaked credential). `substitute` models an attacker on the
path between device and broker (MITM). This is out of scope as a *real* network attack (no TLS on the lab
cable, see [`threat_model.md`](threat_model.md)), so it is **simulated inside the PC process**. Use it for
attacks where the legitimate value must disappear, not merely be contradicted.

Attacker randomness uses its own seeded generator: `SeedSequence([simulation seed, 0xA77AC])`. It is
reproducible, and independent of the sensor-noise stream.

## Attack window (exact semantics)

A step's messages describe simulated time `t = step × dt_s` (the end of the step). The attack is
**active for every step with `start_offset_s ≤ t < start_offset_s + duration_s`**:

* `start()` is called at the first step with `t ≥ start_offset_s`, **before** that step's messages are built.
* `stop()` is called at the first step with `t ≥ start_offset_s + duration_s`, before its messages.
* If the run ends first, the attack is stopped after the last step and `truncated_by_run_end = True`,
  with `end_sim_s = last t + dt`.
* Offsets don't have to be multiples of dt. For example, start 605 s attacks from t = 610 s on.

Wall-clock times are recorded at the moment `start()`/`stop()` run. All attacked messages carry `timestamp`
values between `start_wall_utc` and `end_wall_utc`; all others fall outside. Tests check this with real pacing.
These are PC-clock times. Compare them with Pi receive times only after correcting by the measured clock offset
(`metadata.json → clock_offset`).

## Only one attack per experiment

Enforced three ways:
1. **Config:** `attack:` must be a single mapping. A list, or an `attacks:` key, is refused.
2. **Runner:** owns exactly one attack instance.
3. **Runtime guard** in `base.py`: `start()` raises `OneAttackOnly` while another attack is active. The guard is
   released even if an attack crashes.

## Experiment YAML

`experiments/configurations/attacks/<experiment_id>.yaml`. The file name must equal the id.

```yaml
experiment_id: control-001
description: ...
simulation:
  config: experiments/configurations/baseline/baseline-001.yaml   # simulator config
  seed: 1001                     # optional override
  duration: 24h                  # simulated (s/m/h/d)
  speedup: 1000                  # 0 = as fast as possible
attack:
  type: null_attack              # see pc/attacks/registry.py
  mode: inject                   # inject | substitute
  start_offset_s: 14400          # sim seconds
  duration_s: 14400
  target_topics: [primary, controller, energy]
  params: {}                     # attack-specific intensity/parameters (validated by the attack)
  expected_effect: >             # required: what should change, and where
    ...
scenario:                        # optional (Task 2.2): PHYSICAL events in the simulated appliance
  faults:
    - type: forced_defrost       # override hook force_defrost(): heater ON, compressor OFF
      start_offset_s: 7200
      duration_s: 5400
      description: defrost heater stuck ON (required: what physical event this models)
    - type: short_cycle          # Task 3.4, override hook force_short_cycle(): compressor ON on_s / OFF off_s,
      start_offset_s: 7200       #   thermostat AND min ON/OFF protection bypassed (chattering relay); a defrost
      duration_s: 3600           #   still takes precedence
      on_s: 60
      off_s: 60
      description: compressor relay chattering
    - type: degraded_compressor  # Task 3.5, Refrigerator.force_degraded_compressor(): while running the compressor
      start_offset_s: 14400      #   draws power_factor x rated power and delivers cooling_factor x rated cooling
      duration_s: 93600
      power_factor: 1.15
      cooling_factor: 0.6
      description: worn compressor
```

A scenario fault is **not** the attack. It changes the TrueState (the true temperature) and is the reason an
attack can matter, e.g. hiding a real excursion. It shows up in `ground_truth.csv` (`defrost_source = forced`)
and as a `scenario_fault` row in `labels.csv`, with the interval the fault ACTUALLY ran. Its start can be
deferred by the compressor's minimum ON time. A `short_cycle` fault has no `defrost_source` mark (the ground-truth
CSV keeps the Part 1 columns); its steps are the `scenario_fault` label row, and `compressor_actual` in
`ground_truth.csv` shows the true switching (`degraded_compressor`: the true `power_w`). The abnormal-cycle (`fault-shortcycle-*`, Task 3.4) and abnormal-energy (`energy-degraded-*`, Task 3.5) experiments are
null-attack runs with such a fault and role `control`: nothing is attacked, so every report is honest.

Run: `python -m pc.attacks.attack_runner control-001` (`--overwrite` to replace, `--no-mqtt` for an offline
dry run, `--no-clock` to skip the clock-offset measurement). The `run_id` in every payload is the `experiment_id`,
unless `--run-id` is given. Repeats use that, e.g. `--run-id spoof-offset-sub.r2`, so the Pi DB keeps both runs
apart. The output folder and the MQTT client ids follow the run_id.

After a run: `python -m pc.attacks.verify_attack datasets/attacks/<id>` measures the effect (|reported − true|
over the window, hidden excursions above 8 °C). It also exports the Pi DB rows for the run's run_id and receive
window into `<run>/received/` and matches them message by message against `sent_messages.jsonl`. Results go to
`attack_verification.json` and fill `metadata.json → observed_effect`.
The Pi export covers every run_id that appears in the published payloads; a replay re-sends old run_ids, which go to `received/foreign/<run_id>/`. Attack types can add their own analysis: `run_suite` uses `pc.attacks.verify_replay` for `replay` (VERIFIERS in `run_suite.py`).
`python -m pc.attacks.compare_runs <run1> <run2>` checks that two runs are identical apart from the wall clock.
`python -m pc.attacks.run_suite --name <n> <ids...>` does run, run again, verify both and compare, and writes
`experiments/results/attacks/<n>.md`.

## Attacks that change ground truth

Every attack changes only what is REPORTED, except controller-state manipulation (Task 2.4,
[`attack_controller.md`](attack_controller.md)). An attack that changes what ACTUALLY happens:
* sets `modifies_ground_truth = True` and a `ground_truth_reason`;
* returns `physical_overrides(dt_s)`, e.g. `PhysicalOverride("forced_defrost", start_s, duration_s)`.

The runner applies these before the run through the model's override hook, and refuses them from any
attack that doesn't declare them. It writes a `ground_truth_override` row to `labels.csv` (the steps where the
override actually ran) and `"ground_truth_modified": true` plus `ground_truth_modification` to `metadata.json`.
Every other run has `"ground_truth_modified": false`.

## Output: `datasets/attacks/<experiment_id>/`

| file | content |
|---|---|
| `ground_truth.csv` | ACTUAL simulator state per step, same columns as the baseline, followed (from Task 2.4 on) by `reported_temperature_c`, `reported_compressor`, `reported_defrost`, `reported_power_w`, `reported_energy_wh_cumulative`: what the device path published for that step. Actual columns are never derived from reports; injected messages are only in `sent_messages.jsonl` |
| `sent_messages.jsonl` | every message published by the simulator **and** the attacker, plus dropped ones. See the fields below |
| `labels.csv` | one row for the attack (plus one `scenario_fault` row per fault): `planned_start/end_sim_s`, actual `start_sim_s` / `end_sim_s` (end exclusive), `first/last_attacked_step`, `attacked_steps`, `start_wall_utc`, `end_wall_utc`, `truncated_by_run_end`, mode, targets |
| `metadata.json` | full experiment config, attack description and threat scenario, `expected_effect`, `observed_effect` (placeholder `{"status": "pending"}`, filled in by each attack's verification task), simulation settings, git + `source_sha256`, start/finish, message counts per source/topic, broker acks per connection, Pi−PC clock offset before/after |
| `config/` | `experiment.yaml`, `simulation.yaml`, `default.yaml`, `params_resolved.json` |

`sent_messages.jsonl` fields:
* `source`: `simulator` / `attacker_inject` / `attacker_substitute`
* `step`, `sim_time_s`, `attack_active`
* `topic`, `topic_name`, `published`, `publish_rc`
* `payload`: exactly what went over MQTT
* substitute mode only: `original_values` (what the device produced)
* drops only: `dropped`, `dropped_sequence`, `wall_time`

**`source`, `attack_active` and `original_values` are local labels. They are never part of an MQTT payload**
(tested).

## Control experiment `control-001`

Null attack, inject mode, window 4–8 sim-h (covering the first defrost), with baseline-001's config and seed.
`attacker` connects to the broker for the whole experiment but publishes nothing. Result (2026-11-30):

* `pc.tools.compare_ground_truth datasets/baseline/baseline-001 datasets/attacks/control-001 --reported` gave:
  * IDENTICAL ground truth, 8640 steps
  * IDENTICAL legitimate payloads on all three topics, 8640 each, comparing every field except `timestamp` and `run_id`
  * 0 non-simulator messages
* Same `ground_truth.csv` columns and the same payload keys as the baseline.
* Pi DB, `run_id = control-001`: 8640 rows per topic, sequences 1..8640, 0 gaps, 0 duplicates.
* Broker log: `New client connected ... as coldchain-attacker-control-001 (... u'attacker')`, with 0 acked attacker messages.
* `labels.csv`: 14400–28800 sim-s, steps 1440–2879, 1440 attacked steps.

So the framework adds no artefacts, and any difference in later experiments comes from the attack.
The framework changed `pc/simulation/reporting.py` and `mqtt_publisher.py` (generic hooks only), so the
source fingerprint differs from the baseline runs (`1b8c2c56…` → `d9a19849…`). control-001 shows that the
behaviour is identical.

## Limitations

* Injected messages are sent once per simulation step, right after the simulator's. Attacks that need a
  different rate within a step would need sub-step scheduling.
* In inject mode the `attacker` connection is open for the whole experiment, not only during the window. The
  username is not a detection signal anyway.
* Substitute mode is a simulation of MITM inside the PC process, not a network attack.
