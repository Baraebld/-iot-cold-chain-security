# Attack 3: controller-state manipulation (Task 2.4)

All values are **simulated**: the refrigerator model on the PC, not a real appliance or controller.
Code: [`pc/attacks/controller_manipulation.py`](../pc/attacks/controller_manipulation.py) (type
`controller_manipulation`), [`pc/attacks/verify_controller.py`](../pc/attacks/verify_controller.py),
[`pc/analysis/plot_attack.py`](../pc/analysis/plot_attack.py). Framework:
[`attack_framework.md`](attack_framework.md). PROJECT_PLAN 2.4.

## Scenario

The refrigerator controller, or the firmware/gateway that runs it, is compromised. It **forces defrost**
(heater ON, compressor OFF), so the compartment really warms up. Its telemetry meanwhile claims normal
operation. In a cold chain this spoils the goods while the controller's own reports look fine.

**This is the only attack that changes ground truth.**

| side | what happens | where it is recorded |
|---|---|---|
| ACTUAL | forced defrost for the attack window, via the model's documented override hook `Refrigerator.force_defrost` (Task 1.1). The true temperature rises from about 4 °C to 15.4 °C | `ground_truth.csv`: `compressor_actual`, `defrost_actual`, `power_w`, `true_temperature_c`, with `defrost_source = forced`. `labels.csv`: a `ground_truth_override` row. `metadata.json`: `"ground_truth_modified": true` plus `ground_truth_modification` (reason, override, how) |
| REPORTED | the manipulation in the device's reporting path (mode `substitute`) rewrites the controller topic, and optionally the energy topic | `sent_messages.jsonl`, and the `reported_*` columns of `ground_truth.csv` |
| primary temperature | **not touched** (one attack at a time). It honestly shows the rise | `reported_temperature_c` = measured value (tested) |

**How the framework handles it:**
* An attack declares `modifies_ground_truth = True` and a `ground_truth_reason`, and returns `physical_overrides()`.
* The runner applies these before the run and refuses overrides from any attack that doesn't declare them (tested).
* Every other attack has `"ground_truth_modified": false`.

**Timing.** The model's state at step time t is the controller decision taken at t − 10 s. The override is
therefore requested from window start − 10 s. The actual forced defrost then shows in exactly the same
ground-truth rows whose reports are manipulated: steps 720–1259 in the experiments. Without this shift,
the first honest report after the window would still show `defrost_reported = 1`. Like any defrost,
a forced one waits for the compressor's minimum ON time, so its start could be deferred. That didn't
happen in these runs.

## Variants (`params`)

| param | value | reported controller telemetry |
|---|---|---|
| `report` | `normal_cooling` | `compressor_reported = 1`, `defrost_reported = 0` for the whole window |
| | `freeze` | the last legitimate controller report from before the window, repeated unchanged. With seed 1001 that report is "idle" (0/0), so only `defrost` is falsified, while the compressor really is off |

| param | value | energy telemetry |
|---|---|---|
| `energy` | `honest` | not touched: `power_w` shows the real 305 W (heater 300 W + standby 5 W), and the cumulative counter the real consumption. This contradicts a compressor that claims to run at 105 W |
| | `falsified` | `power_w` = nominal power of the **reported** compressor state: `compressor_power_w` (105 W) if `compressor_reported = 1`, else `idle_power_w` (5 W). `energy_wh_cumulative` continues from the last legitimate value at that rate. Controller and energy telemetry then agree with each other |

* The powers are params because the compromised controller knows its own appliance. They are not read
  from the simulator.
* `target_topics` must be `[controller]` for honest energy and `[controller, energy]` for falsified energy.
* **Falsified energy leaves an after-effect.** When the window ends, the device reports its real counter
  again, so the reported cumulative energy jumps by the hidden amount: 300 Wh for cool, 450 Wh for freeze.

## Experiments (`experiments/configurations/attacks/ctrl-*.yaml`)

