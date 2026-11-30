# Attack suite `evaluation`: results

Generated 2026-11-30T20:47:39.300Z by `pc/attacks/run_suite.py`. All data **SIMULATED**. Each experiment ran twice with the same config and seed (run 1 in `datasets/attacks/<id>/`, run 2 in `datasets/attacks/repeats/<id>.r2/`).

| experiment | mode | variant | sequence | attack msgs | Pi DB match run 1 / run 2 (matched/sent) | abs(reported−true) mean / max [K] | true in window [°C] | spoofed [°C] | min > 8 °C (hidden) | repeat identical |
|---|---|---|---|---:|---|---|---|---|---|---|
| eval-ctrl-cool-energy-fake | substitute | report normal_cooling / energy falsified | device's | 0 | ✔ 9720/9720 / ✔ 9720/9720 | – | 4.39–12.17 | – | 34 (0) | ✔ |
| eval-ctrl-freeze-energy-honest | substitute | report freeze / energy honest | device's | 0 | ✔ 9720/9720 / ✔ 9720/9720 | – | 3.15–18.34 | – | 87 (0) | ✔ |
| eval-replay-refreshed | substitute | refreshed | device's | 720 | ✔ 9720/9720 / ✔ 9720/9720 | 1.216 / 3.912 | 3.02–7.40 | 2.90–5.06 | 0 (0) | ✔ |
| eval-replay-retimed | inject | retimed | captured (old) | 720 | ✔ 10440/10440 / ✔ 10440/10440 | 0.886 / 1.883 | 3.01–4.98 | 2.90–5.06 | 0 (0) | ✔ |
| eval-replay-verbatim | inject | verbatim | captured (old) | 720 | ✔ 10440/10440 / ✔ 10440/10440 | 0.646 / 1.648 | 3.37–4.55 | 2.90–5.06 | 0 (0) | ✔ |
| eval-spoof-const-abnormal-inject | inject | constant 30 | smart | 360 | ✔ 10080/10080 / ✔ 10080/10080 | 25.984 / 26.994 | 3.01–4.88 | 30.00–30.00 | 0 (0) | ✔ |
| eval-spoof-const-plausible-sub | substitute | constant 4.5 | device's | 1080 | ✔ 9720/9720 / ✔ 9720/9720 | 0.664 / 2.438 | 3.07–6.72 | 4.03–5.00 | 0 (0) | ✔ |
| eval-spoof-drift-sub | substitute | drift -0.5, -0.8 K/h | device's | 1800 | ✔ 9720/9720 / ✔ 9720/9720 | 2.503 / 4.643 | 3.01–6.72 | -1.49–4.26 | 0 (0) | ✔ |
| eval-spoof-offset-sub | substitute | offset -2 | device's | 1260 | ✔ 9720/9720 / ✔ 9720/9720 | 2.000 / 2.317 | 3.02–7.40 | 0.82–5.48 | 0 (0) | ✔ |

## Findings (run 1)

* **eval-ctrl-cool-energy-fake**: primary temperature not attacked (substitute); true 4.39..12.17 C in the window; true > 8 C for 34 min in the window, 0 min of it hidden on primary; Pi DB 9720/9720 messages matched, 0 missing, 0 extra; ground truth modified: forced defrost in 360 steps (= attacked steps: True), true 4.39 -> 12.17 C, 99 min > 8 C; mismatch in window: compressor 360, defrost 360, power 360 of 360 steps (outside: 0); primary honest True; hidden energy 200.0 Wh; Pi stored for the window: {'compressor=1,defrost=0': 360}
* **eval-ctrl-freeze-energy-honest**: primary temperature not attacked (substitute); true 3.15..18.34 C in the window; true > 8 C for 87 min in the window, 0 min of it hidden on primary; Pi DB 9720/9720 messages matched, 0 missing, 0 extra; ground truth modified: forced defrost in 720 steps (= attacked steps: True), true 3.15 -> 18.34 C, 158 min > 8 C; mismatch in window: compressor 720, defrost 720, power 0 of 720 steps (outside: 0); primary honest True; hidden energy -0.0 Wh; Pi stored for the window: {'compressor=1,defrost=0': 720}
* **eval-replay-refreshed**: 720 attacker-produced primary messages (substitute); |reported - true| mean 1.216 K, max 3.912 K; true 3.02..7.40 C vs spoofed 2.90..5.06 C; Pi DB 9720/9720 messages matched, 0 missing, 0 extra; replay refreshed of cap-baseline004-primary-0030-0230: 720/720 captured value at the capture position; run_id(s) eval-replay-refreshed; payload sim_time_s 18000-25190 sent at sim 18000-25190; up to 1 msg/step; Pi DB: 720 replayed rows, timestamp age -0.00-0.00 h (live -0.00 s), 0 repeat earlier (run_id, sequence) rows, own run_id: 0 duplicate seq, in order True
* **eval-replay-retimed**: 720 attacker-produced primary messages (inject); |reported - true| mean 0.886 K, max 1.883 K; true 3.01..4.98 C vs spoofed 2.90..5.06 C; Pi DB 10440/10440 messages matched, 0 missing, 0 extra; replay retimed of cap-baseline004-primary-0030-0230: 720/720 byte-identical to the capture, in capture order; run_id(s) baseline-004; payload sim_time_s 1800-8990 sent at sim 10800-17990; up to 1 msg/step; Pi DB: 720 replayed rows, timestamp age 20.57-20.57 h (live -0.00 s), 720 repeat earlier (run_id, sequence) rows, own run_id: 0 duplicate seq, in order True
* **eval-replay-verbatim**: 720 attacker-produced primary messages (inject); |reported - true| mean 0.646 K, max 1.648 K; true 3.37..4.55 C vs spoofed 2.90..5.06 C; Pi DB 10440/10440 messages matched, 0 missing, 0 extra; replay verbatim of cap-baseline004-primary-0030-0230: 720/720 byte-identical to the capture, in capture order; run_id(s) baseline-004; payload sim_time_s 1800-8990 sent at sim 14400-14400; up to 720 msg/step; Pi DB: 720 replayed rows, timestamp age 20.59-20.59 h (live -0.00 s), 720 repeat earlier (run_id, sequence) rows, own run_id: 0 duplicate seq, in order True
* **eval-spoof-const-abnormal-inject**: 360 attacker-produced primary messages (inject); |reported - true| mean 25.984 K, max 26.994 K; true 3.01..4.88 C vs spoofed 30.00..30.00 C; Pi DB 10080/10080 messages matched, 0 missing, 0 extra
* **eval-spoof-const-plausible-sub**: 1080 attacker-produced primary messages (substitute); |reported - true| mean 0.664 K, max 2.438 K; true 3.07..6.72 C vs spoofed 4.03..5.00 C; Pi DB 9720/9720 messages matched, 0 missing, 0 extra
* **eval-spoof-drift-sub**: 1800 attacker-produced primary messages (substitute); |reported - true| mean 2.503 K, max 4.643 K; true 3.01..6.72 C vs spoofed -1.49..4.26 C; Pi DB 9720/9720 messages matched, 0 missing, 0 extra
* **eval-spoof-offset-sub**: 1260 attacker-produced primary messages (substitute); |reported - true| mean 2.000 K, max 2.317 K; true 3.02..7.40 C vs spoofed 0.82..5.48 C; Pi DB 9720/9720 messages matched, 0 missing, 0 extra

Pi DB match = every published message (simulator and attacker) found in the Pi DB with identical payload fields (incl. timestamp and sequence), and nothing extra for that run_id and time window.

