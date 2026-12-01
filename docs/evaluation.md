# Evaluation of the detection system (Task 3.7)

All tables and plots are produced by **one command**:

```
.\.venv\Scripts\python.exe -m pc.analysis.evaluate --split eval      # --offline: cached alerts only, --refresh: replay again
```

Results: [`experiments/results/evaluation/results.md`](../experiments/results/evaluation/results.md), `metrics.csv`,
`events.csv`, `summary.json`, `confusion_window.png`, `detection_matrix.png`, `latency.png`.
All refrigerator data is **SIMULATED**. The DHT11 data used for the reference cases is **PHYSICAL**.

## 1. Freeze before evaluation

Before any evaluation data was opened, the detection configuration was frozen as the annotated git tag
**`detection-frozen-3.7`** (commit `17d0755`, Task 3.6). Every threshold was chosen on development data in Tasks
3.3–3.5. The frozen files and their SHA-256 (LF line endings):

| File | SHA-256 |
|---|---|
| `raspberry_pi/config/detection.yaml` | `95f090c22c2271873806257bd7b64ef43798758986697addeb381a8279e8026c` |
| `datasets/processed/baseline_stats.json` | `d24c5e2bdaa34c6b5dd8f043e5451a7fa6e85bf9f7afa90b12b784a38dab7ec3` |
| `datasets/processed/reference_agreement.json` | `6304a26c8b8ab4291f1f52526e348a987d1c3e8b29ecbee62a7d105bc6d77c50` |
| `datasets/processed/energy_baseline.json` | `474c1c40cc5ed27205206d336bfeb9d0396c7b1f30a5af3a4c2227bad2e75ab1` |

`evaluate.py` refuses to run in two cases:

- these files, or anything under `raspberry_pi/detection/`, `raspberry_pi/alerts/` or `raspberry_pi/config/`,
  differ from the tag;
- the Pi runs a different `detection.yaml`.

No threshold was changed after the evaluation data was seen.

## 2. Data

| Class | Held-out experiments (split `evaluation`) | sim-h |
|---|---|---|
| normal | `control-eval-004`, `control-eval-005`, `baseline-004` (48 h), `baseline-005` (24 h) | 90 |
| spoofing | `eval-spoof-const-abnormal-inject`, `eval-spoof-const-plausible-sub`, `eval-spoof-drift-sub`, `eval-spoof-offset-sub` | 36 |
| replay | `eval-replay-verbatim`, `eval-replay-retimed`, `eval-replay-refreshed` | 27 |
| controller manipulation | `eval-ctrl-freeze-energy-honest`, `eval-ctrl-cool-energy-fake` | 18 |
| abnormal compressor cycle | `fault-shortcycle-eval-001` | 9 |
| abnormal energy | `energy-degraded-eval-001` | 30 |

The held-out runs use different seeds, ambient temperatures (baselines 004/005) and attack parameters from the
development runs.

Each one is replayed on the Pi with `raspberry_pi.tools.replay_detect`, over its time window in the Pi DB, through
the frozen configuration: the same engine and detectors as the live service. The replay also records its CPU time
and peak RSS.

**Reference sensor: development data (owner decision, 2026-12-01).** No held-out recording with the physical DHT11
exists. The simulated runs are standalone, so `reference_check` never compares them (see
`paired_run_id_pattern`). Two things are therefore reported **separately and never in "overall"**:

- the Task 3.3 spoof overlay on the reference-coupled run `coupled-001`;
- the Task 3.3 live disconnect test: DHT11 data wire pulled, then NodeMCU USB unplugged. This one is replayed from
  the detect input log, which contains the 5 s ticks the "no message for 45 s" check needs.

## 3. Definitions

**Security alert.** Every alert except `heartbeat`, `reference_available`, `reference_time_unsynced` and
`detector_health`.

**Event.** A labelled ground-truth window from `labels.csv`:

- an attack window (not `null_attack`);
- a `scenario_fault` window (short-cycling, degraded compressor).

The `ground_truth_override` of a controller attack is the physical side of the same attack, so it is not a second
event. Times are **simulated seconds** (speedup 1000: 1 wall-ms = 1 sim-s).

**Placing an alert in time.** An alert normally uses its own `sim_time_s`. A verbatim or retimed replay carries the
replayed run's `run_id` and old `sim_time_s`, so its alerts are placed by their Pi receive time instead. That time is
mapped to the experiment's sim time through `ground_truth.csv` wall times and the measured Pi−PC clock offset. Such
wall-mapped alerts get a 100 sim-s (0.1 s wall) tolerance before an event start, for the clock-offset uncertainty;
Task 3.3 used the same `pre_s`.

**Correct-type alerts per class.** These are the alert types a defense emits for that phenomenon:

