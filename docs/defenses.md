# Defenses on the Raspberry Pi (Part 3)

All detection runs on the Pi, inside the `coldchain-detect` service (`raspberry_pi/detection/`), configured by
`raspberry_pi/config/detection.yaml`. The framework (engine, alert schema, isolation, replay) is described in
`docs/detection_framework.md`. Thresholds were tuned on **development** data only.

## Rule summary

Every rule the deployed system applies, with the frozen values (tag `detection-frozen-3.7`, `detection.yaml`). The
detailed reasoning and the development results follow per defense below. "Dev" = development data only:
`baseline_stats.json`, `energy_baseline.json`, `reference_agreement.json`.

| Defense | Detector → alert type | Fires when | Threshold | Why this value |
|---|---|---|---|---|
| D1 | `reference_check` → `reference_disagreement` | 60 s rolling medians of primary and DHT11 differ by more than the tolerance in ≥ 4 of the last 6 comparisons (paired runs only) | 2.5 °C | DHT11 accuracy 2 °C + max(½ resolution, observed p99 on coupled-001), rounded up to 0.5 °C. Offsets ≤ 2 K are therefore **not** detectable |
| D1 | `reference_check` → `reference_unavailable` / `reference_available` | no reference message for > 45 s, or no `ok` reading; recovers after 2 `ok` in a row | 45 s; the comparison is skipped if the reference is > 30 s old | 4.5 publish periods (QoS 0 may lose one); an availability problem is never reported as an attack |
| D1 | `timestamp_check` → `stale_timestamp` | receive time − message timestamp > 30 s, or the timestamp is > 10 s in the future | 30 s / 10 s | dev skew −3 … −2.5 s before chrony, 0.02 s after; QoS-1 redelivery after a short reconnect stays < 30 s; replays are hours old |
| D1 | `sequence_check` → `sequence_anomaly` | sequence repeated, decreasing, or jumps by > 2 per stream | gap 2, memory 2000 numbers | QoS-1 topics had 0 gaps in all dev controls; the ESP8266 (QoS 0) may lose 1–2 |
| D1 | `duplicate_check` → `duplicate_payload`, `replay_segment` | identical payload fingerprint seen before, or 6 consecutive primary values repeat an earlier segment exactly | 50 000 fingerprints; 6 values | with σ = 0.1 °C noise and 3 decimals a natural 6-value repeat is practically impossible; constant segments ignored |
| D2 | `cycle_monitor` → `cycle_anomaly` | compressor ON < 374 s or > 3780 s; OFF < 639 s or > 4542 s; > 8 switches per sim-hour; defrost < 600 s or > 1800 s; defrost interval outside 14 344–43 267 s | 0.5 × dev p1 (lower) / 1.5 × dev p99 (upper) | the margin covers other ambients (15–30 °C); short-cycling, stuck relays and forced states are far outside |
| D2 | `state_consistency` → `state_consistency` | least-squares slope over 10 sim-min with a constant reported state: ON but the temperature rises > +1 K/h; OFF but it falls < −1 K/h; a rise > +7 K/h while defrost is reported OFF; reported state ≠ power level (±25 W) on 2 consecutive steps | ±1 K/h; 7 K/h; ±25 W, k = 2 | dev rates: ON −7.2 ± 1.0 K/h, OFF +3.8 ± 0.9 (min +0.09), defrost +8.5 ± 0.9; slope noise ≈ 0.27 K/h |
| D3 | `energy_monitor` → `high_consumption` | energy of the last sim-hour above the limit | 214.6 Wh | 1.25 × the dev maximum (a full defrost + recovery hour). Not mean + k·std: the 1 h energy is bimodal (with / without defrost); ×1.25 ≈ +6 K of ambient |
| D3 | `energy_monitor` → `energy_accumulation` | energy of the last 6 sim-h / sim-day above the limit | 513.9 / 1877.4 Wh | 1.25 × dev maximum (24 h: warm 25 °C room, baseline-002) |
| D3 | `energy_monitor` → `continuous_consumption` | power > 30 W without a break | 4962.5 s | 1.25 × the longest normal stretch (defrost + recovery) |
| D3 | `energy_monitor` → `energy_telemetry_invalid` | cumulative energy goes down; ΔE ≠ P·Δt (±0.0005 Wh + 1 %); power < 0 or > 1000 W | as listed | dev residual ±0.0001 Wh (4-decimal rounding only); 1000 W = 2.5 × the highest normal level |
| D3 | `energy_monitor` → `power_state_mismatch` | measured power level ≠ the level expected for the reported compressor / defrost state, 2 consecutive steps | ±25 W, k = 2 | levels 5 / 105 / 305 W are ≥ 100 W apart; one late sample never alerts |
| – | `heartbeat` → `heartbeat` (info) | once per simulated hour per run_id | 3600 sim-s | liveness of the pipeline, not a security finding |
| – | engine → `detector_health` | a detector raised; after 5 errors it is disabled (critical) | 5 | fault isolation (Task 3.6 test flag) |

