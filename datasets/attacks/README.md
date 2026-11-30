# datasets/attacks

Attack experiments (Part 2). One folder per `experiment_id`, written by `pc/attacks/attack_runner.py`.
All values are **simulated**.

Each folder: `ground_truth.csv` (actual state; from Task 2.4 on followed by `reported_*` columns), `sent_messages.jsonl` (every simulator and attacker message,
with a local `source` label), `labels.csv` (attack interval in sim and wall time), `metadata.json`
(config, expected and observed effect), `config/`, and after verification `attack_verification.json`
and `received/` (the Pi DB export for that run). Repeat runs (`<id>.r2`) go to `repeats/`, which is gitignored.

`captures/` holds the recorded legitimate telemetry used by the replay attack (`<capture_id>.jsonl` + `.meta.json` with sha256), written by `pc/attacks/capture.py`. Format: [`docs/attack_framework.md`](../../docs/attack_framework.md).

**Index and split (Task 2.5):** [`index.csv`](index.csv) lists every experiment with its split
(`development` / `evaluation`), role (`attack` / `control`), its control run (same simulation config, seed and
scenario faults), attack type, mode, parameters, window, seed and config. It is generated from the `dataset:`
section of each config by `python -m pc.analysis.verify_attacks`, which also checks the whole dataset
(report: `experiments/results/attacks/verification.md`, plots: `experiments/results/attacks/plots/`) and fills
`observed_effect` in every `metadata.json`. Details: [`docs/attacks.md`](../../docs/attacks.md).

**Development** (baseline-001 model, seed 1001; use these to design and tune detectors):

| experiment | attack | purpose |
|---|---|---|
| control-001 | null_attack (inject) | control: must equal baseline-001 (verified) |
| control-fault-001 | null_attack (inject) + stuck-heater fault | control for spoof-hide-fault-sub and replay-*: same fault, nothing attacked |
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

**Evaluation, HELD OUT** (baseline-004 / baseline-005 models, seeds 2001 / 2002, other start times and
intensities, replay capture from baseline-004; never use them for tuning):

| experiment | attack | purpose |
|---|---|---|
| control-eval-004 | null_attack (inject) | control for the baseline-004 experiments (seed 2001), 9 h |
| control-eval-005 | null_attack (inject) | control for the baseline-005 experiments (seed 2002), 9 h |
| eval-spoof-const-plausible-sub | temperature_spoofing (substitute) | 4.5 °C ± 0.15 for 3 h, covering the 6:00 defrost |
| eval-spoof-const-abnormal-inject | temperature_spoofing (inject) | 30 °C fakes with copied sequence numbers, 1 h |
| eval-spoof-offset-sub | temperature_spoofing (substitute) | reading - 2 K for 3.5 h |
| eval-spoof-drift-sub | temperature_spoofing (substitute) | -0.5 K then -0.8 K/h for 5 h |
| eval-replay-verbatim | replay (inject) | 720 old baseline-004 messages in one burst at 4:00 |
| eval-replay-retimed | replay (inject) | the same 720 old messages at their original pace, 3:00-5:00 |
| eval-replay-refreshed | replay (substitute) | captured values in the fresh envelope 5:00-7:00, hides the 6:00 defrost |
| eval-ctrl-cool-energy-fake | controller_manipulation | **ground truth modified**: forced defrost 60 min, reports cooling, energy falsified |
| eval-ctrl-freeze-energy-honest | controller_manipulation | **ground truth modified**: forced defrost 120 min, frozen report, energy honest |
