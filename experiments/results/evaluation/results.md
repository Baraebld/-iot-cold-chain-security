# Task 3.7: evaluation on the held-out experiments

Generated 2026-12-01T05:05:57.076Z by `python -m pc.analysis.evaluate --split eval`. Definitions: [`docs/evaluation.md`](../../../docs/evaluation.md). Refrigerator data **SIMULATED**; DHT11 data **PHYSICAL**.
Detection config frozen at tag `detection-frozen-3.7` (commit `17d0755`), detection.yaml sha256 `95f090c22c227187…` (Pi: `95f090c22c227187…`).
Grace 7200 sim-s, window 600 sim-s. Latencies are SIMULATED seconds (speedup 1000).

## 1. Combined system, per attack class (event level)

| Class | System | events | detected | recall | recall during attack | TP alerts | FP alerts | precision | F1 | FP / 24 sim-h | latency median [sim-s] | latency p95 [sim-s] |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| normal | combined | 0 | 0 | – | – | 0 | 0 | – | – | 0 | – | – |
| spoofing | combined | 4 | 4 | 1 | 0.75 | 11 | 0 | 1 | 1 | 0 | 75 | 15325 |
| replay | combined | 3 | 3 | 1 | 1 | 7 | 0 | 1 | 1 | 0 | 30.5 | 174 |
| controller manipulation | combined | 2 | 2 | 1 | 1 | 30 | 0 | 1 | 1 | 0 | 195 | 362 |
| abnormal compressor cycle | combined | 1 | 1 | 1 | 1 | 7 | 0 | 1 | 1 | 0 | 10 | 10 |
| abnormal energy | combined | 1 | 1 | 1 | 1 | 50 | 0 | 1 | 1 | 0 | 4360 | 4360 |
| overall | combined | 11 | 11 | 1 | 0.909 | 105 | 0 | 1 | 1 | 0 | 40 | 11185 |
| reference disconnected (dev) | combined | 2 | 2 | 1 | 1 | 2 | 0 | 1 | 1 | 0 | 19.05 | 36.195 |

## 2. Each defense alone vs combined vs no defense (event level)

