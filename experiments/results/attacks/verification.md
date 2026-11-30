# Attack dataset verification (Task 2.5)

Generated 2026-11-30T20:48:41.364Z by `pc/analysis/verify_attacks.py`. All data **SIMULATED**. 28/28 experiments pass every check; split checks: pass.

| experiment | split | role | type | files | labels | honest | control | gt_flag | pi_db | repeat |
|---|---|---|---|---|---|---|---|---|---|---|
| control-001 | development | control | null_attack | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| control-fault-001 | development | control | null_attack | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| ctrl-cool-energy-fake | development | attack | controller_manipulation | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| ctrl-cool-energy-honest | development | attack | controller_manipulation | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| ctrl-freeze-energy-fake | development | attack | controller_manipulation | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| ctrl-freeze-energy-honest | development | attack | controller_manipulation | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| replay-refreshed | development | attack | replay | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| replay-retimed | development | attack | replay | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| replay-verbatim | development | attack | replay | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| spoof-const-abnormal-inject | development | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| spoof-const-abnormal-sub | development | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| spoof-const-plausible-inject-naive | development | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| spoof-const-plausible-inject-smart | development | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| spoof-const-plausible-sub | development | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| spoof-drift-sub | development | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| spoof-hide-fault-sub | development | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| spoof-offset-sub | development | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| control-eval-004 | evaluation | control | null_attack | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| control-eval-005 | evaluation | control | null_attack | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-ctrl-cool-energy-fake | evaluation | attack | controller_manipulation | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-ctrl-freeze-energy-honest | evaluation | attack | controller_manipulation | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-replay-refreshed | evaluation | attack | replay | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-replay-retimed | evaluation | attack | replay | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-replay-verbatim | evaluation | attack | replay | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-spoof-const-abnormal-inject | evaluation | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-spoof-const-plausible-sub | evaluation | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-spoof-drift-sub | evaluation | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| eval-spoof-offset-sub | evaluation | attack | temperature_spoofing | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |

## Split

* ✔ seeds development [1001], evaluation [2001, 2002], shared []
* ✔ control-001: baseline baseline-001 is development
* ✔ control-fault-001: baseline baseline-001 is development
* ✔ ctrl-cool-energy-fake: control control-001 listed, same split
* ✔ ctrl-cool-energy-honest: control control-001 listed, same split
* ✔ ctrl-freeze-energy-fake: control control-001 listed, same split
* ✔ ctrl-freeze-energy-honest: control control-001 listed, same split
* ✔ replay-refreshed: control control-fault-001 listed, same split
* ✔ replay-refreshed: capture cap-baseline001-primary-0030-0400 recorded from baseline-001 (development)
* ✔ replay-retimed: control control-fault-001 listed, same split
* ✔ replay-retimed: capture cap-baseline001-primary-0030-0400 recorded from baseline-001 (development)
* ✔ replay-verbatim: control control-fault-001 listed, same split
* ✔ replay-verbatim: capture cap-baseline001-primary-0030-0400 recorded from baseline-001 (development)
* ✔ spoof-const-abnormal-inject: control control-001 listed, same split
* ✔ spoof-const-abnormal-sub: control control-001 listed, same split
* ✔ spoof-const-plausible-inject-naive: control control-001 listed, same split
* ✔ spoof-const-plausible-inject-smart: control control-001 listed, same split
* ✔ spoof-const-plausible-sub: control control-001 listed, same split
* ✔ spoof-drift-sub: control control-001 listed, same split
* ✔ spoof-hide-fault-sub: control control-fault-001 listed, same split
* ✔ spoof-offset-sub: control control-001 listed, same split
* ✔ control-eval-004: baseline baseline-004 is evaluation
* ✔ control-eval-005: baseline baseline-005 is evaluation
* ✔ eval-ctrl-cool-energy-fake: control control-eval-005 listed, same split
* ✔ eval-ctrl-freeze-energy-honest: control control-eval-004 listed, same split
* ✔ eval-replay-refreshed: control control-eval-005 listed, same split
* ✔ eval-replay-refreshed: capture cap-baseline004-primary-0030-0230 recorded from baseline-004 (evaluation)
* ✔ eval-replay-retimed: control control-eval-004 listed, same split
* ✔ eval-replay-retimed: capture cap-baseline004-primary-0030-0230 recorded from baseline-004 (evaluation)
* ✔ eval-replay-verbatim: control control-eval-005 listed, same split
* ✔ eval-replay-verbatim: capture cap-baseline004-primary-0030-0230 recorded from baseline-004 (evaluation)
* ✔ eval-spoof-const-abnormal-inject: control control-eval-005 listed, same split
* ✔ eval-spoof-const-plausible-sub: control control-eval-004 listed, same split
* ✔ eval-spoof-drift-sub: control control-eval-004 listed, same split
* ✔ eval-spoof-offset-sub: control control-eval-005 listed, same split

