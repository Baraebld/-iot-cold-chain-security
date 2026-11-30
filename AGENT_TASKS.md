# IoT Cold-Chain Security — Agent Task Plan & Prompts

How to use this file:

1. Put `PROJECT_PLAN.md` and this file in the repo root (`iot-cold-chain-security/`).
2. Give the agent **Prompt 00 (Project Context)** once. If the agent supports a memory file (`CLAUDE.md`, `AGENTS.md`), save Prompt 00 there so every session reads it.
3. Run the task prompts **one at a time, in order**. One prompt = one agent session (or one clear turn).
4. After each task, run the **"You check"** list yourself. Don't move on until it passes. The gates (G1, G2, G3) are the plan's hard stops.
5. When a task fails, paste the error back to the agent with: *"Task X.Y check failed: <what you saw>. Fix it without changing the scope of the task."*

---

## Overview

| # | Task | Runs on | Gate |
|---|------|---------|------|
| 00 | Project context (memory prompt) | — | — |
| **Part 0: First milestone** ||||
| 0.1 | Direct PC ↔ Pi 5 Ethernet link + SSH | PC + Pi | |
| 0.2 | Mosquitto broker, auth, ACL, firewall | Pi | |
| 0.3 | Repo skeleton, PC venv, test publisher, Pi logger | PC + Pi | **G0: stop and verify comms** |
| **Part 1: Simulation** ||||
| 1.1 | Refrigerator model (pure Python, no MQTT) | PC | |
| 1.2 | JSON schemas + simulator MQTT publisher + Pi ingestion logger | PC + Pi | |
| 1.3 | Baseline runs, dataset, plots, data-quality report | PC + Pi | **G1** |
| **Part 2: Attacks** ||||
| 2.1 | Attack framework: runner, experiment metadata, ground truth | PC | |
| 2.2 | Attack 1: temperature spoofing | PC | |
| 2.3 | Attack 2: replay | PC | |
| 2.4 | Attack 3: controller-state manipulation | PC | |
| 2.5 | Labeled attack dataset + plots + verification | PC | **G2** |
| **Part 3: Defense** ||||
| 3.1 | Pi detection app skeleton, alert schema, systemd | Pi | |
| 3.2 | ESP32 reference sensor + Pi Wi-Fi lab network | ESP32 + Pi | |
| 3.3 | Defense 1: sensor comparison + telemetry integrity | Pi | |
| 3.4 | Defense 2: compressor/controller monitoring | Pi | |
| 3.5 | Defense 3: energy anomaly detection | Pi | |
| 3.6 | Integration, fault isolation, CPU/RAM/latency | Pi | |
| 3.7 | Evaluation: metrics, dev/test split | PC + Pi | |
| 3.7b | *(Optional)* LSTM Autoencoder vs. rule baseline | PC + Pi | |
| 3.8 | Dashboard + final documentation | Pi + PC | **G3: done** |

### Network design (since the Pi is cabled straight to your PC)

```
        Ethernet cable (lab link, no internet)
 PC  192.168.50.1/24  <-------------------->  Pi 5 eth0 192.168.50.10/24
                                                  |
                                                  | Pi wlan0 = Wi-Fi hotspot "coldchain-lab"
                                                  | 192.168.60.1/24  (Part 3 only)
                                                  v
                                             ESP32 192.168.60.x
```

* Mosquitto listens **only** on 192.168.50.10 (and 192.168.60.1 in Part 3), never on a public interface.
* The Pi gets internet for `apt` from your home Wi-Fi during setup. In Part 3 its Wi-Fi turns into the isolated ESP32 hotspot. Run `apt` installs before that, or plug the Pi into your router for a while.
* **Windows users:** WSL2 uses NAT by default, so WSL can't easily see the direct Ethernet link. Use native Linux, native Windows Python, or WSL with `networkingMode=mirrored` in `.wslconfig`. Task 0.1 has the agent check this.

---

## Prompt 00: Project Context (memory prompt, give once)