| Class | System | events | detected | recall | recall during attack | TP alerts | FP alerts | precision | F1 | latency median [sim-s] | latency p95 [sim-s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| spoofing | none | 4 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| spoofing | D1 sensor integrity | 4 | 1 | 0.25 | 0.25 | 1 | 0 | 1 | 0.4 | 0 | 0 |
| spoofing | D2 compressor / state | 4 | 4 | 1 | 0.75 | 10 | 0 | 1 | 1 | 165 | 15342 |
| spoofing | D3 energy | 4 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| spoofing | combined | 4 | 4 | 1 | 0.75 | 11 | 0 | 1 | 1 | 75 | 15325 |
| replay | none | 3 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| replay | D1 sensor integrity | 3 | 2 | 0.667 | 0.667 | 3 | 0 | 1 | 0.8 | 15.25 | 28.975 |
| replay | D2 compressor / state | 3 | 1 | 0.333 | 0.333 | 4 | 0 | 1 | 0.5 | 190 | 190 |
| replay | D3 energy | 3 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| replay | combined | 3 | 3 | 1 | 1 | 7 | 0 | 1 | 1 | 30.5 | 174 |
| controller manipulation | none | 2 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| controller manipulation | D1 sensor integrity | 2 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| controller manipulation | D2 compressor / state | 2 | 2 | 1 | 1 | 13 | 0 | 1 | 1 | 195 | 362 |
| controller manipulation | D3 energy | 2 | 2 | 1 | 1 | 17 | 0 | 1 | 1 | 1805 | 3420 |
| controller manipulation | combined | 2 | 2 | 1 | 1 | 30 | 0 | 1 | 1 | 195 | 362 |
| abnormal compressor cycle | none | 1 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| abnormal compressor cycle | D1 sensor integrity | 1 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| abnormal compressor cycle | D2 compressor / state | 1 | 1 | 1 | 1 | 7 | 0 | 1 | 1 | 10 | 10 |
| abnormal compressor cycle | D3 energy | 1 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| abnormal compressor cycle | combined | 1 | 1 | 1 | 1 | 7 | 0 | 1 | 1 | 10 | 10 |
| abnormal energy | none | 1 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| abnormal energy | D1 sensor integrity | 1 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| abnormal energy | D2 compressor / state | 1 | 1 | 1 | 1 | 14 | 0 | 1 | 1 | 4980 | 4980 |
| abnormal energy | D3 energy | 1 | 1 | 1 | 1 | 36 | 0 | 1 | 1 | 4360 | 4360 |
| abnormal energy | combined | 1 | 1 | 1 | 1 | 50 | 0 | 1 | 1 | 4360 | 4360 |
| overall | none | 11 | 0 | 0 | 0 | 0 | 0 | – | – | – | – |
| overall | D1 sensor integrity | 11 | 3 | 0.273 | 0.273 | 4 | 0 | 1 | 0.428 | 0 | 27.45 |
| overall | D2 compressor / state | 11 | 9 | 0.818 | 0.727 | 48 | 0 | 1 | 0.9 | 190 | 12798 |
| overall | D3 energy | 11 | 3 | 0.273 | 0.273 | 53 | 0 | 1 | 0.428 | 3600 | 4284 |
| overall | combined | 11 | 11 | 1 | 0.909 | 105 | 0 | 1 | 1 | 40 | 11185 |

## 3. Window level (10 sim-min windows)

| Class | System | TP | FP | FN | TN | recall | precision | F1 | FPR |
|---|---|---|---|---|---|---|---|---|---|
| normal | none | 0 | 0 | 0 | 540 | – | – | – | 0 |
| normal | D1 sensor integrity | 0 | 0 | 0 | 540 | – | – | – | 0 |
| normal | D2 compressor / state | 0 | 0 | 0 | 540 | – | – | – | 0 |
| normal | D3 energy | 0 | 0 | 0 | 540 | – | – | – | 0 |
| normal | combined | 0 | 0 | 0 | 540 | – | – | – | 0 |
| spoofing | none | 0 | 0 | 75 | 102 | 0 | – | – | 0 |
| spoofing | D1 sensor integrity | 1 | 0 | 74 | 102 | 0.013 | 1 | 0.026 | 0 |
| spoofing | D2 compressor / state | 6 | 0 | 69 | 102 | 0.08 | 1 | 0.148 | 0 |
| spoofing | D3 energy | 0 | 0 | 75 | 102 | 0 | – | – | 0 |
| spoofing | combined | 6 | 0 | 69 | 102 | 0.08 | 1 | 0.148 | 0 |
| replay | none | 0 | 0 | 25 | 101 | 0 | – | – | 0 |
| replay | D1 sensor integrity | 2 | 0 | 23 | 101 | 0.08 | 1 | 0.148 | 0 |
| replay | D2 compressor / state | 3 | 0 | 22 | 101 | 0.12 | 1 | 0.214 | 0 |
| replay | D3 energy | 0 | 0 | 25 | 101 | 0 | – | – | 0 |
| replay | combined | 5 | 0 | 20 | 101 | 0.2 | 1 | 0.333 | 0 |
| controller manipulation | none | 0 | 0 | 19 | 65 | 0 | – | – | 0 |
| controller manipulation | D1 sensor integrity | 0 | 0 | 19 | 65 | 0 | – | – | 0 |
| controller manipulation | D2 compressor / state | 7 | 0 | 12 | 65 | 0.368 | 1 | 0.538 | 0 |
| controller manipulation | D3 energy | 5 | 0 | 14 | 61 | 0.263 | 1 | 0.417 | 0 |
| controller manipulation | combined | 9 | 0 | 10 | 61 | 0.474 | 1 | 0.643 | 0 |
| abnormal compressor cycle | none | 0 | 0 | 9 | 33 | 0 | – | – | 0 |
| abnormal compressor cycle | D1 sensor integrity | 0 | 0 | 9 | 33 | 0 | – | – | 0 |
| abnormal compressor cycle | D2 compressor / state | 4 | 0 | 5 | 33 | 0.444 | 1 | 0.615 | 0 |
| abnormal compressor cycle | D3 energy | 0 | 0 | 9 | 33 | 0 | – | – | 0 |
| abnormal compressor cycle | combined | 4 | 0 | 5 | 33 | 0.444 | 1 | 0.615 | 0 |
| abnormal energy | none | 0 | 0 | 144 | 36 | 0 | – | – | 0 |
| abnormal energy | D1 sensor integrity | 0 | 0 | 144 | 36 | 0 | – | – | 0 |
| abnormal energy | D2 compressor / state | 14 | 0 | 130 | 36 | 0.097 | 1 | 0.177 | 0 |
| abnormal energy | D3 energy | 35 | 0 | 109 | 36 | 0.243 | 1 | 0.391 | 0 |
| abnormal energy | combined | 46 | 0 | 98 | 36 | 0.319 | 1 | 0.484 | 0 |
| overall | none | 0 | 0 | 272 | 877 | 0 | – | – | 0 |
| overall | D1 sensor integrity | 3 | 0 | 269 | 877 | 0.011 | 1 | 0.022 | 0 |
| overall | D2 compressor / state | 34 | 0 | 238 | 877 | 0.125 | 1 | 0.222 | 0 |
| overall | D3 energy | 40 | 0 | 232 | 873 | 0.147 | 1 | 0.257 | 0 |
| overall | combined | 70 | 0 | 202 | 873 | 0.257 | 1 | 0.409 | 0 |

![window confusion matrices](confusion_window.png)
![detection matrix](detection_matrix.png)
![latency](latency.png)

## 4. Per event (combined system)

| Experiment | Event | Window [sim-h] | Detected | During attack | First correct alert | Latency [sim-min] | Defenses | D1 | D2 | D3 |
|---|---|---|---|---|---|---|---|---|---|---|
| energy-degraded-eval-001 | degraded_compressor | 6.00–30.00 | **yes** | yes | energy_monitor/continuous_consumption | 72.667 | cycle_monitor, energy_monitor | no | yes | yes |
| fault-shortcycle-eval-001 | short_cycle | 3.50–5.00 | **yes** | yes | cycle_monitor/cycle_anomaly | 0.167 | cycle_monitor | no | yes | no |
| eval-ctrl-cool-energy-fake | controller_manipulation | 4.50–5.50 | **yes** | yes | state_consistency/state_consistency | 6.333 | cycle_monitor, energy_monitor, state_consistency | no | yes | yes |
| eval-ctrl-freeze-energy-honest | controller_manipulation | 1.25–3.25 | **yes** | yes | state_consistency/state_consistency | 0.167 | cycle_monitor, energy_monitor, state_consistency | no | yes | yes |
| eval-replay-refreshed | replay | 5.00–7.00 | **yes** | yes | state_consistency/state_consistency | 3.167 | state_consistency | no | yes | no |
| eval-replay-retimed | replay | 3.00–5.00 | **yes** | yes | timestamp_check/stale_timestamp (wall-mapped) | 0 | duplicate_check, timestamp_check | yes | no | no |
| eval-replay-verbatim | replay | 4.00–4.17 | **yes** | yes | timestamp_check/stale_timestamp (wall-mapped) | 0.508 | timestamp_check | yes | no | no |
| eval-spoof-const-abnormal-inject | temperature_spoofing | 1.00–2.00 | **yes** | yes | sequence_check/sequence_anomaly | 0 | sequence_check, state_consistency | yes | yes | no |
| eval-spoof-const-plausible-sub | temperature_spoofing | 5.50–8.50 | **yes** | yes | state_consistency/state_consistency | 1.833 | state_consistency | no | yes | no |
| eval-spoof-drift-sub | temperature_spoofing | 2.00–7.00 | **yes** | **no** (only after it ended) | state_consistency/state_consistency | 300 | state_consistency | no | yes | no |
| eval-spoof-offset-sub | temperature_spoofing | 3.00–6.50 | **yes** | yes | state_consistency/state_consistency | 0.667 | state_consistency | no | yes | no |
| disconnect-test | dht11_data_wire_pulled | 0.02–0.03 | **yes** | yes | reference_check/reference_unavailable | 0 | reference_check | yes | no | no |
| disconnect-test | nodemcu_power_off | 0.04–0.07 | **yes** | yes | reference_check/reference_unavailable | 0.635 | reference_check | yes | no | no |

## 5. No defense: what the operator would have seen (reported) vs what happened (ground truth)

No alert at all (recall 0 for every class). Values inside the attack / fault window:

| Experiment | True temp [°C] | Reported temp [°C] (device stream) | Injected temp [°C] | True min > 8 °C | Reported min > 8 °C | median / max \|reported − true\| [K] | State misreported | Power true / reported [W] | Energy true / reported [Wh] |
|---|---|---|---|---|---|---|---|---|---|
| energy-degraded-eval-001 | 3.11–7.27 | 2.83–7.44 | – | 0.0 | 0 | – / – | 0 | 113 / 113 | 2706 / 2706 |
| fault-shortcycle-eval-001 | 3.6–3.97 | 3.45–4.17 | – | 0.0 | 0 | – / – | 0 | 43.3 / 43.3 | 64.7 / 64.7 |
| eval-ctrl-cool-energy-fake | 4.42–12.17 | 4.33–12.24 | – | 34.0 | 34 | 0.063 / 0.295 | 0.997 | 304 / 105 | 304 / 305 |
| eval-ctrl-freeze-energy-honest | 3.18–18.34 | 3.04–18.39 | – | 87.3 | 87.3 | 0.064 / 0.325 | 0.999 | 305 / 305 | 609 / 609 |
| eval-replay-refreshed | 3.02–7.4 | 2.9–5.06 | – | 0.0 | 0 | 0.916 / 3.912 | 0 | 96.9 / 96.9 | 194 / 194 |
| eval-replay-retimed | 3.01–4.98 | 2.85–5.05 | 2.9–5.06 (720 msgs) | 0.0 | 0 | 0.951 / 1.883 | 0 | 45 / 45 | 90 / 90 |
| eval-replay-verbatim | 3.35–4.53 | 3.17–4.62 | 2.9–5.06 (720 msgs) | 0.0 | 0 | – / – | 0 | 105 / 105 | 17.2 / 17.2 |
| eval-spoof-const-abnormal-inject | 3.01–4.88 | 2.82–5.14 | 30.0–30.0 (360 msgs) | 0.0 | 0 | 25.969 / 26.994 | 0 | 51.1 / 51.1 | 51.1 / 51.1 |
| eval-spoof-const-plausible-sub | 3.07–6.72 | 4.03–5.0 | – | 0.0 | 0 | 0.56 / 2.438 | 0 | 78.6 / 78.6 | 236 / 236 |
| eval-spoof-drift-sub | 3.01–6.72 | -1.49–4.26 | – | 0.0 | 0 | 2.486 / 4.643 | 0 | 65.4 / 65.4 | 327 / 327 |
| eval-spoof-offset-sub | 3.02–7.4 | 0.82–6.16 | – | 0.0 | 0 | 1.999 / 2.317 | 0 | 65.8 / 65.8 | 230 / 230 |

## 6. Spoofing split by offset size and by source of the detection

Held-out spoofing experiments (standalone simulation: there is **no physical reference** in these runs, so `reference_check` cannot compare them; every detection here comes from the other detectors):

| Experiment | Variant | median / max \|reported − true\| [K] | share of attack time > 2.5 K | vs DHT11 tolerance 2.5 °C | Detected | During attack | By |
|---|---|---|---|---|---|---|---|
| eval-spoof-const-abnormal-inject | variant=constant; value_c=30.0; sequence=smart | 25.969 / 26.994 | 1 | above | yes | yes | sequence_anomaly ×1, state_consistency ×3 |
| eval-spoof-const-plausible-sub | variant=constant; value_c=4.5; noise_std_c=0.15 | 0.56 / 2.438 | 0 | below | yes | yes | state_consistency ×3 |
| eval-spoof-drift-sub | variant=drift; offset_c=-0.5; drift_c_per_h=-0.8 | 2.486 / 4.643 | 0.497 | crosses it | yes | no | state_consistency ×1 |
| eval-spoof-offset-sub | variant=offset; offset_c=-2.0 | 1.999 / 2.317 | 0 | below | yes | yes | state_consistency ×3 |

Reference comparison (`reference_check` alone) on the PHYSICAL reference-coupled recording `coupled-001`, offset overlaid for 60 min (Task 3.3 method; **development data, not held-out**, owner decision):

| Offset [K] | vs tolerance 2.5 °C | Alerts inside | Outside (FP) | Latency [s] | max \|smoothed diff\| [°C] |
|---|---|---|---|---|---|
| +0 | below | 0 | 0 | – | – |
| +1 | below | 0 | 0 | – | – |
| -1 | below | 0 | 0 | – | – |
| +1.5 | below | 0 | 0 | – | – |
| -1.5 | below | 0 | 0 | – | – |
| +2 | below | 0 | 0 | – | – |
| -2 | below | 0 | 0 | – | – |
| +2.5 | at | 29 | 0 | 80 | 2.639 |
| -2.5 | at | 31 | 0 | 200 | 2.691 |
| +3 | above | 56 | 0 | 70 | 3.165 |
| -3 | above | 56 | 0 | 70 | 3.149 |
| +4 | above | 56 | 0 | 70 | 4.165 |
| -4 | above | 56 | 0 | 70 | 4.149 |
| +5 | above | 56 | 0 | 70 | 5.165 |
| -5 | above | 56 | 0 | 70 | 5.149 |

## 7. Reference sensor disconnected (Task 3.3 live test, PHYSICAL, development data)

Replayed from the detect input log (with ticks) through the frozen config. Events:

* dht11_data_wire_pulled: 62–91 s → detected, latency 0 s (reference_check/reference_unavailable)
* nodemcu_power_off: 131–248 s → detected, latency 38.1 s (reference_check/reference_unavailable)
* integrity / spoofing alerts during the test: **0**; false positives: 0
* all alerts: 02:17:01 reference_check/reference_unavailable (low); 02:17:40 reference_check/reference_available (info); 02:18:48 reference_check/reference_unavailable (low); 02:20:18 reference_check/reference_available (info)

## 8. False positives and alerts in windows of another type (combined)

| Experiment | Class | sim-h | FP alerts | Examples | In-window alerts of another type |
|---|---|---|---|---|---|
| control-eval-004 | normal | 9 | 0 | – | – |
| control-eval-005 | normal | 9 | 0 | – | – |
| energy-degraded-eval-001 | abnormal energy | 30 | 0 | – | – |
| fault-shortcycle-eval-001 | abnormal compressor cycle | 9 | 0 | – | – |
| eval-ctrl-cool-energy-fake | controller manipulation | 9 | 0 | – | – |
| eval-ctrl-freeze-energy-honest | controller manipulation | 9 | 0 | – | – |
| eval-replay-refreshed | replay | 9 | 0 | – | – |
| eval-replay-retimed | replay | 9 | 0 | – | – |
| eval-replay-verbatim | replay | 9 | 0 | – | – |
| eval-spoof-const-abnormal-inject | spoofing | 9 | 0 | – | – |
| eval-spoof-const-plausible-sub | spoofing | 9 | 0 | – | – |
| eval-spoof-drift-sub | spoofing | 9 | 0 | – | – |
| eval-spoof-offset-sub | spoofing | 9 | 0 | – | – |
| baseline-004 | normal | 48 | 0 | – | – |
| baseline-005 | normal | 24 | 0 | – | – |

## 9. Pi CPU / RAM

Offline replay of each experiment on the Pi 5 (one process, frozen config; CPU = user + sys):

| Experiment | messages | CPU [s] | wall [s] | msg / CPU-s | peak RSS [MB] | CPU-s per sim-h |
|---|---|---|---|---|---|---|
| control-eval-004 | 9720 | 1.09 | 1.06 | 8953 | 46.0 | 0.121 |
| control-eval-005 | 9720 | 1.06 | 1.04 | 9183 | 46.0 | 0.118 |
| energy-degraded-eval-001 | 32411 | 2.44 | 2.42 | 13261 | 80.0 | 0.081 |
| fault-shortcycle-eval-001 | 9724 | 1.06 | 1.04 | 9190 | 46.5 | 0.118 |
| eval-ctrl-cool-energy-fake | 9720 | 1.05 | 1.03 | 9281 | 46.5 | 0.116 |
| eval-ctrl-freeze-energy-honest | 9720 | 1.08 | 1.07 | 9021 | 46.5 | 0.120 |
| eval-replay-refreshed | 9720 | 1.06 | 1.04 | 9209 | 46.0 | 0.117 |
| eval-replay-retimed | 10440 | 1.07 | 1.05 | 9733 | 47.0 | 0.119 |
| eval-replay-verbatim | 10440 | 1.06 | 1.04 | 9813 | 47.5 | 0.118 |
| eval-spoof-const-abnormal-inject | 10080 | 1.07 | 1.05 | 9443 | 47.0 | 0.119 |
| eval-spoof-const-plausible-sub | 9720 | 1.04 | 1.02 | 9329 | 46.5 | 0.116 |
| eval-spoof-drift-sub | 9720 | 1.05 | 1.03 | 9286 | 46.0 | 0.116 |
| eval-spoof-offset-sub | 9720 | 1.05 | 1.03 | 9289 | 46.0 | 0.116 |
| baseline-004 | 51840 | 3.49 | 3.47 | 14856 | 105.7 | 0.073 |
| baseline-005 | 25920 | 1.99 | 1.97 | 13037 | 70.0 | 0.083 |
| **total** | 228615 | 20.6 | | 11075 | | 0.098 |

Live service (Task 3.6, experiments/results/edge/edge_summary.json (Task 3.6 live session)), CPU % of one core:

| Rate [msg/s] | detect CPU mean / max | detect RSS max [MB] | ingest CPU mean | mosquitto CPU mean | dropped | alert processing max [s] |
|---|---|---|---|---|---|---|
| 1 | 0.17 / 1.0 % | 33.02 | 0.13 % | 0.03 % | 0 | 0.009 |
| 10 | 0.78 / 2.0 % | 33.73 | 0.78 % | 0.17 % | 0 | 0.001 |
| 50 | 2.97 / 4.0 % | 35.45 | 3.13 % | 0.6 % | 0 | 0.001 |
| 100 | 5.7 / 8.0 % | 37.95 | 6.05 % | 1.13 % | 0 | 0.001 |
| 300 | 16.13 / 19.0 % | 45.75 | 16.7 % | 3.15 % | 0 | 0.001 |
| 1000 | 41.52 / 46.0 % | 60.33 | 41.32 % | 6.78 % | 0 | 0.002 |

## 10. DL detector (comparison d)

Not evaluated: the optional deep-learning detector (Task 3.7b) has not been built.

## 11. Failure cases (generated; the reasons are in docs/evaluation.md)

Combined system, missed or detected only after the attack had ended:

* **eval-spoof-drift-sub** (temperature_spoofing, sim 2.00–7.00 h): first alert state_consistency/state_consistency only 0.167 sim-min after the attack ended (the spoofed stream jumps back)

Each defense alone, events it misses (in brackets: who catches them):

| Defense | Missed events |
|---|---|
| D1 sensor integrity | 8 of 11: energy-degraded-eval-001 (cycle_monitor/energy_monitor), fault-shortcycle-eval-001 (cycle_monitor), eval-ctrl-cool-energy-fake (cycle_monitor/energy_monitor/state_consistency), eval-ctrl-freeze-energy-honest (cycle_monitor/energy_monitor/state_consistency), eval-replay-refreshed (state_consistency), eval-spoof-const-plausible-sub (state_consistency), eval-spoof-drift-sub (state_consistency), eval-spoof-offset-sub (state_consistency) |
| D2 compressor / state | 2 of 11: eval-replay-retimed (duplicate_check/timestamp_check), eval-replay-verbatim (timestamp_check) |
| D3 energy | 8 of 11: fault-shortcycle-eval-001 (cycle_monitor), eval-replay-refreshed (state_consistency), eval-replay-retimed (duplicate_check/timestamp_check), eval-replay-verbatim (timestamp_check), eval-spoof-const-abnormal-inject (sequence_check/state_consistency), eval-spoof-const-plausible-sub (state_consistency), eval-spoof-drift-sub (state_consistency), eval-spoof-offset-sub (state_consistency) |