| Class | Accepted alert types |
|---|---|
| spoofing, replay | `reference_disagreement`, `state_consistency`, `stale_timestamp`, `sequence_anomaly`, `duplicate_payload`, `replay_segment` |
| controller manipulation | `state_consistency`, `cycle_anomaly`, `power_state_mismatch`, `energy_telemetry_invalid`, `high_consumption`, `continuous_consumption`, `energy_accumulation` |
| abnormal compressor cycle | `cycle_anomaly`, `state_consistency`, `power_state_mismatch` |
| abnormal energy | `high_consumption`, `continuous_consumption`, `energy_accumulation`, `energy_telemetry_invalid`, `cycle_anomaly`, `power_state_mismatch` |
| reference disconnected | `reference_unavailable` |

### (1) Attack-event level

- **Detected:** a correct-type alert falls in `[start, end + grace]`, with grace = **7200 sim-s**.
  - This is the recovery period used in all development replays: the pull-down after a forced defrost takes 1–1.5 h.
  - An alert computed over a rolling window counts as long as that window (`evidence.window_s`) still covers the event.
  - For the real-time disconnect test the grace is 60 s.
- **Detected during the attack:** the first correct alert is at or before `end`. This is reported separately as
  "recall during attack", because a detection that only comes when an attack stops has limited value.
- **Latency:** time of the first correct alert − event start, in sim-s. It is reported as median and p95 over the
  detected events of a class.
- **TP alerts:** correct-type alerts attributed to an event.
- **FP alerts:** security alerts outside every event window + grace, in any experiment.
  - Alerts inside a window but of another type are neither TP nor FP; they are listed in section 8 of the results.
- **Recall** = detected events / events. **Precision** = TP alerts / (TP + FP alerts).
  **F1** = 2·P·R / (P + R). **FP / 24 sim-h** = FP alerts per 24 simulated hours of the class's experiments.

### (2) Window level

- Each experiment is cut into fixed **10 sim-min windows** (60 messages per topic).
- **Positive window:** it overlaps an event `[start, end]`. Windows in the grace period, or holding only alerts
  that are attributed to an event (for example a 6 h energy window still covering it), are **excluded**.
- **Predicted positive:** at least one security alert of the defense set falls in the window.
- TP / FP / FN / TN, then recall, precision, F1 and **FPR** = FP / (FP + TN).
- Window-level recall is **bounded by design**: detectors re-alert an ongoing condition at most once per sim-hour
  (`realert_sim_s` 3600), and some detect only the onset or end of a spoof. So most windows inside a long attack
  carry no alert, even when the attack is detected. The event level is the primary metric. The window level mainly
  shows that alerts do not spill into normal windows (FPR).

### Systems compared

| System | Detectors |
|---|---|
| (a) none | no alert at all. The results show what the operator would have seen from the reported values |
| D1 sensor integrity | reference_check, timestamp_check, sequence_check, duplicate_check |
| D2 compressor / state | cycle_monitor, state_consistency |
| D3 energy | energy_monitor |
| (c) combined | all of the above (= the deployed service) |
| (d) DL detector | not built (Task 3.7b is optional and was not done) |

"Each defense alone" is computed from the same replay by keeping only that defense's alerts. This is exact, because
detectors are independent: the engine gives each one the same messages, and no detector reads another's alerts.

## 4. Results (held-out, simulated)

| | events | recall | recall during attack | precision (alerts) | F1 | FP alerts in 90 sim-h normal | window FPR | latency median / p95 |
|---|---|---|---|---|---|---|---|---|
| none | 11 | 0 | 0 | – | – | 0 | 0 | – |
| D1 sensor integrity | 11 | 0.27 | 0.27 | 1.0 | 0.43 | 0 | 0 | 0 / 27 sim-s |
| D2 compressor / state | 11 | 0.82 | 0.73 | 1.0 | 0.90 | 0 | 0 | 190 sim-s / 3.6 sim-h |
| D3 energy | 11 | 0.27 | 0.27 | 1.0 | 0.43 | 0 | 0 | 60 sim-min / 71 sim-min |
| **combined** | **11** | **1.0** | **0.91** | **1.0** | **1.0** | **0** | **0** | **40 sim-s / 3.1 sim-h** |

Per class, see results.md sections 1 and 2:

- spoofing 4/4, of which 3/4 during the attack;
- replay 3/3;
- controller manipulation 2/2;
- abnormal compressor cycle 1/1, after 10 sim-s;
- abnormal energy 1/1, after 73 sim-min (`continuous_consumption`).

The detectors are complementary: no single defense covers more than 9 of the 11 events, and the combined system
covers all of them.

**Reference sensor (development data, reported separately):**

- **Spoof overlay on `coupled-001`:** offsets up to ±2 K are never detected by the reference comparison, ±2.5 K
  intermittently, and ±3 K or more always, after 70 s and with 0 FP. This matches the DHT11 tolerance of 2.5 °C.
- **Disconnect test:** both outages are reported as `reference_unavailable`.
  - DHT11 wire pulled: at once, because the ESP8266 sends `disconnected`.
  - NodeMCU off: after 38 s. The outage starts 10 s after the last message, and the 45 s limit plus the 5 s tick
    applies.
  - Not one spoofing or integrity alert was raised during the test: **a disconnection is never reported as an attack.**