```text
You are the implementation agent for "IoT Cold-Chain Security", a university-style
research project. The full specification is in PROJECT_PLAN.md in the repo root.
Read it before every task. The task list and order are in AGENT_TASKS.md.

SYSTEM
- PC: Python refrigerator simulator + attack generator. Publishes MQTT. NOT the
  security decision point.
- Raspberry Pi 5: Mosquitto broker + all detection, logging, alerting, metrics.
  Must work without the PC doing any detection.
- ESP32 (Part 3 only): independent physical temperature reference sensor.
- Network: the Pi is connected straight to the PC by Ethernet.
  PC = 192.168.50.1, Pi = 192.168.50.10 (lab link, /24, no gateway).
  In Part 3 the Pi's Wi-Fi becomes an isolated hotspot 192.168.60.1/24 for the ESP32.
  Reach the Pi with: ssh pi@192.168.50.10 (adjust the user if I give another).

HARD RULES
1. Order is strict: Part 1 Simulation -> Part 2 Attacks -> Part 3 Defense.
   Only do the task I give you. Don't start later tasks or "helpfully" add
   later-part features.
2. Ground truth: the simulator's ACTUAL state is always logged separately from
   what is REPORTED over MQTT. Never merge them.
3. Reproducibility: every run has a run_id / experiment_id. Config, seed,
   timestamps and parameters are saved with the data. Random number generation
   is seeded.
4. Separation: simulation state != MQTT code; attack code != simulator code;
   detection code lives only under raspberry_pi/.
5. Security: never expose the broker beyond the lab interfaces. Auth is always on.
   Secrets go in files excluded by .gitignore (e.g. shared/config/secrets.env),
   never in git. If an experiment needs a weakened setting, document it in
   docs/weakened_settings.md and restore the secure setting afterwards.
6. Start simple: rules/statistics before any deep learning.
7. Don't overclaim: label simulated data as simulated. Keep physical ESP32
   measurements clearly separate from simulated values.
8. Test every module on its own (pytest) before integrating it.
9. Timestamps are UTC ISO-8601 with a "Z" suffix. Units are explicit in field
   names (temperature_c, power_w, energy_wh).
10. Follow the repo structure in PROJECT_PLAN.md. Python 3.11+, type hints,
    small modules, a requirements.txt (PC) and raspberry_pi/requirements.txt (Pi).

WORKING STYLE
- Begin each task by restating its goal and listing the files you'll create or change.
- Run things and show real output. Don't claim something works without running it.
- When something needs me physically (cabling, flashing the ESP32, rebooting,
  typing a password), stop and give me exact step-by-step instructions.
- End each task with: (a) what was done, (b) the commands I can run to verify it,
  (c) known limitations, (d) a suggested git commit message. Then stop.
```

---

# PART 0: First Milestone (communication only)

## Task 0.1: Direct Ethernet link PC ↔ Pi 5

**Before you start:** flash Raspberry Pi OS (64-bit, Bookworm or newer) with Raspberry Pi Imager. In the Imager settings, enable SSH, set the username/password, and add your home Wi-Fi so the Pi has internet. Plug the Ethernet cable between the PC and the Pi.

```text
TASK 0.1: Set up the direct Ethernet lab link between my PC and the Raspberry Pi 5.

Context: the Pi is cabled straight to my PC. The Pi has internet through my
home Wi-Fi (wlan0). Ethernet is the isolated lab link.

Do:
1. Find out my PC OS (Linux / Windows / WSL) and which interface the cable is on.
   If I'm on WSL2, check its networking mode. If it's NAT, explain the problem
   and give me the .wslconfig change (networkingMode=mirrored), or recommend
   running the PC code natively.
2. Give me exact commands to set a static IP on the PC's Ethernet interface:
   192.168.50.1/24, no gateway, no DNS (so my normal internet isn't affected).
3. Reach the Pi first (via its Wi-Fi IP, or I'll run commands on it by hand), then
   set a static IP on eth0 with NetworkManager (nmcli):
   192.168.50.10/24, no gateway, so the Pi's default route stays on Wi-Fi.
4. Set up SSH key login from the PC to pi@192.168.50.10 and add a "coldpi" host
   alias in ~/.ssh/config.
5. Run: sudo apt update && sudo apt full-upgrade -y on the Pi. Set the timezone to
   UTC or keep local time, but make sure NTP/time sync is active
   (timedatectl). Note: the Pi has no RTC battery by default, and time sync
   matters for the replay detection later.
6. Write docs/network_setup.md with the topology diagram, IPs, and the exact
   commands used, including how to undo them.

Done when:
- ping 192.168.50.10 works from the PC, and ping 192.168.50.1 works from the Pi.
- ssh coldpi works without a password.
- The Pi still has internet (ping 1.1.1.1) and the PC still has its normal internet.
- The settings survive a Pi reboot.
Stop after this.
```

**You check:** reboot the Pi → `ping 192.168.50.10` and `ssh coldpi` still work. `timedatectl` on the Pi shows `System clock synchronized: yes`.

---

## Task 0.2: Mosquitto broker with authentication

```text
TASK 0.2: Install and secure the Mosquitto MQTT broker on the Pi 5.

Do (over ssh coldpi):
1. sudo apt install -y mosquitto mosquitto-clients; enable and start the service.
2. Create /etc/mosquitto/conf.d/coldchain.conf:
   - listener 1883 192.168.50.10   (lab link only; no 0.0.0.0)
   - listener 1883 127.0.0.1       (local services on the Pi)
   - allow_anonymous false
   - password_file /etc/mosquitto/passwd
   - acl_file /etc/mosquitto/acl
   - persistence and logging set to sensible values (log to file + journald)
3. Create MQTT users with unique random passwords. Store them on the PC in
   shared/config/secrets.env (gitignored) and give me a secrets.env.example:
   - simulator : write lab/fridge01/sensors/primary, lab/fridge01/ctrl/telemetry,
                 lab/fridge01/energy
   - detector  : read lab/fridge01/#, write lab/fridge01/security/alerts
   - esp32     : write lab/fridge01/sensors/reference only (used in Part 3)
   - attacker  : write the same topics as simulator (the threat model is a
                 compromised/leaked credential; document this in
                 docs/threat_model.md)
   - admin     : read/write lab/# for debugging
4. Write the ACL file to match. Restart the broker and check the config is valid.
5. Firewall: install ufw (or nftables). Allow SSH (22) and MQTT (1883) only from
   192.168.50.0/24 (and later 192.168.60.0/24). Deny the rest inbound. Make sure
   I can't lock myself out: test SSH before closing the old session.
6. Test the negative cases: anonymous connect fails, a wrong password fails, and
   simulator can't subscribe to alerts / esp32 can't publish to primary
   (show the ACL denial in the broker log).
7. Write docs/broker_setup.md (config, users without passwords, ACL table,
   how to add a user, how to check logs).

Done when: all positive and negative tests pass and are shown in the output, and
the broker is active again after a reboot.
Stop after this.
```