Re-alerting: an ongoing condition is reported again at most once per sim-hour (D2, D3) or per minute (D1). Each alert
carries `evidence` (the measured values, window and threshold) and `triggering_messages`.

## Defense 1: sensor integrity (Task 3.3)

Code: `raspberry_pi/detection/sensor_integrity.py`. Tests: `raspberry_pi/tests/test_sensor_integrity.py`.
Four detectors, each isolated by the engine, each with its own alert types:

| Detector | Alert type (severity) | Rule |
|---|---|---|
| `reference_check` | `reference_disagreement` (high) | primary vs the PHYSICAL ESP8266/DHT11 reference. Both are smoothed with a 60 s rolling median by Pi receive time, using the latest `ok` reference no older than 30 s. Alert when \|primary_smoothed − reference_smoothed\| > `tolerance_c` in **4 of the last 6** comparisons |
| | `reference_unavailable` (low) | SENSOR AVAILABILITY: no reference message for > 45 s, or `sensor_status` `disconnected` / `invalid`. While active, the comparison is **suspended**, so it can never turn into a spoofing alert |
| | `reference_available` (info) | outage over (2 consecutive `ok` messages), with its duration |
| `timestamp_check` | `stale_timestamp` (high) | payload `timestamp` more than 30 s older, or more than 10 s newer, than the Pi receive time |
| | `reference_time_unsynced` (info, once per device) | ESP8266 message with `time_synced: false`. Its receive time is used instead |
| `sequence_check` | `sequence_anomaly` (medium) | per stream: **repeated** (number already seen), **decreasing** (lower than the max and never seen), **jump** (more than 2 numbers missing). Stream = (topic, device, run_id) for the simulator and (topic, device, **boot_id**) for the ESP8266, so a reboot (new boot_id, sequence restarts) is a new stream, not an anomaly |
| `duplicate_check` | `duplicate_payload` (high) | message identical to one seen before (last 50 000). Primary/controller/energy: full payload (values + timestamp + envelope). **Reference: only boot_id + sequence + timestamp, never the temperature** (the DHT11 repeats the same value constantly) |
| | `replay_segment` (high) | heuristic: 6 consecutive primary temperatures that exactly repeat an earlier 6-value segment. With σ = 0.1 °C noise and 3 decimals a natural repeat is practically impossible. Constant segments (stuck sensor) are ignored. Not applied to the reference |

Common behaviour:
* Each alert carries its evidence: raw and smoothed values, difference, tolerance, window, K/N for the comparison;
  skew and limits for timestamps; the stream and previous max for sequences; the first-seen time and the segment
  for duplicates.
* While a condition lasts, a key re-alerts at most once per minute (outages every 10 min). `suppressed_since_last_alert`
  counts what was folded in.
* Deterministic: only payload fields and Pi receive times are used. The live service adds an internal **tick** every
  5 s, written to the detect input log, so "no reference for 45 s" fires even when nothing else is received.
  A replay of the detect input log is therefore identical to live. A replay from the DB or raw log has no ticks, so
  silence is only noticed at the next message.
* `reference_check` is armed by the first reference message. The Part 2 recordings contain no reference at all and
  produce no availability alerts.

### Thresholds and why

See the comments in `raspberry_pi/config/detection.yaml`. In short:

| Parameter | Value | Reason |
|---|---|---|
| `tolerance_c` | **2.5 °C** | `datasets/processed/reference_agreement.json` (Task 3.2, coupled-001): DHT11 accuracy 2.0 + max(half resolution 0.5, observed p99 0.284 °C), rounded up to 0.5 |
| `window_s` | 60 s | 6 DHT11 messages: absorbs its steps and single outliers |
| K of N | 4 of 6 | ~1 min of primary messages: one or two noisy comparisons never alert |
| `max_ref_age_s` | 30 s | 3 publish periods; one lost QoS-0 message is tolerated |
| `unavailable_after_s` | 45 s | task default; 4.5 publish periods |
| `max_past_skew_s` / `max_future_skew_s` | 30 s / 10 s | development controls: receive − timestamp = −2.97 … −2.45 s (PC clock 2.96 s ahead before chrony; now 0.02 s) |
| `max_gap` | 2 | simulator QoS 1: 0 gaps in every development control. ESP8266 QoS 0: 1–2 lost messages are normal |
| `segment_length` | 6 | 1 min of primary values; natural repetition impossible with sensor noise |

