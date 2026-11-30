# datasets/attacks

Attack experiments (Part 2). One folder per `experiment_id`, written by `pc/attacks/attack_runner.py`.
All values are **simulated**.

Each folder: `ground_truth.csv` (actual state; from Task 2.4 on followed by `reported_*` columns), `sent_messages.jsonl` (every simulator and attacker message,
with a local `source` label), `labels.csv` (attack interval in sim and wall time), `metadata.json`
(config, expected and observed effect), `config/`, and after verification `attack_verification.json`
and `received/` (the Pi DB export for that run). Repeat runs (`<id>.r2`) go to `repeats/`, which is gitignored.

`captures/` holds the recorded legitimate telemetry used by the replay attack (`<capture_id>.jsonl` + `.meta.json` with sha256), written by `pc/attacks/capture.py`. Format: [`docs/attack_framework.md`](../../docs/attack_framework.md).

| experiment | attack | purpose |
|---|---|---|
| control-001 | null_attack (inject) | control: must equal baseline-001 (verified) |
| spoof-const-plausible-inject-naive | temperature_spoofing (inject) | 4.0 °C fake next to the real reading, own sequence counter |
| spoof-const-plausible-inject-smart | temperature_spoofing (inject) | 4.0 °C fake, sequence copied from the device |
| spoof-const-plausible-sub | temperature_spoofing (substitute) | 4.0 °C replaces the reading during the defrost |
| spoof-const-abnormal-inject | temperature_spoofing (inject) | absurd 40 °C fake |
| spoof-const-abnormal-sub | temperature_spoofing (substitute) | absurd -20 °C replaces the reading |
| spoof-offset-sub | temperature_spoofing (substitute) | reading - 3 K |
| spoof-drift-sub | temperature_spoofing (substitute) | reading - 1.5 K/h drift |
| spoof-hide-fault-sub | temperature_spoofing (substitute) + stuck-heater fault | 4.0 °C hides a real excursion to ~15 °C |
| replay-verbatim | replay (inject) | the capture's 1260 old messages re-sent byte-identically in one burst |
| replay-retimed | replay (inject) | the same old messages at their original pace, next to the live ones |
| replay-refreshed | replay (substitute) | captured values in the device's fresh envelope; hides a stuck-heater excursion |
| ctrl-cool-energy-honest | controller_manipulation | **ground truth modified**: forced defrost; controller reports cooling; energy honest |
| ctrl-cool-energy-fake | controller_manipulation | as above, energy also falsified (105 W) |
| ctrl-freeze-energy-honest | controller_manipulation | forced defrost; controller report frozen; energy honest |
| ctrl-freeze-energy-fake | controller_manipulation | forced defrost; frozen report; energy falsified (5 W) |