**You check:** `sudo systemctl status mosquitto` shows active after a reboot. `mosquitto_sub -h 192.168.50.10 -t '#'` with no credentials is refused.

---

## Task 0.3: Repo skeleton, test publisher, Pi logger (first milestone)

```text
TASK 0.3: First milestone. Repo skeleton plus end-to-end MQTT test.

Do:
1. Create the repo structure from PROJECT_PLAN.md (empty __init__.py files and
   README placeholders where needed), git init, .gitignore (venv, secrets,
   datasets/raw large files if appropriate, __pycache__), README.md with the
   project summary.
2. PC: create a .venv and requirements.txt (paho-mqtt>=2, numpy, pandas,
   matplotlib, pyyaml, pytest, jsonschema). Install it.
3. shared/config/default.yaml: broker host/port, publish_interval_s=10, device_id,
   topic names. Secrets load from shared/config/secrets.env.
   Write one small shared config loader used by both PC and Pi code.
4. pc/tools/test_publisher.py: publishes {"device_id","sequence","timestamp",
   "temperature_c"} to lab/fridge01/sensors/primary every 10 s, as user simulator,
   with reconnect handling and clean Ctrl+C shutdown.
5. Pi: deploy (rsync over ssh, and add a scripts/deploy_pi.sh for later reuse)
   and make raspberry_pi/mqtt/subscriber.py: subscribes as detector, logs every
   message with receive time (UTC) to a JSONL file under
   /home/<user>/coldchain/data/raw/, and survives malformed JSON (logs it as
   invalid and doesn't crash). Pi gets its own venv.
6. Run both for at least 2 minutes and show me the Pi log.

Done when:
- The Pi log shows about 12 messages in 2 minutes with increasing sequence numbers.
- Sending a malformed payload with mosquitto_pub doesn't crash the subscriber.
STOP. Don't implement the refrigerator model. That's the next task.
```

**🚦 G0, you check:** run it yourself for 5 minutes. Count the messages, look at the sequence numbers, kill and restart the publisher, then make the first git commit. **Don't continue until the PC → Pi messaging is solid.**

---

# PART 1: Refrigerator Simulation

## Task 1.1: Refrigerator model (no MQTT)

```text
TASK 1.1: Implement the refrigerator physical/controller/energy model as pure
Python. No MQTT in this task.

Files: pc/simulation/temperature.py, compressor.py, energy.py, refrigerator.py,
plus tests in pc/tests/.

Requirements (see PROJECT_PLAN.md section 1.2):
- Fixed time step dt_s (config). Keep sim time separate from wall time and
  document the relationship (speedup factor).
- Temperature: first-order thermal model,
  dT/dt = (T_ambient - T)/tau_leak - cooling_rate*compressor + defrost_heat_rate*defrost
  (or an equivalent you justify). Configurable setpoint, initial temp, ambient,
  noise std. Noise only goes on the MEASURED value. The true state has no noise.
- Thermostat with hysteresis: ON above setpoint+band, OFF below setpoint-band.
  Minimum ON and minimum OFF times (compressor protection).
- Defrost: a periodic schedule (e.g. every N hours for M minutes). During defrost
  the compressor is forced OFF and the heater is ON.
- Energy: compressor_power_w, standby_power_w, defrost_heater_power_w;
  per-step energy_wh and cumulative_energy_wh.
- A step() that returns an immutable "TrueState" record (sim_time_s,
  true_temperature_c, measured_temperature_c, compressor_actual,
  defrost_actual, power_w, energy_wh_cumulative).
- An "override hook" interface (e.g. force_defrost(start, duration)) that
  defaults to disabled. Part 2 will use it. Leave it unused for now and
  document it.
- All parameters in shared/config/simulation.yaml, with realistic default values
  and the source/justification of each in a comment (label them "simulated
  parameters").
- Seeded RNG.

Tests (pytest):
- Temperature falls when the compressor is ON and rises when OFF; rises faster during defrost.
- No rapid oscillation: min ON/OFF times are respected; count switches per hour.
- Energy is monotonic and equals the integral of power * time (within tolerance).
- Same seed -> identical output.
- A 7-simulated-day run finishes without errors and temperatures stay in a plausible range.

Also: pc/tools/plot_offline_run.py makes a quick 24 h sim plot (temp, states,
power) as a PNG so I can sanity-check the cycles.
Stop after this.
```

**You check:** open the PNG. Do you see regular sawtooth compressor cycles around the setpoint and a temperature bump at each defrost? Does `pytest` pass?

---

## Task 1.2: Schemas, simulator publisher, Pi ingestion

