# Attack suite `replay`: results

Generated 2026-11-30T19:49:20.073Z by `pc/attacks/run_suite.py`. All data **SIMULATED**. Each experiment ran twice with the same config and seed (run 1 in `datasets/attacks/<id>/`, run 2 in `datasets/attacks/repeats/<id>.r2/`).

| experiment | mode | variant | sequence | attack msgs | Pi DB match run 1 / run 2 (matched/sent) | abs(reported−true) mean / max [K] | true in window [°C] | spoofed [°C] | min > 8 °C (hidden) | repeat identical |
|---|---|---|---|---:|---|---|---|---|---|---|
| replay-verbatim | inject | verbatim + fault: forced_defrost | captured (old) | 1260 | ✔ 7740/7740 / ✔ 7740/7740 | 0.729 / 1.794 | 3.99–4.84 | 2.88–5.12 | 0 (0) | ✔ |
| replay-retimed | inject | retimed + fault: forced_defrost | captured (old) | 1260 | ✔ 7740/7740 / ✔ 7740/7740 | 4.915 / 12.339 | 3.09–15.44 | 2.88–5.12 | 113 (0) | ✔ |
| replay-refreshed | substitute | refreshed + fault: forced_defrost | device's | 1260 | ✔ 6480/6480 / ✔ 6480/6480 | 4.915 / 12.339 | 3.09–15.44 | 2.88–5.12 | 113 (113) | ✔ |

## Findings (run 1)

* **replay-verbatim**: 1260 attacker-produced primary messages (inject); |reported - true| mean 0.729 K, max 1.794 K; true 3.99..4.84 C vs spoofed 2.88..5.12 C; Pi DB 7740/7740 messages matched, 0 missing, 0 extra; replay verbatim of cap-baseline001-primary-0030-0400: 1260/1260 byte-identical to the capture, in capture order; run_id(s) baseline-001; payload sim_time_s 1800-14390 sent at sim 5400-5400; up to 1260 msg/step; Pi DB: 1260 replayed rows, timestamp age 19.92-19.92 h (live -0.00 s), 1260 repeat earlier (run_id, sequence) rows, own run_id: 0 duplicate seq, in order True
* **replay-retimed**: 1260 attacker-produced primary messages (inject); |reported - true| mean 4.915 K, max 12.339 K; true 3.09..15.44 C vs spoofed 2.88..5.12 C; true > 8 C for 113 min, 0 min of it hidden on primary; Pi DB 7740/7740 messages matched, 0 missing, 0 extra; replay retimed of cap-baseline001-primary-0030-0400: 1260/1260 byte-identical to the capture, in capture order; run_id(s) baseline-001; payload sim_time_s 1800-14390 sent at sim 5400-17990; up to 1 msg/step; Pi DB: 1260 replayed rows, timestamp age 19.94-19.94 h (live -0.00 s), 1260 repeat earlier (run_id, sequence) rows, own run_id: 0 duplicate seq, in order True
* **replay-refreshed**: 1260 attacker-produced primary messages (substitute); |reported - true| mean 4.915 K, max 12.339 K; true 3.09..15.44 C vs spoofed 2.88..5.12 C; true > 8 C for 113 min, 113 min of it hidden on primary; Pi DB 6480/6480 messages matched, 0 missing, 0 extra; replay refreshed of cap-baseline001-primary-0030-0400: 1260/1260 captured value at the capture position; run_id(s) replay-refreshed; payload sim_time_s 5400-17990 sent at sim 5400-17990; up to 1 msg/step; Pi DB: 1260 replayed rows, timestamp age -0.00-0.00 h (live -0.00 s), 0 repeat earlier (run_id, sequence) rows, own run_id: 0 duplicate seq, in order True

Pi DB match = every published message (simulator and attacker) found in the Pi DB with identical payload fields (incl. timestamp and sequence), and nothing extra for that run_id and time window.

