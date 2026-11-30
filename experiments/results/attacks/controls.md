# Attack suite `controls`: results

Generated 2026-11-30T20:20:26.393Z by `pc/attacks/run_suite.py`. All data **SIMULATED**. Each experiment ran twice with the same config and seed (run 1 in `datasets/attacks/<id>/`, run 2 in `datasets/attacks/repeats/<id>.r2/`).

| experiment | mode | variant | sequence | attack msgs | Pi DB match run 1 / run 2 (matched/sent) | abs(reported−true) mean / max [K] | true in window [°C] | spoofed [°C] | min > 8 °C (hidden) | repeat identical |
|---|---|---|---|---:|---|---|---|---|---|---|
| control-001 | inject | - | None | 0 | ✔ 25920/25920 / ✔ 25920/25920 | – | 3.01–6.64 | – | 0 (0) | ✔ |
| control-eval-004 | inject | - | None | 0 | ✔ 9720/9720 / ✔ 9720/9720 | – | 3.01–6.72 | – | 0 (0) | ✔ |
| control-eval-005 | inject | - | None | 0 | ✔ 9720/9720 / ✔ 9720/9720 | – | 3.00–7.40 | – | 0 (0) | ✔ |
| control-fault-001 | inject | - + fault: forced_defrost | None | 0 | ✔ 9720/9720 / ✔ 9720/9720 | – | 3.09–15.44 | – | 113 (0) | ✔ |

## Findings (run 1)

* **control-001**: primary temperature not attacked (inject); true 3.01..6.64 C in the window; Pi DB 25920/25920 messages matched, 0 missing, 0 extra
* **control-eval-004**: primary temperature not attacked (inject); true 3.01..6.72 C in the window; Pi DB 9720/9720 messages matched, 0 missing, 0 extra
* **control-eval-005**: primary temperature not attacked (inject); true 3.00..7.40 C in the window; Pi DB 9720/9720 messages matched, 0 missing, 0 extra
* **control-fault-001**: primary temperature not attacked (inject); true 3.09..15.44 C in the window; true > 8 C for 113 min in the window, 0 min of it hidden on primary; Pi DB 9720/9720 messages matched, 0 missing, 0 extra

Pi DB match = every published message (simulator and attacker) found in the Pi DB with identical payload fields (incl. timestamp and sequence), and nothing extra for that run_id and time window.

