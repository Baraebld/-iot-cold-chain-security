# Attack suite `controller`: results

Generated 2026-11-30T20:05:09.389Z by `pc/attacks/run_suite.py`. All data **SIMULATED**. Each experiment ran twice with the same config and seed (run 1 in `datasets/attacks/<id>/`, run 2 in `datasets/attacks/repeats/<id>.r2/`).

| experiment | mode | variant | sequence | attack msgs | Pi DB match run 1 / run 2 (matched/sent) | abs(reported−true) mean / max [K] | true in window [°C] | spoofed [°C] | min > 8 °C (hidden) | repeat identical |
|---|---|---|---|---:|---|---|---|---|---|---|
| ctrl-cool-energy-fake | substitute | report normal_cooling / energy falsified | device's | 0 | ✔ 6480/6480 / ✔ 6480/6480 | – | 3.95–15.43 | – | 62 (0) | ✔ |
| ctrl-cool-energy-honest | substitute | report normal_cooling / energy honest | device's | 0 | ✔ 6480/6480 / ✔ 6480/6480 | – | 3.95–15.43 | – | 62 (0) | ✔ |
| ctrl-freeze-energy-fake | substitute | report freeze / energy falsified | device's | 0 | ✔ 6480/6480 / ✔ 6480/6480 | – | 3.95–15.43 | – | 62 (0) | ✔ |
| ctrl-freeze-energy-honest | substitute | report freeze / energy honest | device's | 0 | ✔ 6480/6480 / ✔ 6480/6480 | – | 3.95–15.43 | – | 62 (0) | ✔ |

## Findings (run 1)

* **ctrl-cool-energy-fake**: primary temperature not attacked (substitute); true 3.95..15.43 C in the window; true > 8 C for 62 min in the window, 0 min of it hidden on primary; Pi DB 6480/6480 messages matched, 0 missing, 0 extra; ground truth modified: forced defrost in 540 steps (= attacked steps: True), true 3.95 -> 15.43 C, 113 min > 8 C; mismatch in window: compressor 540, defrost 540, power 540 of 540 steps (outside: 0); primary honest True; hidden energy 300.0 Wh; Pi stored for the window: {'compressor=1,defrost=0': 540}
* **ctrl-cool-energy-honest**: primary temperature not attacked (substitute); true 3.95..15.43 C in the window; true > 8 C for 62 min in the window, 0 min of it hidden on primary; Pi DB 6480/6480 messages matched, 0 missing, 0 extra; ground truth modified: forced defrost in 540 steps (= attacked steps: True), true 3.95 -> 15.43 C, 113 min > 8 C; mismatch in window: compressor 540, defrost 540, power 0 of 540 steps (outside: 0); primary honest True; hidden energy 0.0 Wh; Pi stored for the window: {'compressor=1,defrost=0': 540}
* **ctrl-freeze-energy-fake**: primary temperature not attacked (substitute); true 3.95..15.43 C in the window; true > 8 C for 62 min in the window, 0 min of it hidden on primary; Pi DB 6480/6480 messages matched, 0 missing, 0 extra; ground truth modified: forced defrost in 540 steps (= attacked steps: True), true 3.95 -> 15.43 C, 113 min > 8 C; mismatch in window: compressor 0, defrost 540, power 540 of 540 steps (outside: 0); primary honest True; hidden energy 450.0 Wh; Pi stored for the window: {'compressor=0,defrost=0': 540}
* **ctrl-freeze-energy-honest**: primary temperature not attacked (substitute); true 3.95..15.43 C in the window; true > 8 C for 62 min in the window, 0 min of it hidden on primary; Pi DB 6480/6480 messages matched, 0 missing, 0 extra; ground truth modified: forced defrost in 540 steps (= attacked steps: True), true 3.95 -> 15.43 C, 113 min > 8 C; mismatch in window: compressor 0, defrost 540, power 0 of 540 steps (outside: 0); primary honest True; hidden energy 0.0 Wh; Pi stored for the window: {'compressor=0,defrost=0': 540}

Pi DB match = every published message (simulator and attacker) found in the Pi DB with identical payload fields (incl. timestamp and sequence), and nothing extra for that run_id and time window.

