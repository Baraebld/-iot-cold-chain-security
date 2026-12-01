# IoT Cold-Chain Security

A university research project. It builds and evaluates a **simulated** smart refrigerator /
cold-chain monitoring system, generates realistic IoT attacks from a PC, and detects
them at a **Raspberry Pi 5 edge gateway**. An ESP8266 NodeMCU + DHT11 with a physical temperature
sensor is added later as an independent reference.

> All refrigerator data in this project is **simulated** unless explicitly labelled
> as a physical ESP8266/DHT11 measurement.

Full specification: [`PROJECT_PLAN.md`](PROJECT_PLAN.md). Task order: [`AGENT_TASKS.md`](AGENT_TASKS.md).

| Component | Role |
|---|---|
| PC (Windows 11, native Python 3.12) | Refrigerator simulator + attack generator. Publishes MQTT. **Not** a security decision point |
| Raspberry Pi 5 (Debian 13, Python 3.13) | Mosquitto broker + all detection, logging, alerting, metrics |
| ESP8266 NodeMCU + DHT11 (Part 3) | Independent physical reference temperature sensor (replaces the ESP32 of the original plan) |

Network: direct Ethernet cable, PC `192.168.50.1` ↔ Pi `192.168.50.10`
(see [`docs/network_setup.md`](docs/network_setup.md)). The broker is authenticated and
ACL-restricted ([`docs/broker_setup.md`](docs/broker_setup.md), [`docs/threat_model.md`](docs/threat_model.md)).

## Status

| Part | Status |
|---|---|
| 0. First milestone: lab link, secure broker, PC → Pi MQTT test | **done (Tasks 0.1–0.3)** |
| 1. Refrigerator simulation | **done (Tasks 1.1–1.3)**: model, MQTT schemas + Pi ingestion, baseline dataset ([`docs/baseline.md`](docs/baseline.md)) |
| 2. Attacks | Task 2.1 done: attack framework + null-attack control ([`docs/attack_framework.md`](docs/attack_framework.md)). Task 2.2: temperature spoofing ([`docs/attack_spoofing.md`](docs/attack_spoofing.md)). Task 2.3: replay ([`docs/attack_replay.md`](docs/attack_replay.md)). Task 2.4: controller-state manipulation ([`docs/attack_controller.md`](docs/attack_controller.md)). Task 2.5: labeled attack dataset, verified ([`docs/attacks.md`](docs/attacks.md)): **Part 2 done** |
| 3. Edge defense + ESP8266/DHT11 | Task 3.1 done: Pi detection framework, systemd services `coldchain-ingest` + `coldchain-detect`, heartbeat detector, offline replay ([`docs/detection_framework.md`](docs/detection_framework.md)). Task 3.2: Pi lab Wi-Fi, ESP8266 + DHT11 firmware, reference-coupled simulator ([`docs/reference_sensor.md`](docs/reference_sensor.md)). Task 3.3: Defense 1 sensor integrity. Task 3.4: Defense 2 compressor / controller-state monitoring. Task 3.5: Defense 3 energy anomaly detection ([`docs/defenses.md`](docs/defenses.md)). Task 3.6: integrated live edge defense, fault isolation, resource / latency / load measurements ([`docs/edge_operation.md`](docs/edge_operation.md), [`experiments/results/edge/summary.md`](experiments/results/edge/summary.md)). Task 3.7: held-out evaluation, config frozen at tag `detection-frozen-3.7` ([`docs/evaluation.md`](docs/evaluation.md)). Task 3.8: lab dashboard ([`dashboard/README.md`](dashboard/README.md)), architecture ([`docs/architecture.md`](docs/architecture.md)), report outline ([`docs/report_outline.md`](docs/report_outline.md)): **Part 3 done** |

## Repository layout

