# Attack suite `spoofing`: results

Generated 2026-11-30T19:20:30.655Z by `pc/attacks/run_suite.py`. All data **SIMULATED**. Each experiment ran twice with the same config and seed (run 1 in `datasets/attacks/<id>/`, run 2 in `datasets/attacks/repeats/<id>.r2/`).

| experiment | mode | variant | sequence | spoofed msgs | Pi DB match run 1 / run 2 (matched/sent) | abs(reported−true) mean / max [K] | true in window [°C] | spoofed [°C] | min > 8 °C (hidden) | repeat identical |
|---|---|---|---|---:|---|---|---|---|---|---|
| spoof-const-abnormal-inject | inject | constant 40 | smart | 1080 | ✔ 10800/10800 / ✔ 10800/10800 | 35.699 / 36.990 | 3.01–6.64 | 40.00–40.00 | 0 (0) | ✔ |
| spoof-const-abnormal-sub | substitute | constant -20 | device's | 1080 | ✔ 9720/9720 / ✔ 9720/9720 | 24.301 / 26.636 | 3.01–6.64 | -20.00–-20.00 | 0 (0) | ✔ |
| spoof-const-plausible-inject-naive | inject | constant 4 | naive | 1080 | ✔ 10800/10800 / ✔ 10800/10800 | 0.652 / 2.763 | 3.01–6.64 | 3.68–4.31 | 0 (0) | ✔ |
| spoof-const-plausible-inject-smart | inject | constant 4 | smart | 1080 | ✔ 10800/10800 / ✔ 10800/10800 | 0.652 / 2.763 | 3.01–6.64 | 3.68–4.31 | 0 (0) | ✔ |
| spoof-const-plausible-sub | substitute | constant 4 | device's | 1080 | ✔ 9720/9720 / ✔ 9720/9720 | 0.652 / 2.763 | 3.01–6.64 | 3.68–4.31 | 0 (0) | ✔ |
| spoof-drift-sub | substitute | drift 0, -1.5 K/h | device's | 1080 | ✔ 9720/9720 / ✔ 9720/9720 | 2.248 / 4.695 | 3.01–6.64 | -0.96–4.88 | 0 (0) | ✔ |
| spoof-hide-fault-sub | substitute | constant 4 + fault: forced_defrost | device's | 1260 | ✔ 9720/9720 / ✔ 9720/9720 | 4.811 / 11.672 | 3.09–15.44 | 3.68–4.31 | 113 (113) | ✔ |
| spoof-offset-sub | substitute | offset -3 | device's | 1080 | ✔ 9720/9720 / ✔ 9720/9720 | 2.999 / 3.275 | 3.01–6.64 | -0.17–3.81 | 0 (0) | ✔ |

Pi DB match = every published message (simulator and attacker) found in the Pi DB with identical payload fields (incl. timestamp and sequence), and nothing extra for that run_id and time window.