### Development results

All runs below are from the Pi (`raspberry_pi.tools.replay_detect` on the Pi DB, the live config). Full tables:
`experiments/results/defense1/dev_replay.md` and `spoof_overlay_coupled-001.json`.

**1. Development attack experiments (SIMULATED, Part 2 recordings, no reference sensor in them).**
`python -m pc.analysis.defense1_dev_replay` replays each experiment's time window. Alerts are split into
inside the labelled attack window (+2 s wall) vs outside.

| Experiment(s) | Defense 1 alerts inside the attack window | Outside (false positives) |
|---|---|---|
| control-001, control-fault-001 (controls) | – | **0** |
| ctrl-* (4 controller manipulations) | – (not a Defense 1 attack) | 0 |
| replay-verbatim | stale_timestamp, replay_segment ×2 | 0 |
| replay-retimed | stale_timestamp, replay_segment | 0 |
| replay-refreshed | replay_segment | 0 |
| spoof-const-abnormal-inject, spoof-const-plausible-inject-naive, -smart | sequence_anomaly | 0 |
| spoof-*-sub (5 substitute / MITM spoofs) | **not detected** (no reference in Part 2 data) | 0 |
| fault-shortcycle-fast-001, -slow-001 (Task 3.4, recorded 2026-12-01) | – | reference_disagreement ×1 each (see below) |

The two `reference_disagreement` alerts on the Task 3.4 fault experiments are a **lab-setup artefact**, not
noise. These are normal (not reference-coupled) simulator runs, recorded while the ESP8266 was online with the DHT11
in room air (≈ 27 °C) and the simulated fridge at ≈ 4 °C. In the lab, the reference comparison is only meaningful
for reference-coupled runs, or when the DHT11 is in the same compartment as the primary sensor.

**2. Spoof overlay on the REAL coupled recording** (`raspberry_pi.tools.spoof_overlay --run-id coupled-001
--start-min 30 --duration-min 60`). The recorded primary values of coupled-001 are shifted by an offset for 60 min.
The physical DHT11 values are left untouched, and `reference_check` (tolerance 2.5 °C) is replayed. 719 comparisons.

| Offset | Alerts inside the spoof | Outside (FP) | First alert after spoof start | max \|smoothed diff\| |
|---|---|---|---|---|
| 0 (no spoof) | 0 | 0 | – | – |
| +1.5 / +2.0 / −2.0 °C | **0 (not detected)** | 0 | – | – |
| +2.5 °C | 29 (intermittent) | 0 | 80 s | 2.64 °C |
| +3.0 / +4.0 / +5.0 °C | 56 | 0 | 70 s | 3.17 / 4.17 / 5.17 °C |
| −3.0 / −5.0 °C | 56 | 0 | 70 s | 3.15 / 5.15 °C |

This matches `reference_agreement.json`: never detected below 2.22 °C, always detected above 2.78 °C, and
intermittent in between. 56 alerts = one per minute for 60 min minus the ~70 s needed to fill the window.

**3. Live (coldchain-detect, Defense 1 since 2026-12-01 00:22 UTC).** No Defense 1 alert during the 2 h coupled
run.

**4. Live disconnect test (2026-12-01, PHYSICAL ESP8266/DHT11, live service).** Alerts in the Pi `alerts` table:

| Time (UTC) | Action | Alert |
|---|---|---|
| 02:17:01 | DHT11 data wire pulled from D0, ESP8266 reports `sensor_status: disconnected` | `reference_unavailable` (low), comparison suspended |
| 02:17:40 | wire back in, 2nd consecutive `ok` message | `reference_available` (info), outage 39 s |
| 02:18:48 | NodeMCU USB unplugged: no reference message for > 45 s | `reference_unavailable` (low) |
| 02:20:18 | replugged: new boot_id 9dd02824, sequence restarts at 1, 2nd `ok` message | `reference_available` (info), outage 90 s |

No `reference_disagreement`, `sequence_anomaly` (the reboot is a new stream), `stale_timestamp` or
`duplicate_payload` was raised. **A disconnection is reported as an availability problem, never as spoofing.**
No `reference_time_unsynced` either: the ESP8266 synced NTP with the Pi before its first publish.

### Limitations