```
pc/                 PC code: simulation/ (Part 1), attacks/ (Part 2), tools/, analysis/, tests/
raspberry_pi/       Pi code: mqtt/ (ingestion), detection/, alerts/, services/, broker/ (Mosquitto config), tests/
esp8266/            ESP8266 NodeMCU + DHT11 firmware (Part 3, PlatformIO)
shared/             config_loader.py, timeutil.py, config/ (default.yaml, secrets.env[.example]), schemas/
datasets/           baseline/ (index.csv + one folder per run_id), attacks/, processed/ (baseline_stats.json)
experiments/        configurations/, logs/ (gitignored), results/
dashboard/          Pi lab dashboard (Task 3.8)
docs/               setup, threat model, schemas, results
scripts/            deploy_pi.sh
```

Conventions: UTC ISO-8601 timestamps with `Z`. Units in field names (`temperature_c`,
`power_w`, `energy_wh`). Every run has a `run_id`. RNGs are seeded.

## Setup

### Secrets

MQTT credentials live in `shared/config/secrets.env` (**gitignored**). The format is in
`shared/config/secrets.env.example`, and how they are created is in `docs/broker_setup.md`.
The Pi only receives the `detector` credentials (`~/coldchain/config/secrets.env`, mode 600).

### PC (Windows, from the repo root)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt   # exact versions: requirements-lock.txt
.\.venv\Scripts\python.exe -m pytest                              # PC + Pi unit tests
```

### Pi (from Git Bash on the PC)

```bash
scripts/deploy_pi.sh --secrets --venv --test   # code -> ~/coldchain/app, venv, detector secrets, Pi tests
```

## First milestone: PC → Pi MQTT test

1. On the Pi the raw logger is part of the `coldchain-ingest` systemd service (since Task 3.1; it starts at boot).
   It subscribes as `detector` to `lab/fridge01/#` and writes `~/coldchain/data/raw/mqtt_raw_YYYYMMDD.jsonl`.
   Check it with `ssh coldpi systemctl is-active coldchain-ingest`.
2. On the PC, publish a **synthetic test** temperature every 10 s as `simulator`:
   ```powershell
   .\.venv\Scripts\python.exe -m pc.tools.test_publisher                   # Ctrl+C to stop
   .\.venv\Scripts\python.exe -m pc.tools.test_publisher --duration-s 130  # ~13 messages
   ```
   A local copy of every sent message goes to `experiments/logs/test_publisher/<run_id>.jsonl`.
3. Check the Pi log:
   ```bash
   ssh coldpi 'tail -n 20 ~/coldchain/data/raw/mqtt_raw_$(date -u +%Y%m%d).jsonl'
   ```

## Simulator → Pi ingestion (Task 1.2)

Topics, schemas and storage: [`docs/mqtt_schema.md`](docs/mqtt_schema.md). Model: [`docs/simulation_model.md`](docs/simulation_model.md).

1. Pi: the ingestion service `coldchain-ingest` (systemd, starts at boot) validates every message, writes SQLite
   `~/coldchain/data/coldchain.db` plus the raw JSONL, and puts invalid messages in `invalid_messages`.
   Install / update it with `sudo bash raspberry_pi/services/install_services.sh` on the Pi; see
   [`docs/detection_framework.md`](docs/detection_framework.md).
2. PC: run the **simulated** refrigerator and publish its reported telemetry. Ground truth goes to
   `datasets/baseline/<run_id>/ground_truth.csv`:
   ```powershell
   .\.venv\Scripts\python.exe -m pc.simulation.run_simulator --run-id demo-001 --duration 30m --speedup 10
   ```
   Options: `--duration` (simulated; `s/m/h/d`), `--speedup` (sim-s per wall-s, `0` = max), `--seed`,
   `--config`, `--out-root`, `--no-mqtt` (offline: no publishing).
3. Check that the Pi stored everything (counts, gaps, duplicates):
   ```powershell
   .\.venv\Scripts\python.exe -m pc.tools.check_ingestion datasets\baseline\demo-001
   ```

