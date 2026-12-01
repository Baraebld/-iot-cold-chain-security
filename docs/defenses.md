# Defenses on the Raspberry Pi (Part 3)

All detection runs on the Pi, inside the `coldchain-detect` service (`raspberry_pi/detection/`), configured by
`raspberry_pi/config/detection.yaml`. The framework (engine, alert schema, isolation, replay) is described in
`docs/detection_framework.md`. Thresholds were tuned on **development** data only.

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
  reference sensor sits in the same compartment.
* `replay_segment` remembers primary segments across runs. Two runs with the **same seed** produce identical values
  until they diverge, so live, the second one looks like a replay (seen live for fault-shortcycle-slow-001 after
  -fast-001, both seed 1001). The offline replays analyse each experiment on its own and are not affected.
* Duplicate fingerprints, sequence numbers and segments are kept in bounded memory (≈ 46 h). Older repeats are not
  recognised. The state is not persisted across service restarts.