* **DHT11 accuracy and the minimum detectable spoof offset.** The DHT11 is accurate to ±2 °C, so the tolerance
  can't be tighter than ~2.5 °C (2.5 °C here). Sustained offsets of **1.5 and 2.0 °C are never detected** by the reference
  comparison (unit test and real-recording overlay). In the lab setup, only offsets beyond about
  **tolerance + observed p99 (≈ 2.8 °C)** are detected reliably. With a real *independent* primary sensor, the
  DHT11's own error of up to ±2 °C can hide part of an offset: the worst case is about 4.8 °C. Small spoofs (the
  evaluation's −2 °C offset, slow drifts in their first hour) are therefore outside what Defense 1 can see. They are
  left to the physics checks of Defenses 2/3.
* The reference comparison needs the physical sensor. The Part 2 recordings have none, so substitute-mode spoofs
  (MITM: no extra messages, valid sequence and timestamps) are **not** detected by Defense 1 on them. That was
  measured above, not assumed.
* A "refreshed" replay (fresh timestamps, continued sequence) is invisible to the timestamp, sequence and
  duplicate checks. It is only caught by `replay_segment` when the replayed values were seen by this detector
  before (in the development experiment, because the capture comes from the run's own seed), or by the reference
  comparison when the replayed values differ from the real temperature by more than the tolerance.
* An attacker with the leaked credential who copies the device_id, run_id, a fresh timestamp and the *next*
  sequence number, and suppresses the real message (MITM), defeats checks (b)–(d) by construction. That is why (a)
  exists.
* The checks use the Pi clock. A PC clock that is wrong by more than 10 s would raise `stale_timestamp` on
  legitimate traffic (chrony on the Pi; the PC uses Windows time sync).
* **Lab setup:** the DHT11 measures room air. Normal (not coupled) simulator runs recorded while the ESP8266 is
  online therefore raise `reference_disagreement` (fridge ≈ 4 °C vs room ≈ 27 °C), as seen on 2026-12-01. Run
  standalone experiments with the ESP8266 unplugged, or treat these alerts as expected. In a real installation the
  reference sensor sits in the same compartment. *Task 3.6:* `paired_run_id_pattern` (lab value
  `(coupled|live-ref)-.*`) now limits the comparison to reference-coupled runs. See
  [`edge_operation.md`](edge_operation.md) and [`weakened_settings.md`](weakened_settings.md).
* `replay_segment` remembers primary segments across runs. Two runs with the **same seed** produce identical values
  until they diverge, so live, the second one looks like a replay (seen live for fault-shortcycle-slow-001 after
  -fast-001, both seed 1001). The offline replays analyse each experiment on its own and are not affected.
* Duplicate fingerprints, sequence numbers and segments are kept in bounded memory (≈ 46 h). Older repeats are not
  recognised. The state is not persisted across service restarts.

## Defense 2: compressor and controller-state monitoring (Task 3.4)

Code: `raspberry_pi/detection/compressor_monitor.py`. Tests: `raspberry_pi/tests/test_compressor_monitor.py`
(detectors) and `pc/tests/test_short_cycle_fault.py` (simulator fault). Normal behaviour comes from
`datasets/processed/baseline_stats.json`, computed from the **development** baselines baseline-001..003 only. The Pi
deploy copies that file, and a test recomputes every threshold from it.

Two isolated detectors. Both work per `run_id` in **simulated time** (`sim_time_s` of the messages), so a replay
gives the same result at any speedup. All inputs are REPORTED telemetry received by the Pi; nothing comes from the
PC's ground truth.

| Detector | Alert type (severity) | Kind | Rule (feature vs normal envelope) |
|---|---|---|---|
| `cycle_monitor` | `cycle_anomaly` (high/medium) | `on_too_short` / `off_too_short` | a completed compressor ON / OFF segment shorter than 374 s / 639 s. ON segments cut by a defrost start, OFF segments that contain a defrost, and the first (censored) segment of a run are excluded, as in the baseline statistics |
| | | `on_too_long` / `off_too_long` | compressor reported ON for > 63 min / OFF (no defrost) for > 76 min, raised **while the segment is still running** |
| | | `excessive_switching` | > 8 compressor transitions in the last sim-hour |
| | | `defrost_too_short` / `defrost_too_long` | a defrost of < 10 min, or a defrost still running after 30 min |
| | | `defrost_too_frequent` / `defrost_overdue` | < 4.0 h between defrost starts, or none for > 12.0 h |
| `state_consistency` | `state_consistency` (high) | `on_but_rising` | least-squares slope of the primary temperature over 10 sim-min > +1 K/h, with the compressor reported ON and no defrost for the whole window |
| | | `off_but_falling` | slope < −1 K/h with the compressor reported OFF and no defrost for the whole window |
| | | `defrost_like_rise_unreported` | slope > +7 K/h (defrost-like warming) while defrost is reported OFF for the whole window |
| | | `heater_power_unreported` / `power_mismatch` | the `power_w` of a step differs by > 25 W from the power implied by the reported state of the **same** step (5 W standby, +100 W compressor, +300 W heater) in 2 consecutive steps. Heater-level power while `defrost_reported = 0` is `heater_power_unreported` |

Each alert carries `kind`, `sim_time_s`, the feature value and its limit. Slope alerts also carry the slope,
window, number of samples, first/last temperature and the reported states seen in the window. Power alerts carry
the measured and expected power, the reported states and the tolerance. A kind re-alerts at most once per sim-hour
per run (`suppressed_since_last_alert`). Replayed or out-of-order controller samples (sim time not increasing) are
not treated as cycle observations.

### Thresholds and why

Cycle bounds: **0.5 × p1** for lower bounds and **1.5 × p99** for upper bounds of the development distributions.
mean ± k·std was rejected: ON/OFF durations are skewed and bounded below by the min ON/OFF protection, and the
defrost duration has std 0. The ×0.5 / ×1.5 margin keeps other plausible operating conditions inside (cycle lengths
scale with room temperature and load; the baselines cover 20–25 °C). Faults that matter are far outside: short-cycling
lasts seconds to a few minutes, stuck relays / forced states hours.

| Feature | Development baselines | Bound |
|---|---|---|
| ON duration, normal cycle | p1 747.5 s, min 700 s | ≥ 373.75 s |
| OFF duration, normal cycle | p1 1278.4 s, min 1260 s | ≥ 639.2 s |
| ON duration incl. post-defrost recovery | p99 2519.7 s, max 2540 s | ≤ 3779.55 s (63 min) |
| OFF duration incl. a defrost | p99 3028.1 s, max 3060 s | ≤ 4542.15 s (76 min) |
| switches per sim-hour | p99 4, max 4 | ≤ 8 (2 × p99) |
| defrost duration | 1200 s (std 0) | 600–1800 s |
| interval between defrost starts | p1 28688 s, p99 28844 s | 14344–43267 s |

Slope thresholds. Baseline 10-min rates are ON −7.2 ± 1.0 K/h, OFF +3.8 ± 0.9 and defrost +8.5 ± 0.9. With the
detector's own 10-min least-squares slope (constant reported state, development baselines, 47 000 windows) the
observed ranges are:

| Reported state | Min | Max | Threshold | Margin |
|---|---|---|---|---|
| compressor ON | −8.59 K/h | **−5.55 K/h** | rising > +1 K/h | 6.5 K/h |
| compressor OFF | **+2.38 K/h** | +5.57 K/h | falling < −1 K/h | 3.4 K/h |
| compressor OFF | | **+5.57 K/h** | defrost-like > +7 K/h | 1.4 K/h |
| defrost | **+7.26 K/h** | +9.97 K/h | (defrost reported: not checked) | |

Power: the baseline levels are exactly 5 / 105 / 305 W, at least 100 W apart. ±25 W separates them with room for a
real meter's error (a 10 % meter error is tolerated, see the unit test). Two consecutive steps are needed, so a
single late or out-of-order sample never alerts.

### Abnormal compressor cycle experiments

New simulator fault override `Controller.force_short_cycle(start_s, duration_s, on_s, off_s)` (scenario fault
type `short_cycle`, see `docs/attack_framework.md`). It models a chattering relay or failed protection timer: the
compressor is switched ON/OFF alternately, ignoring the thermostat and the minimum ON/OFF times. It is a PHYSICAL
fault with no attack. Ground truth: a `scenario_fault` row in `labels.csv` with the steps it actually ran, and the
true switching in `compressor_actual` of `ground_truth.csv`.

| Experiment | Split | Fault |
|---|---|---|
| `fault-shortcycle-fast-001` | development | ON 60 s / OFF 60 s for 1 sim-h from 2 h (protection bypassed; 60 switches/h) |
| `fault-shortcycle-slow-001` | development | ON 240 s / OFF 300 s for 2 sim-h from 3 h. **Respects** the min ON (180 s) / OFF (300 s) protection: the subtle case |
| `fault-shortcycle-eval-001` | **evaluation (held out)** | ON 90 s / OFF 150 s for 90 sim-min, baseline-004 config / seed 2001. Generated for Task 3.7, never replayed here |

The stuck-heater fault of `control-fault-001` (defrost for 90 min, Part 2) is a second kind of abnormal cycle and is
included in the results.

### Development results

`python -m pc.analysis.defense2_dev_replay`, run on the Pi (DB time window of each experiment, live config).
Alerts are classified in **simulated time** against the labelled windows (attack, ground-truth override,
scenario fault). "After" = within 2 sim-h after a window (the fridge recovering). Full table:
`experiments/results/defense2/dev_replay.md`. All data SIMULATED.

**False positives: 0** in 264 sim-h of event-free data (control-001 + the Part 1 development baselines
baseline-001..003, rooms at 20/22/25 °C, including start-up). **0** outside any labelled window in all 23 development
recordings (435 sim-h, including the Task 3.5 energy experiment).

| Experiment | Alerts inside the window (first alert, sim-s after window start) | After (recovery) |
|---|---|---|
| **fault-shortcycle-fast-001** (ON/OFF 60 s) | on_too_short (70 s), off_too_short (130 s), excessive_switching (310 s) | excessive_switching |
| **fault-shortcycle-slow-001** (ON 240 / OFF 300 s, protection respected) | on_too_short (250 s), off_too_short (550 s), excessive_switching (1870 s) | – |
| energy-degraded-001 (Task 3.5: compressor ×0.6 cooling, 26 h) | on_too_long ×3 (the weak compressor needs > 63 min ON) | – |
| control-fault-001 (stuck heater 90 min) | defrost_too_long (1810 s) | on_too_long (recovery pull-down) |
| **ctrl-cool-energy-honest** | heater_power_unreported (**20 s**), defrost_like_rise_unreported (380 s), on_but_rising (610 s), on_too_long (3780 s) | on_too_long |
| **ctrl-cool-energy-fake** | defrost_like_rise_unreported (**380 s**), on_but_rising (600 s), on_too_long (3780 s) | on_too_long |
| **ctrl-freeze-energy-honest** | heater_power_unreported (**20 s**), defrost_like_rise_unreported (390 s), off_too_long (3820 s) | on_too_long |
| **ctrl-freeze-energy-fake** | defrost_like_rise_unreported (**380 s**), off_too_long (3820 s) | on_too_long |
| replay-* / spoof-hide-fault-sub (stuck-heater fault underneath) | defrost_too_long; replay-refreshed / spoof-hide-fault-sub also on_but_rising / off_but_falling | – |
| spoof-const-abnormal-inject / -sub, spoof-offset-sub, spoof-const-plausible-sub | state_consistency (trend vs reported state; the substitute spoofs only at the step where the spoof starts) | some at the step where the spoof ends |
| spoof-const-plausible-inject-naive / -smart, spoof-drift-sub | – (inside the window) | drift: at the end step |

Controller manipulation is detected in all four variants. With honest energy it takes 2 steps (the power doesn't
match the reported state). With falsified energy it takes ~6 sim-min: the temperature warms at a defrost-like rate
while defrost is reported OFF. Both abnormal-cycle experiments raise traceable `cycle_anomaly` alerts with the
segment durations and switch counts as evidence. The held-out `fault-shortcycle-eval-001` was generated and verified
(`verify_attacks`), but not replayed: it is left for Task 3.7.

Live: `coldchain-detect` runs Defense 2 since 2026-12-01 02:06 UTC.

### Limitations

* **Simulated data only.** The bounds describe the simulated appliance (one thermal model, 20–25 °C rooms). A real
  fridge needs its own baseline. Cycle lengths change with room temperature, door openings and load, and the ×0.5 /
  ×1.5 margins were not tested outside 20–25 °C.
* The **defrost-like slope** has the smallest margin (1.4 K/h above the fastest normal OFF warm-up). In a much
  hotter room (≈ 30 °C or more) the normal OFF warm-up approaches 7 K/h, and `defrost_like_rise_unreported` could
  fire on normal OFF periods.
* **State consistency needs honest physics.** A spoof that changes the temperature *and* the controller state *and*
  the power consistently, following the thermal model, is not detected. Defense 2 compares topics against each
  other, so an attacker who controls all of them can keep them consistent. Spoofs of the temperature alone raise
  `state_consistency` only when they create a trend the reported state can't explain (see the spoofing rows above).
  A constant plausible spoof (flat 4 °C) has a slope of ~0. Injected (interleaved) and slowly drifting spoofs stay
  inside every bound; a substitute spoof is only seen at the step where it starts or ends.
* Detection delays are bounded by the features: the slope needs 10 sim-min, `on_too_long` / `off_too_long` fire only
  after 63 / 76 min, and a short segment is judged when it ends.
* **Reference-coupled runs** (Task 3.2) feed the room temperature (~25 °C) into the simulated fridge. The simulated
  compressor stays ON and can't cool the room, so Defense 2 reports `on_too_long` and, when the room warms,
  `on_but_rising`. These alerts are correct (that is what a failed compressor looks like), but they come from the
  coupling, not from an attack.
* State is kept in memory per run (≤ 200 runs) and not persisted across service restarts. After a restart, the
  first segment of each run is censored again.

## Defense 3: energy consumption anomaly detection (Task 3.5)

Code: `raspberry_pi/detection/energy_monitor.py` (detector `energy_monitor`). Tests:
`raspberry_pi/tests/test_energy_monitor.py` (energy calculations and every alert type) and
`pc/tests/test_degraded_fault.py` (simulator fault). Normal energy comes from `datasets/processed/energy_baseline.json`,
written by `python -m pc.analysis.energy_baseline` from the **development** baselines only (Pi-received telemetry,
264 sim-h). The Pi deploy copies it, and a test recomputes every limit from it.

The detector works per `run_id` in simulated time and uses only REPORTED telemetry received by the Pi.

| Alert type (severity) | Kind | Rule |
|---|---|---|
| `energy_telemetry_invalid` (high/medium) | `cumulative_decrease` | `energy_wh_cumulative` went down within a run |
| | `integration_mismatch` | ΔE ≠ `power_w` × Δt / 3600 between consecutive messages (tolerance 0.0005 Wh + 1 %). A sample describes the step (t − dt, t]. Over a gap of missing messages only the bound 0 ≤ ΔE ≤ 1000 W × Δt is checked. A unit hint is added when ΔE / (P·Δt) is 1000 (mWh) or 3600 (J) within 1 % |
| | `power_out_of_range` | `power_w` < 0 or > 1000 W |
| `power_state_mismatch` (high) | `measured_<level>` | measured power level (standby 5 / compressor 105 / heater 305 W, ±25 W) ≠ the level implied by the reported compressor/defrost state of the same step, 2 steps in a row |
| `high_consumption` (high) | `window_1h` | energy of the last sim-hour > 214.58 Wh |
| `continuous_consumption` (high) | `sustained_power` | power > 30 W (compressor or heater running) without a break for > 4962.5 s (83 min) |
| `energy_accumulation` (medium) | `window_6h` / `window_24h` | energy of the last 6 sim-h > 513.89 Wh, or of the last sim-day > 1877.43 Wh |

**Correlated evidence.** Every alert carries the feature, its limit and a `context`: the reported compressor/defrost
state, the last 6 controller transitions (sim time and new state), and the primary temperature now, one hour ago,
and its min/max over the last hour. A kind re-alerts at most once per sim-hour per run. Old or replayed energy samples
(sim time not increasing) are ignored. Rolling windows are evaluated only when the sample exactly W earlier exists
(complete windows).

`power_state_mismatch` repeats the power check of Defense 2 (`state_consistency`) from the energy side, as the task
asks. Both stay enabled because they are isolated detectors and either can be switched off on its own.

### Thresholds and why

| Feature | Development baselines (264 sim-h, 20–25 °C) | Limit |
|---|---|---|
| energy, last 1 h | mean 54, p99.9 170.0, **max 171.67 Wh** (a full defrost + recovery) | 1.25 × max = **214.58 Wh** |
| energy, last 6 h | mean 322, p99.9 408.6, **max 411.11 Wh** | **513.89 Wh** |
| energy, last 24 h | mean 1269, p99.9 1496.4, **max 1501.94 Wh** (25 °C room) | **1877.43 Wh** |
| longest stretch with power > 30 W | p99 3615, **max 3970 s** (defrost directly followed by the recovery ON) | **4962.5 s** |
| ΔE − P·Δt / 3600 | ±0.0001 Wh (4-decimal rounding only) | 0.0005 Wh + 1 % |
| power levels | exactly 5 / 105 / 305 W | ±25 W |

Why **max × 1.25** and not mean ± k·std or a percentile: the 1 h energy is bimodal (with or without a defrost; mean
54, max 172 Wh), so mean ± k·std describes neither mode. An upper percentile is exceeded in normal operation by
construction (p99.9 → about 16 sim-min above the limit every 264 h). Energy grows about 4 % per K of room temperature
(1235 Wh/day at 20 °C, 1478 Wh/day at 25 °C), so the ×1.25 margin covers rooms up to about 30 °C.

### Abnormal energy consumption experiments

New simulator fault override `Refrigerator.force_degraded_compressor(start_s, duration_s, power_factor,
cooling_factor)` (scenario fault type `degraded_compressor`): while running, the compressor draws power_factor × its
rated power and delivers cooling_factor × its rated cooling (worn compressor, refrigerant loss, iced evaporator). The
thermostat still controls it, so it runs longer. It is a PHYSICAL fault with no attack. Ground truth: a
`scenario_fault` row in `labels.csv` (steps it actually ran) and the true `power_w` / `compressor_actual` in
`ground_truth.csv`.

| Experiment | Split | Fault |
|---|---|---|
| `energy-degraded-001` | development | ×1.15 power (120 W, **inside** the 25 W power tolerance), ×0.6 cooling, 4 h → 30 h. The temperature stays at 3–6.6 °C: only the energy shows the fault |
| `energy-degraded-eval-001` | **evaluation (held out)** | ×1.2 power, ×0.5 cooling, 6 h → 30 h, baseline-004 config / seed 2001. Generated for Task 3.7, never replayed here |

The stuck-heater fault of `control-fault-001` (90-min defrost, Part 2) is the second designed energy anomaly.

Offline check while choosing the fault (simulator, no MQTT, baseline-001 config): a milder ×1.1 power / ×0.7
cooling fault reaches 512 Wh / 6 h and 1848 Wh / day, just below the limits. Only `continuous_consumption`
(5410 s) would catch it. This is the approximate detection limit of the energy statistics.

### Development results

`python -m pc.analysis.defense3_dev_replay` (same procedure as Defense 2: Pi replay per experiment, classification
in sim time). An alert on a rolling window counts as caused by an event while its window still overlaps the event.
Full table: `experiments/results/defense3/dev_replay.md`. All data SIMULATED.

**False positives: 0** in 264 sim-h of event-free data (control-001 + baseline-001..003, including start-up).
**0** outside any labelled window in all 23 development recordings (435 sim-h).

| Experiment | Alerts inside the window (first alert, sim-s after window start) | After the window |
|---|---|---|
| **energy-degraded-001** | continuous_consumption (10 440 s), energy_accumulation 6 h (15 500 s), 24 h (72 010 s: the first complete sim-day of the run) | (fault lasts to the run end) |
| **control-fault-001** (stuck heater) | high_consumption 1 h (2350 s), continuous_consumption (4970 s) | high_consumption, continuous_consumption, energy_accumulation 6 h (recovery) |
| ctrl-cool-energy-honest / ctrl-freeze-energy-honest | **power_state_mismatch** heater level (**20 s**), high_consumption (2340 s), continuous_consumption (4970 s) | same kinds during recovery |
| ctrl-cool-energy-fake | continuous_consumption (4970 s: the falsified 105 W never stops), **integration_mismatch** + high_consumption at the attack end (5400 s) | continuous_consumption |
| ctrl-freeze-energy-fake | **integration_mismatch** + high_consumption at the attack end (5400 s) only | continuous_consumption |
| replay-* / spoof-hide-fault-sub (stuck heater underneath) | high_consumption, continuous_consumption | energy_accumulation 6 h (hide-fault) |
| temperature spoofs, short-cycle faults | – (energy unchanged) | – |

Falsified energy telemetry is consistent inside the attack window, so it is invisible there (freeze variant, 5 W
reported). When the attack stops, the cumulative energy jumps back to the device's true count (+300 / +450 Wh in one
10 s step), and `integration_mismatch` exposes the tampering afterwards, with ΔE and the expected value as evidence.

Live: `coldchain-detect` runs Defense 3 since 2026-12-01 02:39 UTC.

### Limitations

* **Simulated data only.** The limits describe the simulated fridge in 20–25 °C rooms. A real fridge needs its own
  baseline, and energy depends strongly on room temperature, door openings and load.
* **Detection is slow for gradual faults.** The degraded compressor is found after ~3–4 sim-h, and the daily check
  needs a full day of data in the run. Faults milder than about ×1.1 power / ×0.7 cooling stay below every limit.
* **Consistent falsification is not detected while it lasts.** An attacker who reports power and cumulative energy
  consistently (low power, matching increments) is only seen when the falsification stops, or by the other defenses
  (temperature trend, Defense 2). If the attacker keeps the falsified counter forever, Defense 3 alone never sees it.
* `power_state_mismatch` needs honest controller telemetry *or* honest energy telemetry. An attacker who controls
  both can keep them consistent (same limitation as Defense 2).
* kWh-scaled telemetry (factor 1/1000) is detected as `integration_mismatch`, but not labelled as a unit error
  (the 4-decimal rounding destroys the ratio).
* State is in memory per run (≤ 200 runs, ~25 h of samples each), and the windows restart after a service restart.