## Reproduce a normal run (Task 1.3)

The baseline dataset is described in [`docs/baseline.md`](docs/baseline.md). Runs are registered in
[`datasets/baseline/index.csv`](datasets/baseline/index.csv), with one config per run in
`experiments/configurations/baseline/`. All data is **simulated**.

**One-time setup from a clean clone** (Windows PowerShell, repo root):
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item shared\config\secrets.env.example shared\config\secrets.env   # then fill in the MQTT passwords (docs/broker_setup.md)
.\.venv\Scripts\python.exe -m pytest                                    # all unit tests pass offline
```
Pi side (Git Bash): `scripts/deploy_pi.sh --secrets --venv --test`, then start the ingestion service
(see "Simulator → Pi ingestion" above). Check it is running: `ssh coldpi 'tail -2 ~/coldchain/data/logs/ingestion.log'`.

**Reproduce baseline-001 under a new run id** (24 sim-h at speedup 1000 takes about 1.5 wall-min):
```powershell
.\.venv\Scripts\python.exe -m pc.simulation.run_simulator --run-id repro-001 --config experiments/configurations/baseline/baseline-001.yaml --duration 24h --speedup 1000 --out-root datasets/repro
.\.venv\Scripts\python.exe -m pc.tools.export_from_pi datasets/repro/repro-001
.\.venv\Scripts\python.exe -m pc.analysis.quality_check datasets/repro/repro-001 --out-dir experiments/results/repro
.\.venv\Scripts\python.exe -m pc.analysis.plot_run datasets/repro/repro-001 --out-dir experiments/results/repro
.\.venv\Scripts\python.exe -m pc.tools.compare_ground_truth datasets/baseline/baseline-001 datasets/repro/repro-001
```
Expected: the quality check prints `PASS`, and the last command prints `IDENTICAL ground truth for 8640 steps`.
The model is deterministic for a given config and seed, independent of the speedup. Only the wall-clock
columns differ. Run ids must be new: the export selects by `run_id` and by the run's time window.

**Rebuild the whole baseline** (about 20 wall-min; runs already present are skipped):
```powershell
.\.venv\Scripts\python.exe -m pc.tools.run_baseline         # simulate + publish + clock offset + export, per index row
.\.venv\Scripts\python.exe -m pc.analysis.plot_run          # experiments/results/baseline/<run_id>.png
.\.venv\Scripts\python.exe -m pc.analysis.quality_check     # experiments/results/baseline/quality_report.md
.\.venv\Scripts\python.exe -m pc.analysis.baseline_stats    # datasets/processed/baseline_stats.json (development runs only)
```

## Attack experiments (Part 2)

Framework, modes and output format: [`docs/attack_framework.md`](docs/attack_framework.md). Experiments are
YAML files in `experiments/configurations/attacks/`, and results go to `datasets/attacks/<experiment_id>/`.
```powershell
.\.venv\Scripts\python.exe -m pc.attacks.attack_runner control-001 --overwrite      # null-attack control, ~1.5 wall-min
.\.venv\Scripts\python.exe -m pc.tools.compare_ground_truth datasets/baseline/baseline-001 datasets/attacks/control-001 --reported
```
Expected: `IDENTICAL` ground truth and legitimate payloads on all three topics, with 0 attacker messages.

Attack 1, temperature spoofing (8 experiments, each run twice, verified against the Pi DB, about 25 wall-min):
```powershell
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name spoofing --glob "spoof-*"
```
Expected: `ALL OK`. Results are in `experiments/results/attacks/spoofing.md`; details in [`docs/attack_spoofing.md`](docs/attack_spoofing.md).

Attack 2, replay (3 experiments, each run twice and verified against the Pi DB, about 4 wall-min). The capture
`cap-baseline001-primary-0030-0400` is committed; to recreate it, see [`docs/attack_replay.md`](docs/attack_replay.md):
```powershell
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name replay replay-verbatim replay-retimed replay-refreshed
```
Expected: `ALL OK`. Results are in `experiments/results/attacks/replay.md`.

Attack 3, controller-state manipulation (4 experiments; the only attack that changes ground truth). Plots of actual
vs reported are written to `datasets/attacks/ctrl-*/plots/actual_vs_reported.png`:
```powershell
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name controller --glob "ctrl-*"
```
Expected: `ALL OK`. Results are in `experiments/results/attacks/controller.md`.

## Pi detection services (Task 3.1)

Architecture, detector interface, alert format, isolation and replay: [`docs/detection_framework.md`](docs/detection_framework.md).
Two systemd services run on the Pi and start at boot: `coldchain-ingest` (validate + store) and `coldchain-detect`
(detectors + alerts). Deploy and install from Git Bash on the PC:
```bash
scripts/deploy_pi.sh --test                                   # code + Pi unit tests
ssh -t coldpi 'cd ~/coldchain/app && sudo bash raspberry_pi/services/install_services.sh'
ssh coldpi 'systemctl is-active mosquitto coldchain-ingest coldchain-detect'   # active active active
```
Watch alerts (on the Pi, as the `detector` account; the password is read from the secrets file, not typed):
```bash
ssh coldpi 'set -a; . ~/coldchain/config/secrets.env; set +a; mosquitto_sub -h 127.0.0.1 -u "$MQTT_DETECTOR_USERNAME" -P "$MQTT_DETECTOR_PASSWORD" -t lab/fridge01/security/alerts -v'
```
Then run the simulator on the PC (e.g. `--duration 3h --speedup 1000`): a `heartbeat` alert appears at the run start
and every simulated hour. Offline replay through the same detectors, compared with the live alerts:
```bash
ssh coldpi 'cd ~/coldchain/app && ~/coldchain/venv/bin/python -m raspberry_pi.tools.replay_detect --input ~/coldchain/data/detect/detect_input_*.jsonl --run-id <run_id> --compare-db ~/coldchain/data/coldchain.db'
```

## Reproduce attacks (Task 2.5: the labeled attack dataset)

Overview of the three attacks, threat model, expected vs observed effect and limitations:
[`docs/attacks.md`](docs/attacks.md). The dataset is listed in
[`datasets/attacks/index.csv`](datasets/attacks/index.csv): 28 experiments, each attack with a **control** run
(null attack) that has the same simulation config, seed and scenario faults, split into **development** (seed 1001,
baseline-001) and held-out **evaluation** (seeds 2001/2002, baseline-004/005; never use them for tuning).

Prerequisites: the Pi is reachable (`ssh coldpi`), Mosquitto and the `coldchain-ingest` service are running
(see "Simulator → Pi ingestion" above); `shared/config/secrets.env` holds the `simulator` and `attacker`
credentials. Then, from the repo root (about 70 wall-min for everything; every experiment runs twice and both
runs are checked against the Pi DB):
```powershell
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name controls   --glob "control-*"
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name spoofing   --glob "spoof-*"
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name replay     --glob "replay-*"
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name controller --glob "ctrl-*"
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name evaluation --glob "eval-*"
.\.venv\Scripts\python.exe -m pc.analysis.verify_attacks --plots
```
Expected: `ALL OK` after every suite, then `ALL CHECKS PASSED`. The report is
`experiments/results/attacks/verification.md`, and one plot per experiment is written to
`experiments/results/attacks/plots/<experiment_id>.png`. `verify_attacks` needs no Pi: it re-checks the
committed files (the Pi DB export is saved in each run's `received/`), so the gate can be re-run on a fresh clone:
```powershell
.\.venv\Scripts\python.exe -m pc.analysis.verify_attacks          # run-2 comparison is skipped when repeats/ is absent
```
A single experiment: `.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name one eval-spoof-offset-sub`, then
`.\.venv\Scripts\python.exe -m pc.analysis.verify_attacks --only eval-spoof-offset-sub --plots`.
The replay captures are committed in `datasets/attacks/captures/`; recreate them with
`python -m pc.attacks.capture from-run datasets/baseline/baseline-001 --from-sim-s 1800 --to-sim-s 14400 --capture-id cap-baseline001-primary-0030-0400`
(development) and `... from-run datasets/baseline/baseline-004 --from-sim-s 1800 --to-sim-s 9000 --capture-id cap-baseline004-primary-0030-0230` (evaluation).

The Task 0.3 test publisher is **not** the refrigerator model. Its values are 4.0 °C plus seeded
Gaussian noise (σ = 0.1 °C), only to prove the messaging path.

## Reproduce from scratch

Main commands only; each step links to the document with the details. PowerShell for `.\.venv\...`, Git Bash for
`ssh` / `bash`.

1. **PC:** `py -3.12 -m venv .venv`, then `.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt`
   (exact versions; with Windows Smart App Control on, a newer pandas patch from `requirements.txt` was blocked) and
   `.\.venv\Scripts\python.exe -m pytest`. Copy `shared/config/secrets.env.example` to `shared/config/secrets.env`
   and fill in random passwords (MQTT users, Wi-Fi PSK, dashboard login).
2. **Network and Pi setup:** [`docs/network_setup.md`](docs/network_setup.md) (lab link, SSH alias `coldpi`),
   [`docs/broker_setup.md`](docs/broker_setup.md) (Mosquitto, users, ACL, ufw, ACL tests), then:
   ```bash
   bash scripts/deploy_pi.sh --secrets --venv --test
   ssh -t coldpi 'cd ~/coldchain/app && sudo bash raspberry_pi/services/install_services.sh'
   ```
3. **ESP8266 + DHT11:** Pi hotspot (`raspberry_pi/network/setup_lab_wifi.sh`, [`docs/network_setup.md`](docs/network_setup.md)
   "Part 3"), firmware ([`esp8266/reference_temperature_sensor/README.md`](esp8266/reference_temperature_sensor/README.md)).
4. **Baseline:** `.\.venv\Scripts\python.exe -m pc.tools.run_baseline`, then `pc.analysis.plot_run`,
   `pc.analysis.quality_check`, `pc.analysis.baseline_stats` ([`docs/baseline.md`](docs/baseline.md)). The quality
   check counts every invalid message from 2 min before to 2 min after a run, so don't run other publishers or the
   ACL tests in that window.
5. **Attacks:** `.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name <suite> --glob "<pattern>"` for
   `control-*`, `spoof-*`, `replay-*`, `ctrl-*`, `eval-*`, then `pc.analysis.verify_attacks --plots`
   ([`docs/attacks.md`](docs/attacks.md)).
6. **Defense:** the thresholds come from development data (`pc.analysis.reference_agreement`, `energy_baseline`,
   `defense{1,2,3}_dev_replay`; [`docs/defenses.md`](docs/defenses.md)), and the live session is in
   [`docs/edge_operation.md`](docs/edge_operation.md). Re-running `baseline_stats` / `energy_baseline` /
   `reference_agreement` rewrites `generated_utc` in the frozen JSONs; restore them with
   `git checkout -- datasets/processed` before step 7.
7. **Evaluation:** `.\.venv\Scripts\python.exe -m pc.analysis.evaluate --split eval` (`--offline` without a Pi;
   [`docs/evaluation.md`](docs/evaluation.md)).
8. **Dashboard:** `ssh -t coldpi 'cd ~/coldchain/app && sudo bash raspberry_pi/services/install_dashboard.sh'`, then
   open http://192.168.50.10:8080 ([`dashboard/README.md`](dashboard/README.md)).

Architecture: [`docs/architecture.md`](docs/architecture.md). Limitations: [`docs/limitations.md`](docs/limitations.md).