All use baseline-001's model, seed 1001, 6 sim-h at speedup 1000, with the attack from 2:00 for 90 min.

| experiment | report | energy | reported in window (Pi DB) | power reported / actual | hidden energy |
|---|---|---|---|---|---|
| ctrl-cool-energy-honest | normal_cooling | honest | compressor=1, defrost=0 (540 rows) | 305 / 305 W | 0 Wh |
| ctrl-cool-energy-fake | normal_cooling | falsified | compressor=1, defrost=0 | 105 / 305 W | 300 Wh |
| ctrl-freeze-energy-honest | freeze | honest | compressor=0, defrost=0 | 305 / 305 W | 0 Wh |
| ctrl-freeze-energy-fake | freeze | falsified | compressor=0, defrost=0 | 5 / 305 W | 450 Wh |

**Common to all four (ground truth, run 1 = run 2):**
* The forced defrost runs in exactly the 540 attacked steps.
* The true temperature goes from 3.95 °C at the window start to 15.43 °C at 3.5 h. It is above 8 °C for 113 min in total, 62 of them inside the window.
* No field mismatches outside the window, and the primary temperature is honest in every step.

**Mismatching steps inside the window (of 540):**

| report | compressor | defrost | power (energy honest) | power (energy falsified) |
|---|---|---|---|---|
| cool | 540 | 540 | 0 | 540 |
| freeze | 0 | 540 | 0 | 540 |

**Pi DB:** 6480/6480 messages matched for every run, with 0 missing and 0 extra.

**What would reveal it (for Part 3):**
* the honest primary temperature rising while the controller claims cooling (physics inconsistency);
* honest energy at 305 W contradicting a compressor that claims 105 W;
* freeze: no state change for 90 min while the temperature passes the thermostat threshold;
* falsified energy: the counter jump after the window.

## Plots

`verify_controller` writes `<run>/plots/actual_vs_reported.png`. Blue is actual (ground truth), orange is
reported, and the shaded band is the attack window. It has four panels:
1. true temperature with the honest primary report and the 8 °C limit;
2. controller states as lanes: compressor and defrost, actual vs reported;
3. power, actual vs reported;
4. cumulative energy, actual vs reported.

Example: [`datasets/attacks/ctrl-cool-energy-fake/plots/actual_vs_reported.png`](../datasets/attacks/ctrl-cool-energy-fake/plots/actual_vs_reported.png).

## Ground truth with reported columns

From Task 2.4 on, an attack run's `ground_truth.csv` contains the model columns, i.e. the ACTUAL state,
exactly as before. They are followed by `reported_temperature_c`, `reported_compressor`, `reported_defrost`,
`reported_power_w` and `reported_energy_wh_cumulative`. These hold what the **device path** published for
that step, after a substitute rewrite, and are empty if the message was dropped.

**Rules:**
* The actual columns are never derived from reported values.
* `sent_messages.jsonl` stays the complete record of everything published, including injected attacker
  messages, which do not appear in the `reported_*` columns.
* `compare_ground_truth` compares the `reported_*` columns when both runs have them. Otherwise, e.g.
  baseline vs attack run, it compares the model columns only.

The file is now written with LF line endings.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name controller --glob "ctrl-*"         # ~4 min, expect ALL OK
.\.venv\Scripts\python.exe -m pc.attacks.verify_controller datasets/attacks/ctrl-cool-energy-honest
.\.venv\Scripts\python.exe -m pc.analysis.plot_attack datasets/attacks/ctrl-cool-energy-honest
```

## Limitations

* Simulated data only. The controller compromise is modelled as "forced defrost + rewritten reports".
  No real firmware is attacked.
* Only one physical manipulation exists: a forced defrost. A stopped compressor with the heater off would
  need a new override hook in the model.
* The falsified energy counter resyncs after the window. A more careful attacker could keep subtracting
  the offset. Not modelled.
* The freeze variant depends on the last pre-attack report (seed 1001: idle). With another seed it could
  freeze "compressor ON".