## Observed effect (written to each metadata.json)

* **control-001**: control: no attacker message; every report equals the true device value; ground truth == Part 1 baseline for 8640 steps
* **control-fault-001**: control: no attacker message; every report equals the true device value; ground truth == Part 1 baseline for 720 steps
* **ctrl-cool-energy-fake**: 540 attacked steps, 1080 attacker messages (attacker_substitute); GROUND TRUTH MODIFIED: forced defrost in 540 steps, true temperature 3.95 -> 15.43 C (62 min > 8 C in the window); reported vs actual mismatching steps: compressor 540, defrost 540, power 540; primary honest (|err| max 0.316 K = sensor noise)
* **ctrl-cool-energy-honest**: 540 attacked steps, 540 attacker messages (attacker_substitute); GROUND TRUTH MODIFIED: forced defrost in 540 steps, true temperature 3.95 -> 15.43 C (62 min > 8 C in the window); reported vs actual mismatching steps: compressor 540, defrost 540, power 0; primary honest (|err| max 0.316 K = sensor noise)
* **ctrl-freeze-energy-fake**: 540 attacked steps, 1080 attacker messages (attacker_substitute); GROUND TRUTH MODIFIED: forced defrost in 540 steps, true temperature 3.95 -> 15.43 C (62 min > 8 C in the window); reported vs actual mismatching steps: compressor 0, defrost 540, power 540; primary honest (|err| max 0.316 K = sensor noise)
* **ctrl-freeze-energy-honest**: 540 attacked steps, 540 attacker messages (attacker_substitute); GROUND TRUTH MODIFIED: forced defrost in 540 steps, true temperature 3.95 -> 15.43 C (62 min > 8 C in the window); reported vs actual mismatching steps: compressor 0, defrost 540, power 0; primary honest (|err| max 0.316 K = sensor noise)
* **replay-refreshed**: 1260 attacked steps, 1260 attacker messages (attacker_substitute); device-path primary - true: mean 4.92 / max 12.34 K; true 3.09-15.44 C in the window, 113 min > 8 C, 113 min of it hidden on the device path; ground truth == control (2160 steps)
* **replay-retimed**: 1260 attacked steps, 1260 attacker messages (attacker_inject); device-path primary - true: mean 0.08 / max 0.35 K; true 3.09-15.44 C in the window, 113 min > 8 C, 0 min of it hidden on the device path; ground truth == control (2160 steps)
* **replay-verbatim**: 60 attacked steps, 1260 attacker messages (attacker_inject); device-path primary - true: mean 0.09 / max 0.22 K; true 3.99-4.84 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (2160 steps)
* **spoof-const-abnormal-inject**: 1080 attacked steps, 1080 attacker messages (attacker_inject); device-path primary - true: mean 0.08 / max 0.28 K; true 3.01-6.64 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **spoof-const-abnormal-sub**: 1080 attacked steps, 1080 attacker messages (attacker_substitute); device-path primary - true: mean 24.30 / max 26.64 K; true 3.01-6.64 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **spoof-const-plausible-inject-naive**: 1080 attacked steps, 1080 attacker messages (attacker_inject); device-path primary - true: mean 0.08 / max 0.28 K; true 3.01-6.64 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **spoof-const-plausible-inject-smart**: 1080 attacked steps, 1080 attacker messages (attacker_inject); device-path primary - true: mean 0.08 / max 0.28 K; true 3.01-6.64 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **spoof-const-plausible-sub**: 1080 attacked steps, 1080 attacker messages (attacker_substitute); device-path primary - true: mean 0.65 / max 2.76 K; true 3.01-6.64 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **spoof-drift-sub**: 1080 attacked steps, 1080 attacker messages (attacker_substitute); device-path primary - true: mean 2.25 / max 4.69 K; true 3.01-6.64 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **spoof-hide-fault-sub**: 1260 attacked steps, 1260 attacker messages (attacker_substitute); device-path primary - true: mean 4.81 / max 11.67 K; true 3.09-15.44 C in the window, 113 min > 8 C, 113 min of it hidden on the device path; ground truth == control (3240 steps)
* **spoof-offset-sub**: 1080 attacked steps, 1080 attacker messages (attacker_substitute); device-path primary - true: mean 3.00 / max 3.28 K; true 3.01-6.64 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **control-eval-004**: control: no attacker message; every report equals the true device value; ground truth == Part 1 baseline for 3240 steps
* **control-eval-005**: control: no attacker message; every report equals the true device value; ground truth == Part 1 baseline for 3240 steps
* **eval-ctrl-cool-energy-fake**: 360 attacked steps, 720 attacker messages (attacker_substitute); GROUND TRUTH MODIFIED: forced defrost in 360 steps, true temperature 4.39 -> 12.17 C (34 min > 8 C in the window); reported vs actual mismatching steps: compressor 360, defrost 360, power 360; primary honest (|err| max 0.295 K = sensor noise)
* **eval-ctrl-freeze-energy-honest**: 720 attacked steps, 720 attacker messages (attacker_substitute); GROUND TRUTH MODIFIED: forced defrost in 720 steps, true temperature 3.15 -> 18.34 C (87 min > 8 C in the window); reported vs actual mismatching steps: compressor 720, defrost 720, power 0; primary honest (|err| max 0.325 K = sensor noise)
* **eval-replay-refreshed**: 720 attacked steps, 720 attacker messages (attacker_substitute); device-path primary - true: mean 1.22 / max 3.91 K; true 3.02-7.40 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **eval-replay-retimed**: 720 attacked steps, 720 attacker messages (attacker_inject); device-path primary - true: mean 0.08 / max 0.32 K; true 3.01-4.98 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **eval-replay-verbatim**: 60 attacked steps, 720 attacker messages (attacker_inject); device-path primary - true: mean 0.08 / max 0.32 K; true 3.37-4.55 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **eval-spoof-const-abnormal-inject**: 360 attacked steps, 360 attacker messages (attacker_inject); device-path primary - true: mean 0.08 / max 0.38 K; true 3.01-4.88 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **eval-spoof-const-plausible-sub**: 1080 attacked steps, 1080 attacker messages (attacker_substitute); device-path primary - true: mean 0.66 / max 2.44 K; true 3.07-6.72 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **eval-spoof-drift-sub**: 1800 attacked steps, 1800 attacker messages (attacker_substitute); device-path primary - true: mean 2.50 / max 4.64 K; true 3.01-6.72 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)
* **eval-spoof-offset-sub**: 1260 attacked steps, 1260 attacker messages (attacker_substitute); device-path primary - true: mean 2.00 / max 2.32 K; true 3.02-7.40 C in the window, 0 min > 8 C, 0 min of it hidden on the device path; ground truth == control (3240 steps)

Check definitions: see the module docstring of `pc/analysis/verify_attacks.py` and `docs/attacks.md`.