```text
TASK 1.2: MQTT topics, JSON schemas, the simulator publisher, and Pi ingestion
with validation.

Do:
1. shared/schemas/: JSON Schema files for primary temperature, controller
   telemetry, energy, (later) reference, and alert. Every message has:
   device_id, run_id, sequence (per publisher, per topic, monotonic),
   timestamp (UTC wall clock at publish), sim_time_s, plus values with units.
   Controller uses compressor_reported / defrost_reported (0/1).
   Energy uses power_w, energy_wh_cumulative.
   Document them in docs/mqtt_schema.md, with the topic table from the plan.
   Decision to document: "timestamp" is always wall-clock publish time, even
   with speedup > 1. sim_time_s carries simulated time.
2. pc/simulation/run_simulator.py: wraps the model from 1.1. Each step it:
   a) writes the TrueState to a ground-truth CSV (datasets/baseline/<run_id>/ground_truth.csv)
   b) builds the REPORTED messages through a separate "reporting layer"
      (pc/simulation/reporting.py). For now it's the identity mapping, but it's
      the place where Part 2 will plug in manipulation.
   c) publishes the 3 topics as user simulator, QoS 1.
   CLI: --run-id, --duration, --speedup, --seed, --config. Saves a copy of the
   config + git commit hash into the run folder.
3. Pi: upgrade raspberry_pi/mqtt/subscriber.py into an ingestion service:
   validates against the schemas, stores valid messages (SQLite at
   ~/coldchain/data/coldchain.db with one table per topic, plus raw JSONL),
   stores invalid ones in an "invalid_messages" table with the reason, and never
   crashes on bad input. Records receive_time for every message.
4. Integration test: run 30 sim-minutes at speedup that fits in ~3 real minutes.
   Then query the Pi DB: per-topic counts match the published counts, and
   sequences have no gaps.
5. Send 5 malformed/invalid messages (bad JSON, missing field, wrong type,
   string temperature, unknown device_id) and show they land in invalid_messages.

Done when: all of the above is shown in the output; pytest passes on both PC and Pi code.
Stop after this.
```

**You check:** `sqlite3 ~/coldchain/data/coldchain.db "select count(*) from primary_temperature"` on the Pi matches the PC's sent count.

---

## Task 1.3: Baseline dataset, plots, quality report

```text
TASK 1.3: Collect and document the normal baseline (PROJECT_PLAN.md section 1.4).

Do:
1. pc/tools/export_from_pi.py: pulls a run's data from the Pi DB (over ssh/scp)
   into datasets/baseline/<run_id>/received_*.csv.
2. Run at least 5 baseline runs with different seeds, initial temperatures,
   ambient temperatures and durations (at least one long run of 7 sim-days, a
   few of 24-48 sim-hours). Name them baseline-001...; mark which ones are
   reserved for DEVELOPMENT vs final EVALUATION (e.g. 3 dev / 2 eval) in
   datasets/baseline/index.csv. Eval runs must not be used for tuning later.
3. pc/analysis/plot_run.py: for each run, temperature (true vs measured vs
   received), compressor/defrost states, power + cumulative energy. PNG to
   experiments/results/baseline/.
4. pc/analysis/quality_check.py: missing sequences, duplicates, out-of-range
   values, timestamp monotonicity, publish->receive latency stats, true vs
   received equality (should be identical except for noise). Output a markdown
   report.
5. Baseline statistics that Part 3 will reuse: compressor ON/OFF duration
   distributions, switches/hour, defrost duration, power levels, daily energy.
   Save as JSON in datasets/processed/baseline_stats.json.
6. docs/baseline.md: description, parameter table, run table, plots, quality results.
7. Update README: "Reproduce a normal run" section with exact commands.

Done when: the quality report shows 0 gaps / 0 duplicates (or explains any), the
plots are understandable, and the README instructions work from a clean clone.
Stop after this. This is the Part 1 gate.
```