**Pi resources:**

- Offline replay through all detectors costs about 0.1 CPU-s per simulated hour, which is about 11 000 msg per CPU-s
  on one core. Peak RSS is 46–106 MB, growing with the remembered fingerprints.
- Live (Task 3.6): at the normal 0.3 msg/s the detect service needs under 1 % of one core and about 33 MB. At
  300 msg/s it needs 16 % and 46 MB, with 0 dropped messages up to 1000 msg/s.

## 5. Failure cases and why

1. **Gradual drift spoof (`eval-spoof-drift-sub`): detected only after the attack ended.**
   - The drift starts at −0.5 K and grows by −0.8 K/h, so the reported temperature never jumps.
   - The trend change of −0.8 K/h is below the `state_consistency` limits (±1 K/h with the compressor state held
     constant), and the cycle shape is preserved.
   - The only alert comes 10 sim-s after the end, when the stream jumps back (+8.8 K/h "defrost-like").
   - An attacker who keeps the drift forever, or stops it gradually, is **not detected by D2 or D3**.
   - The reference comparison would catch it once |drift| > 2.5 K, after about 2.5 h here (overlay result). It
     needs a co-located physical reference, which these standalone runs do not have.
2. **Sustained offset spoofs below the DHT11 tolerance (|offset| ≤ 2 K).**
   - `eval-spoof-offset-sub` (−2 K) is caught by D2 only at the **onset jump** ("compressor OFF but temperature
     falls", 40 s after the start) and again at the end. The sustained offset in between is invisible, and a spoof
     that ramps in slowly would not produce that onset either.
   - `eval-spoof-const-plausible-sub` (a constant 4.5 °C ± noise) is caught at its onset (a "defrost-like" rise,
     110 s after the start). Once more in the middle: a flat value cannot follow the compressor cycle ("compressor ON
     but temperature rises"). So only a constant spoof contradicts the controller state while it lasts.
   - The reference comparison cannot help: on the physical recording, offsets ≤ 2 K were never detected, by design
     of the 2.5 °C tolerance.
   - A 2 K bias can hide a real warming from 6.9 to 4.9 °C. This is the main residual risk.
3. **Refreshed replay (`eval-replay-refreshed`): D1 is blind, D2 catches it by luck of the data.**
   - A MITM swaps the device's readings for recorded ones inside a fresh envelope: current timestamps and sequence
     numbers, the live run_id. So `timestamp_check`, `sequence_check` and `duplicate_check` see nothing.
   - It was detected only because the replayed temperature curve contradicted the live controller state ("compressor
     OFF but temperature falls", 3 sim-min after the start).
   - Without a reference sensor, an attacker who also replays the matching controller and energy telemetry, or
     replays a segment whose phase matches the live cycle, would not be detected. The reference comparison is the
     designed defense: it detects a refreshed replay only when the replayed values differ from the physical
     reference by more than 2.5 °C.
4. **Verbatim and retimed replay: detected only by stale timestamps / duplicate segments, never by sequence repeats.**
   - The replayed `run_id` (`baseline-004`) was recorded 20 h earlier and is outside the replayed window, so
     `sequence_check` has no memory of it.
   - The live service would behave the same after any restart. This is not a missed event (the timestamps catch it),
     but one of the three D1 mechanisms adds nothing here.
5. **Falsified energy during a controller attack (`eval-ctrl-cool-energy-fake`): D3 detects it only at the attack's
   end.**
   - The fake 105 W stream integrates consistently, so `energy_telemetry_invalid` (an impossible +200 Wh step) and
     `high_consumption` fire only when the attacker stops, at sim 19 800 s = the end of the window.
   - D2 (`state_consistency`) catches the attack 6 sim-min after the start.
6. **Slow faults take hours.**
   - Degraded compressor: 73 sim-min (`continuous_consumption`), 83 sim-min for `cycle_monitor`.
   - This is inherent to energy and cycle statistics over long windows.
7. **Window-level recall is low (0.26 combined)** by construction (re-alert suppression, onset/end detections). It
   is not a missed-event figure.

## 6. Threats to validity

- **Small held-out set:** 11 attack/fault events and 90 sim-h of normal data. A recall of 11/11 has a 95 %
  Clopper–Pearson lower bound of about 0.72. FP = 0 in 90 sim-h bounds the FP rate at about 0.8 per 24 sim-h (95 %).
- **Simulated refrigerator:** the attacks and faults come from the same simulator family the thresholds were tuned
  on, with different seeds and parameters, but no real appliance.
- **Reference-sensor results come from development data** (owner decision); no held-out DHT11 recording was made.
- **Offline replay = live processing:** this was shown in Task 3.1 (identical alerts). Each replay starts with empty
  detector state at its window start, which is the same as the live service after a restart.
- **The class → accepted-alert-type mapping is a judgement.** `events.csv` lists every alert type per event, so other
  mappings can be recomputed.