**🚦 G1, you check (the plan's Part 1 checklist):**
- [ ] A clean clone + README commands reproduce `baseline-001` with identical ground truth (same seed).
- [ ] The plots show sensible cycles. Baseline data has no attack labels.
- [ ] Parameter table documented. All Part 1 deliverables exist.
- [ ] Commit + tag `v1-simulation`.

---

# PART 2: Attack Generation

## Task 2.1: Attack framework and experiment runner

```text
TASK 2.1: Build the attack experiment framework. No concrete attacks yet,
apart from a no-op "null attack" used as a control.

Do:
1. pc/attacks/base.py: Attack interface with start(), stop(), is_active(),
   and a description of the threat scenario. Attacks connect with the
   "attacker" MQTT user (the compromised-credential threat model from
   docs/threat_model.md).
2. Support two injection modes, configurable per experiment, and document both:
   - "inject": the attacker publishes in PARALLEL with the legitimate simulator.
   - "substitute" (simulated MITM): during the attack window the simulator's
     reporting layer hands that topic's output to the attack instead of
     publishing it. This must NOT change the TrueState.
3. pc/attacks/attack_runner.py: reads an experiment YAML from
   experiments/configurations/ (experiment_id, simulator config + seed,
   attack type, mode, start offset, duration, intensity/params, expected effect).
   It starts the simulator, starts/stops the attack at the configured sim times,
   and writes to datasets/attacks/<experiment_id>/:
   ground_truth.csv, sent_messages.jsonl (EVERY message published by simulator
   AND attacker, with a "source" field that stays local and is NOT in the MQTT
   payload), labels.csv (attack intervals in wall + sim time),
   metadata.json (config, git hash, start/end, expected effect,
   observed effect placeholder).
4. Only one attack active per experiment (enforce it).
5. Experiment "control-001" with the null attack: verify the output is
   structurally identical to a baseline run with the same seed (ground truth
   identical).
Done when: control-001 works and pytest covers the runner timing (attack
active exactly within its window).
Stop after this.
```

**You check:** `control-001/ground_truth.csv` is identical to the baseline with the same seed (`diff`).

---

## Task 2.2: Attack 1, temperature spoofing

```text
TASK 2.2: Implement Attack 1, temperature spoofing / false data injection
(PROJECT_PLAN.md 2.2) in pc/attacks/spoofing.py.

- Variants: constant value (e.g. 4.0 °C "everything is fine" while the true
  temp rises), offset from the true value (e.g. -3 °C), and optionally slow drift.
- Publishes to lab/fridge01/sensors/primary using valid schema fields. Decide
  and document how the attacker picks device_id and sequence numbers
  (realistic attacker: copies the device_id; test both "naive" sequence =
  own counter and "smart" sequence = continues the legitimate counter).
- Experiment configs:
  spoof-const-plausible, spoof-const-abnormal (e.g. -20 °C or 40 °C),
  spoof-offset, in both inject and substitute modes where meaningful.
  To make spoofing matter, include one where the true temperature is
  rising (e.g. during defrost or a forced compressor failure via the
  override hook, documented as part of the scenario).
- After each run: a script computes |reported - true| over the attack window
  and checks the Pi DB received the spoofed messages.
Done when: each config runs twice with identical results (same seed), and the
Pi DB contents match sent_messages.jsonl.
Stop after this.
```

---

## Task 2.3: Attack 2, replay

```text
TASK 2.3: Implement Attack 2, replay (PROJECT_PLAN.md 2.3) in pc/attacks/replay.py.

- Capture tool: records a segment of legitimate primary-temperature payloads
  (from a baseline/control run's sent_messages or a live subscription as
  admin) into datasets/attacks/captures/<capture_id>.jsonl, keeping the
  original payloads + original receive times.
- Replay variants:
  a) verbatim: original payloads unchanged (stale timestamps, old sequences)
  b) re-timed: same values and original timing pattern, but published now.
     Keep the stale measurement timestamp as the plan asks
  c) (optional, document as "advanced attacker") timestamps refreshed and
     sequence continued. This is the hard case for detection; make it clear
     that only the independent reference sensor / physics consistency can
     catch it.
- Record capture_id, replay interval and variant in metadata.
- Show in a script that the replayed values differ from the current ground
  truth and that the timestamps/sequences are visibly old/repeated in the Pi DB.
Done when: replay-verbatim, replay-retimed (and optional replay-refreshed) are
reproducible.
Stop after this.
```

---

## Task 2.4: Attack 3, controller-state manipulation

```text
TASK 2.4: Implement Attack 3, controller-state manipulation (PROJECT_PLAN.md 2.4)
in pc/attacks/controller_manipulation.py.

Scenario: forced defrost/heating while reporting normal cooling.
- ACTUAL side: use the simulator's override hook (from 1.1) to force
  defrost=1, compressor=0 for the attack window. This is the ONE attack that is
  allowed to change ground truth. Mark it explicitly in metadata
  ("ground_truth_modified": true, with the reason).
- REPORTED side: the manipulation module rewrites controller telemetry to
  defrost_reported=0, compressor_reported=1 (and a variant that just freezes
  the last normal report).
- Energy: decide and document 2 variants:
  (i) energy telemetry stays honest (it reflects the actual heater power),
  (ii) energy telemetry is also falsified to look like normal compressor power.
- Temperature in ground truth must reflect the ACTUAL forced defrost.
  The reported primary temperature stays honest in this attack (one attack
  at a time).
- ground_truth.csv must contain actual AND reported controller values side by side.
Done when: plots show the reported vs actual mismatch and the true
temperature rising; the config is reproducible.
Stop after this.
```

---

## Task 2.5: Attack dataset, plots, verification

```text
TASK 2.5: Build and verify the labeled attack dataset (PROJECT_PLAN.md 2.5).

Do:
1. Run every attack experiment config plus a control run with the SAME simulator
   config/seed. Split: development experiments vs held-out evaluation
   experiments (different seeds/start times/intensities). Record it in
   datasets/attacks/index.csv.
2. pc/analysis/plot_experiment.py: for each experiment, overlay ground truth,
   received values, and the shaded attack interval; controller actual vs
   reported; energy. PNGs to experiments/results/attacks/.
3. pc/analysis/verify_attacks.py: automated checks, i.e. labels match when
   attacker messages were sent; outside the attack window reported == true;
   ground truth unchanged vs control for spoofing/replay; ground truth
   changed ONLY for controller manipulation; Pi DB == sent log. Fill
   "observed effect" in each metadata.json.
4. docs/attacks.md: per attack, the scenario, threat model, parameters, expected vs
   observed effect, plots, and the limitations of the simulated attacker / lab
   MQTT environment (e.g. attacker uses leaked credentials, no real MITM,
   same LAN).
5. README: "Reproduce attacks" section.
Done when: verify_attacks.py passes on all experiments.
Stop. This is the Part 2 gate.
```

**🚦 G2, you check:**
- [ ] Re-run one experiment per attack from a clean state → identical results.
- [ ] Each plot clearly shows the attack effect.
- [ ] Commit + tag `v2-attacks`.

---

# PART 3: Edge Defense on Pi 5 + ESP32

## Task 3.1: Pi detection application skeleton

```text
TASK 3.1: Build the Pi detection application framework (PROJECT_PLAN.md 3.1).
No detection rules yet besides a trivial "heartbeat" detector.

Structure under raspberry_pi/:
- mqtt/ingestion.py: the existing validated ingestion, refactored to put
  messages on an internal queue.
- detection/base.py: Detector interface: consumes messages, keeps its own
  state, emits Alert objects. Each detector runs isolated (try/except +
  error counters, or separate processes/threads), so one crashing detector
  can't stop ingestion or the others. A crashed detector raises a
  "detector_health" alert.
- alerts/: alert schema (alert_id, type, severity, detector, timestamp,
  experiment_id/run_id, triggering message refs, evidence dict, reason text).
  Publishes to lab/fridge01/security/alerts and stores in the SQLite alerts table.
- Structured JSON logs with timestamps + run IDs.
- services/: systemd unit(s) (coldchain-ingest, coldchain-detect, or one
  service), with Restart=on-failure, start after mosquitto, enabled at boot.
  The detection service must never affect the mosquitto service.
- Replay-to-detector tool: feed a recorded experiment (from the DB or JSONL)
  through the detectors offline, faster than real time, with identical results
  to live mode. This is essential for the evaluation in 3.7.
Done when: after a reboot both services are active, a live simulator run is
ingested, the heartbeat detector emits an alert visible with
mosquitto_sub -t lab/fridge01/security/alerts, and killing the detector
process doesn't stop ingestion.
Stop after this.
```

---

## Task 3.2: ESP32 reference sensor + Pi Wi-Fi lab network

**Hardware to have ready:** ESP32 dev board, **DS18B20 waterproof probe** (±0.5 °C, fits inside a real fridge or an ice-water cup) + a 4.7 kΩ pull-up resistor, *or* an SHT31 (±0.3 °C, I²C). USB cable to the PC.

```text
TASK 3.2: Integrate the ESP32 reference sensor (PROJECT_PLAN.md 3.2, ESP32 part).

1. Lab Wi-Fi: turn the Pi's wlan0 into an isolated WPA2 hotspot "coldchain-lab"
   192.168.60.1/24 using NetworkManager (nmcli hotspot / shared mode),
   NO internet forwarding to it. Warn me that the Pi loses its home-Wi-Fi
   internet. Make sure all apt/pip installs are done first, or tell me how to
   switch back. Add mosquitto listener 192.168.60.1:1883 and ufw rules for
   192.168.60.0/24 (MQTT only). Document in docs/network_setup.md.
2. Firmware in esp32/reference_temperature_sensor/ (PlatformIO project,
   Arduino framework). The sensor is a DS18B20 on GPIO4 unless I say otherwise:
   - Wi-Fi + MQTT (PubSubClient or esp-mqtt) as user esp32, auto-reconnect.
   - NTP sync from the Pi (install/configure chrony on the Pi as an NTP server
     for 192.168.60.0/24) so timestamps are UTC; if NTP isn't synced, send
     timestamp=null + "time_synced": false instead of a wrong time.
   - Publishes to lab/fridge01/sensors/reference every N s (config):
     device_id "fridge01-esp32-ref", sequence (with a boot_id so reboots are
     distinguishable), timestamp, temperature_c, sensor_status
     ("ok" | "disconnected" | "invalid"). DS18B20 -127 / 85 °C error values
     map to invalid/disconnected.
   - Credentials in a gitignored secrets.h + secrets.example.h.
   - Give me the wiring diagram (text) and exact flash commands.
3. Pi: add the reference schema to ingestion and verify messages arrive.
4. CONTROLLED COMPARISON PROCEDURE (this is required by the plan's
   "experimental limitation"). Implement a simulator "reference-coupled"
   mode: the PC simulator subscribes (as a read-only user you add to the ACL)
   to the reference topic and drives its true temperature from the physical
   reading (plus its own model noise), so that in normal operation primary and
   reference SHOULD agree within a tolerance. Document clearly: physical
   reference = real measurement; primary = simulated value coupled to it for
   the experiment. The standalone simulator mode stays available.
   Also describe the physical setup options (probe in a real fridge,
   ice-water bath, room air) in docs/reference_sensor.md.
5. Characterize normal agreement: run 1-2 hours coupled, measure the primary -
   reference difference distribution, and propose a tolerance with
   justification (sensor accuracy + noise + latency).
Done when: the Pi receives ESP32 data continuously; unplugging the sensor
yields sensor_status != ok; unplugging the ESP32 stops messages (needed for
3.3); the agreement stats are saved in datasets/processed/reference_agreement.json.
Stop after this.
```

**You check:** pull the probe → status changes; ESP32 powered off → messages stop; power on → it reconnects without you doing anything.

---

## Task 3.3: Defense 1, sensor comparison + telemetry integrity

```text
TASK 3.3: Implement Defense 1 in raspberry_pi/detection/sensor_integrity.py
(PROJECT_PLAN.md 3.2, Pi part). Tune ONLY on development runs.

Sub-detectors (each emits its own alert type):
a) reference_disagreement: |primary - reference| > tolerance (from
   reference_agreement.json), sustained for K of the last N samples, with time
   alignment (nearest reference within max_age_s). Evidence: both values,
   the difference, window stats.
b) stale_timestamp: message timestamp older than receive_time - max_skew_s,
   or in the future beyond the skew.
c) sequence_anomaly: repeated / decreasing / large-jump sequences per device+topic
   (handle ESP32 reboots via boot_id).
d) duplicate_payload: hash of (values + timestamp) seen before within a window;
   also detect repeated value *patterns* (e.g. a replayed segment), documented
   as heuristic.
e) reference_unavailable: no reference message for > T s, or sensor_status !=
   ok -> a SENSOR AVAILABILITY alert (severity lower, type distinct), and while
   it's unavailable, reference_disagreement is suspended, NOT turned into a
   spoofing alert.
- All thresholds go in raspberry_pi/config/detection.yaml with a comment on why
  each value was chosen.
- Unit tests with synthetic message streams for every sub-detector, including
  "sensor disconnected must not produce a spoofing alert".
- Run the offline replay tool on: dev control runs (count false positives),
  spoofing and replay dev experiments (show the alerts), and a live ESP32
  disconnection test.
Done when: the expected alerts fire on the dev experiments, FPs on control are
reported, and the disconnection test produces only availability alerts.
Stop after this.
```

---

## Task 3.4: Defense 2, compressor & controller-state monitoring

```text
TASK 3.4: Implement Defense 2 in raspberry_pi/detection/compressor_monitor.py
(PROJECT_PLAN.md 3.3). Use datasets/processed/baseline_stats.json for normal
behavior. Tune only on development runs.

- Features from REPORTED controller telemetry: ON duration, OFF duration,
  switches/hour, defrost duration and interval.
- cycle_anomaly: durations outside the baseline range (e.g. beyond p1/p99 or
  mean ± k·std, justify it), excessive switching, compressor ON continuously
  > max.
- state_consistency (physics checks across topics):
  * reported compressor ON but temperature trend rising over a window
    (slope > threshold, outside defrost), or reported OFF but falling
  * reported state vs power: compressor ON should mean power ≈ compressor
    power; a heater-level power while defrost_reported=0 is inconsistent
  * reported defrost=0 while the temperature rises at defrost-like rates
- Every alert logs the features and evidence.
- Also add "abnormal compressor cycle" experiments if they don't exist yet
  (e.g. short-cycling via a simulator fault override; mark ground truth),
  as listed in the plan's evaluation table.
- Unit tests + offline replay on dev: controller-manipulation experiments
  (both energy variants from 2.4) and control runs (FP count).
Done when: controller manipulation and abnormal-cycle dev experiments raise
traceable alerts; FP rate on control is measured.
Stop after this.
```

---

## Task 3.5: Defense 3, energy anomaly detection

```text
TASK 3.5: Implement Defense 3 in raspberry_pi/detection/energy_monitor.py
(PROJECT_PLAN.md 3.4). Tune only on development runs.

- Validate energy telemetry: cumulative energy monotonic; delta energy
  ≈ power × Δt (within tolerance); units correct.
- power_state_mismatch: reported compressor state vs expected power level.
- high_consumption / continuous_consumption: rolling-window energy vs the
  baseline distribution (moving-window mean ± k·std or percentile), and
  sustained high power longer than normal max ON time.
- energy_accumulation: daily/hourly energy above baseline.
- Correlate: attach recent temperature/controller events to energy alerts as
  evidence.
- Add an "abnormal energy consumption" experiment if not yet present (e.g.
  degraded compressor efficiency / stuck heater via override; mark ground
  truth).
- Unit tests + offline replay on dev experiments and control runs.
Done when: designed energy anomalies are detected, the energy calculations are
validated by tests, and FP behavior on control runs is reported.
Stop after this.
```

---

## Task 3.6: Integration, fault isolation, resource & latency

```text
TASK 3.6: Integrate and operate the complete Edge defense (PROJECT_PLAN.md 3.5).

- All three detectors running live in the systemd service on the Pi, with the
  PC simulator/attack runner + ESP32 connected.
- Common alert topic + alerts table; alert fields: type, severity, timestamp,
  experiment_id, detector, evidence. Optional: an alert de-duplication /
  correlation layer that groups alerts from several detectors on the same
  incident (keep the raw alerts too).
- Fault-isolation test: inject an exception into one detector (test flag) and
  show the others keep producing alerts and ingestion keeps going, plus a
  detector_health alert.
- Measurement tool raspberry_pi/tools/measure_resources.py: CPU %, RSS memory
  per service, Pi temperature/throttling (vcgencmd), sampled every second
  during experiments and saved to CSV.
- Detection latency: (alert time - first attack message receive time) per
  detected event, and (receive time - publish timestamp) for transport.
  Clock sync between PC and Pi matters: check the offset (chrony/timedatectl)
  and report it.
- Load test: increase the publish rate (e.g. 1, 10, 50 msg/s) and report
  CPU/RAM/latency/dropped messages.
Done when: a full live run with one attack of each type produces alerts end to
end, and the resource/latency CSVs + summary are in experiments/results/edge/.
Stop after this.
```

---

## Task 3.7: Evaluation

```text
TASK 3.7: Evaluate the detection system (PROJECT_PLAN.md 3.6).

- Freeze detection.yaml (commit it) BEFORE touching evaluation data.
- Unit of evaluation: report BOTH
  (1) attack-event level: an event is detected if a correct-type alert fires
      within its window (+ grace period); FP = an alert outside any attack window;
  (2) message/window level: per fixed time window, label vs alert.
  Document the definitions in docs/evaluation.md.
- Run on the HELD-OUT evaluation experiments only: normal, spoofing, replay,
  controller manipulation, abnormal compressor cycle, abnormal energy,
  reference sensor disconnected.
- Metrics PER ATTACK TYPE and overall: recall, precision, F1, FPR, detection
  latency (median/p95), plus Pi CPU/RAM.
- Comparisons: (a) no defense (baseline: every attack goes undetected; show
  what the operator would have seen), (b) each defense alone, (c) the combined
  system, (d) the optional DL detector if 3.7b is done.
- Output: experiments/results/evaluation/metrics.csv, tables in markdown,
  confusion matrices, latency plots.
- Honestly list the failure cases (e.g. the "refreshed replay" without the
  reference sensor) and why.
Done when: all tables/plots are generated by one command:
python -m pc.analysis.evaluate --split eval
Stop after this.
```

### Task 3.7b *(optional)*: LSTM Autoencoder

```text
TASK 3.7b (optional): Evaluate a time-series anomaly detector against the rule
baseline (PROJECT_PLAN.md 3.3/3.4 optional model).

- Train an LSTM Autoencoder (PyTorch, small) on the PC using ONLY development
  baseline runs (normal data). Features: temperature, reported states, power
  in sliding windows. Threshold from a validation split of normal data.
- Export to ONNX (or TFLite) and run inference on the Pi as an extra detector
  (onnxruntime), measuring CPU/RAM/latency.
- Evaluate on the same held-out experiments with the same metrics as 3.7.
- Report fairly: if the rules are as good or better, say so. Don't tune on eval data.
Done when: there's a comparison table rules vs LSTM-AE vs combined, with Pi cost.
Stop after this.
```

---

## Task 3.8: Dashboard and final documentation

```text
TASK 3.8: Final dashboard and documentation (PROJECT_PLAN.md 3.7).

Dashboard (runs on the Pi, viewed from the PC browser at http://192.168.50.10:<port>,
lab interface only, with simple login):
- Choose something light for the Pi (e.g. Streamlit or a small Flask/FastAPI +
  Chart.js page reading the SQLite DB; Grafana only if justified). Justify it.
- Live panels: primary temperature and ESP32 reference temperature as SEPARATE
  labeled series (simulated vs physical), compressor/defrost reported states,
  power and cumulative energy, live alerts feed, alert history table with
  experiment IDs, filtering by run/experiment.
- systemd service for it.

Documentation:
- docs/architecture.md with a system architecture diagram (Mermaid) + data flow.
- Consolidate docs: MQTT topics/schema, broker security, threat model,
  attack procedures, defense logic (each rule, thresholds and why),
  evaluation results, Pi resource measurements, limitations (simulated vs
  physical, lab network, credential threat model, small dataset).
- README: full reproduction from scratch (Pi setup -> baseline -> attacks ->
  defense -> evaluation -> dashboard) with exact commands.
- docs/report_outline.md: a final technical report skeleton with each section
  pointing to the figures/tables generated.
Final check: from a fresh clone, follow the README on a clean run and list
anything that didn't work.
Stop after this. The project is complete.
```

**🚦 G3, you check (final):**
- [ ] The dashboard shows live data + alerts during an attack run.
- [ ] `evaluate --split eval` regenerates every metric table.
- [ ] Every deliverable of Part 3 in PROJECT_PLAN.md exists.
- [ ] Commit + tag `v3-defense`.

---

## Reusable helper prompts

**When the agent goes off-scope:**
```text
Stop. You're working outside the current task (<task id>). Revert or set aside
the out-of-scope changes, list them, and finish only <task id>'s "Done when" criteria.
```

**Resuming in a new session:**
```text
Read PROJECT_PLAN.md, AGENT_TASKS.md and the git log. Tell me which task was
last completed and whether its "Done when" criteria are met (run the checks).
Then wait for me to give you the next task prompt.
```

**Before each gate:**
```text
Audit the current part against PROJECT_PLAN.md: go through every checkbox and
completion check of Part <N>, mark each as done / partial / missing with the
evidence (file, command output). Don't fix anything yet. Just report.
```
