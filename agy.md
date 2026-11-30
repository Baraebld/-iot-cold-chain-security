# agy.md — Antigravity Test Prompts (read-only verification)

Use these prompts in **Antigravity** to *test* each part after the build agent finishes it.
The test agent **never edits the project**. It only reads, runs, and reports.

How to use:
1. Open the repo `iot-cold-chain-security/` in Antigravity.
2. Paste **Prompt T-00 (Tester rules)** first, every new session.
3. Paste the prompt for the part you want to test (T-0, T-1, T-2, T-3, or T-FINAL).
4. The agent writes one report to `test_reports/<part>_<date>.md` and prints the same summary in chat.
5. If a check FAILS → copy the "Failures" section of the report back to the **build agent** (not Antigravity) to fix.

Commands in the **Command Cheat Sheet** (end of file) are the *expected* names from `AGENT_TASKS.md`. Every test prompt makes Antigravity confirm the real commands from the README and report them, so the report is the source of truth for what to type.

---

## Prompt T-00 — Tester rules (paste first, every session)

```text
You are a READ-ONLY TEST AGENT for the "IoT Cold-Chain Security" project.
Spec: PROJECT_PLAN.md. Task list: AGENT_TASKS.md. Read both first.

STRICT RULES
1. Do NOT edit, create, delete, rename or reformat ANY project file:
   no source code, configs, schemas, docs, README, .gitignore, systemd units,
   Mosquitto config, firewall rules, ESP32 firmware. No git commit, no git
   checkout/reset/stash, no pip/apt install, no "quick fixes".
   If something is broken, REPORT it. Do not fix it.
2. The ONLY things you may write:
   - your report: test_reports/<part>_<YYYY-MM-DD>.md
   - scratch output under test_reports/tmp/
   - data produced by the project's own commands when you run them, using
     run/experiment IDs prefixed "agytest-" so they never overwrite real data.
   Never delete or modify existing datasets, DB rows or results.
3. You may: read files, run the project's tests (pytest), run the project's
   own scripts/commands as documented in README, use mosquitto_pub/sub, ssh to
   the Pi (ssh coldpi or ssh pi@192.168.50.10), query SQLite read-only
   (sqlite3 -readonly ...), check systemctl status / journalctl.
   Do not stop/disable services unless a test explicitly says so, and restore
   them right after (restart is allowed only where the test says).
4. Secrets: never print passwords. Show "****" instead.
5. Evidence: every PASS/FAIL needs proof — the exact command you ran and the
   relevant output lines (trimmed). No claim without running it.
   If you cannot run a check (hardware missing, Pi unreachable), mark it
   BLOCKED with the reason, not PASS.
6. If a command needs me physically (unplug sensor, reboot, power the ESP32),
   stop, tell me exactly what to do, and wait for "done".

REPORT FORMAT (use exactly this, in the file AND in chat):
# Test Report — <Part> — <date/time UTC>
## Summary
| Result | Count |
|---|---|
| PASS | n |
| FAIL | n |
| WARN | n |   (works but deviates from spec / risky)
| BLOCKED | n |
**Verdict:** READY FOR NEXT PART / NOT READY (one line why)
## Results
| ID | Check | Result | Evidence (command → key output) |
|---|---|---|---|
## Failures (copy-paste ready for the build agent)
For each FAIL: ID, what was expected (quote the spec line), what happened,
command to reproduce, likely file(s) involved. No fixes, just facts.
## Warnings
## How to run this part (verified commands)
A short list of the REAL commands you confirmed work (from README / code),
e.g. start broker, start simulator, run tests, open dashboard.
## Environment
PC OS, Python version, Pi OS, Mosquitto version, git commit hash tested.

Acknowledge these rules in one line, then wait for the part prompt.
```

---

## Prompt T-0 — Test Part 0 (network, broker, first milestone)

```text
TEST PART 0 (Tasks 0.1–0.3). Read-only rules from T-00 apply.

Checks:
NET-1  PC reaches Pi: ping -c 4 192.168.50.10 (0% loss).
NET-2  Pi reaches PC: ssh coldpi "ping -c 4 192.168.50.1".
NET-3  Passwordless SSH works: ssh -o BatchMode=yes coldpi "echo ok".
NET-4  Pi still has internet via Wi-Fi (ssh coldpi "ping -c 2 1.1.1.1") and the
       PC default route is NOT on the lab interface (show ip route / route print).
NET-5  Pi time sync: ssh coldpi "timedatectl" → synchronized: yes.
       Also measure PC↔Pi clock offset (compare `date -u +%s.%N` on both) and report it.
NET-6  Static IP config persists: show the nmcli connection for eth0 is manual
       192.168.50.10/24, autoconnect yes (read-only: nmcli con show).
BRK-1  Mosquitto active + enabled: systemctl is-active / is-enabled mosquitto.
BRK-2  Listeners: ssh coldpi "sudo ss -tlnp | grep 1883" → bound ONLY to
       192.168.50.10 and 127.0.0.1 (and 192.168.60.1 if Part 3 done). FAIL if 0.0.0.0 or ::.
BRK-3  Config read: allow_anonymous false, password_file, acl_file present
       (cat /etc/mosquitto/conf.d/*.conf — do not edit).
BRK-4  Anonymous connect refused (mosquitto_sub -h 192.168.50.10 -t '#' -C 1 -W 5).
BRK-5  Wrong password refused.
BRK-6  ACL positive: simulator can publish to lab/fridge01/sensors/primary and
       admin/detector receives it (use topic payload {"agytest":true}).
       NOTE: publish only clearly-marked agytest payloads.
BRK-7  ACL negative: simulator cannot read alerts; esp32 cannot publish to
       primary (show the message is NOT received by an admin subscriber).
BRK-8  Firewall: ssh coldpi "sudo ufw status verbose" (or nft list ruleset) —
       1883/22 only from lab subnets; default deny incoming.
BRK-9  Secrets: shared/config/secrets.env exists, is gitignored
       (git check-ignore -v), and no password appears in git history
       (git log -p | grep -i -E 'password|passwd' — report matches without values).
MS-1   Repo structure matches PROJECT_PLAN.md "Suggested repository structure"
       (list missing/extra top-level dirs).
MS-2   Run the test publisher for 2 minutes (README command); count messages on
       the Pi log for that window: expect ~12, sequence strictly +1, no gaps.
MS-3   Malformed payload robustness: mosquitto_pub (as simulator) 'not json'
       and '{"temperature_c":"abc"}' → subscriber still running afterwards
       (systemctl status or ps), invalid entries logged.
MS-4   Reboot resilience: ask me before rebooting the Pi. After "done":
       repeat NET-1, NET-3, BRK-1, MS-2 (30 s is enough).

Verdict rule: READY only if every NET/BRK/MS check is PASS (WARN allowed).
Write test_reports/part0_<date>.md and print the summary.
```

---

## Prompt T-1 — Test Part 1 (simulation + baseline) → Gate G1

```text
TEST PART 1 (Tasks 1.1–1.3, Gate G1). Read-only rules from T-00 apply.
Use run IDs starting with "agytest-".

A. Code & unit tests
SIM-1  PC: activate .venv, run pytest for pc/ (and shared/). Report passed/failed/skipped.
SIM-2  Pi: ssh coldpi, run pytest for raspberry_pi/ in its venv.
SIM-3  Separation check (read code): pc/simulation model files import NO MQTT
       library; reporting layer is a separate module; ground truth and reported
       values are separate structures. Quote file:line evidence.
SIM-4  Config: shared/config/simulation.yaml has setpoint, hysteresis band,
       min ON/OFF times, defrost schedule, powers (W), noise std, dt_s, seed;
       values labelled as simulated. List them in a table.

B. Model behaviour (run the offline sim, no MQTT, e.g. 24 sim-hours, seed 42)
SIM-5  Temperature falls when compressor ON, rises when OFF, rises faster in
       defrost: compute mean dT/dt for each state from the output; show numbers.
SIM-6  Hysteresis: switches/hour, min ON duration, min OFF duration — all
       respect configured minimums. Report min/mean/max ON & OFF durations.
SIM-7  Energy: cumulative energy monotonic; |Σ(power·dt) − energy_cumulative| < 1%.
       State units (W, Wh/kWh).
SIM-8  Determinism: run twice with the same seed → ground truth identical
       (hash both CSVs). Different seed → different.
SIM-9  Long run: 7 sim-days at max speedup finishes, temperatures stay in a
       plausible range (report min/max), no errors.

C. MQTT end-to-end
SIM-10 Run the simulator with MQTT, run_id agytest-e2e, ~30 sim-min (README
       command). Compare per-topic sent count vs Pi DB count
       (sqlite3 -readonly). Expect equal; sequences no gaps/duplicates.
SIM-11 Schema: pick 3 received messages per topic and validate against
       shared/schemas/*.json (use a python one-liner in test_reports/tmp).
       Check device_id, run_id, sequence, timestamp UTC "Z", units in names.
SIM-12 Invalid input: send 5 bad messages (bad JSON, missing field, wrong type,
       string temp, unknown device_id) as simulator → all 5 in invalid_messages
       with a reason; ingestion still running.
SIM-13 Latency: publish→receive latency median/p95 for agytest-e2e.

D. Baseline dataset & docs (Gate G1)
SIM-14 datasets/baseline/ has ≥ 5 runs, index.csv marks dev vs eval, each run
       folder has config copy + git hash + ground_truth + received data.
SIM-15 Re-run the project's quality_check on 2 baseline runs: 0 gaps, 0 dups,
       no impossible values (or documented explanation).
SIM-16 Plots exist for each run in experiments/results/baseline/ — open 2 and
       describe what you see (cycles around setpoint? defrost bumps?).
SIM-17 datasets/processed/baseline_stats.json exists with ON/OFF durations,
       switches/hour, defrost, power, daily energy.
SIM-18 No attack labels/fields anywhere in baseline data (grep).
SIM-19 Reproducibility: follow README "reproduce a normal run" EXACTLY into a
       fresh run_id agytest-repro with baseline-001's seed/config → ground
       truth identical to baseline-001 (hash compare, ignoring wall-clock columns
       if documented).
SIM-20 docs/baseline.md has description + parameter table; docs/mqtt_schema.md
       has the topic table.

Verdict rule: G1 READY only if SIM-1…SIM-20 have no FAIL.
Write test_reports/part1_<date>.md and print the summary.
```

---

## Prompt T-2 — Test Part 2 (attacks) → Gate G2

```text
TEST PART 2 (Tasks 2.1–2.5, Gate G2). Read-only rules from T-00 apply.
Use experiment IDs starting with "agytest-". Copy existing experiment YAMLs into
test_reports/tmp/ and change only the ID there if the runner needs a config file —
never edit files in experiments/configurations/.

A. Framework
ATK-1  pytest for pc/attacks passes.
ATK-2  Separation (read code): attack logic only in pc/attacks/; simulator does
       not import attack modules except through the documented reporting hook.
ATK-3  Attacks use the "attacker" MQTT user (confirm in code/config, and in
       mosquitto log for one run).
ATK-4  One-attack-at-a-time is enforced: run the runner with a config listing
       2 attacks (in tmp) → it must refuse. Report the message.
ATK-5  Control: run control experiment as agytest-control → ground_truth.csv
       identical to the baseline with the same seed.
ATK-6  Each experiment folder contains ground_truth.csv, sent_messages.jsonl,
       labels.csv, metadata.json (with expected + observed effect). Check all
       existing experiments, list any incomplete ones.
ATK-7  "source" field exists only in local logs, NOT in MQTT payloads on the Pi.

B. Attack 1 — Spoofing
ATK-8  Run spoof-const-abnormal and spoof-offset as agytest-*. Pi DB contains
       the spoofed values during the window; ground truth unchanged vs control.
ATK-9  Measure |reported − true|: mean/max inside window, ≈0 outside window.
ATK-10 Repeat one config → identical results (hash compare).

C. Attack 2 — Replay
ATK-11 Capture file exists with original payloads + times.
ATK-12 Run replay-verbatim and replay-retimed as agytest-*: Pi DB shows old
       timestamps / repeated sequences (show 3 example rows); values differ
       from current ground truth.
ATK-13 Reproducible (repeat once, compare).

D. Attack 3 — Controller manipulation
ATK-14 Run the controller-manipulation config as agytest-ctrl: ground truth
       shows actual defrost=1/compressor=0 while reported = 0/1 in window;
       metadata has "ground_truth_modified": true.
ATK-15 True temperature rises during the window; energy follows ACTUAL state
       in the honest-energy variant; falsified in the other variant.

E. Dataset & docs (Gate G2)
ATK-16 Run the project's verify_attacks script on all experiments → report pass/fail per experiment.
ATK-17 datasets/attacks/index.csv separates dev vs eval experiments; eval
       experiments use different seeds/params than dev.
ATK-18 Plots per attack exist in experiments/results/attacks/; open one per
       attack and describe if the attack window and effect are clearly visible.
ATK-19 docs/attacks.md + docs/threat_model.md cover scenario, params, expected
       vs observed, limitations.
ATK-20 README "Reproduce attacks" commands work as written (you already ran them — confirm).
ATK-21 Broker still secure after experiments: repeat BRK-2, BRK-4 from Part 0;
       docs/weakened_settings.md lists any weakened setting and it was restored.

Verdict rule: G2 READY only if no FAIL.
Write test_reports/part2_<date>.md and print the summary.
```

---

## Prompt T-3 — Test Part 3 (Pi defense + ESP32) → Gate G3

```text
TEST PART 3 (Tasks 3.1–3.8). Read-only rules from T-00 apply.
Use IDs starting with "agytest-". Do NOT change detection.yaml or any threshold.

A. Services & architecture (Pi)
DEF-1  ssh coldpi: systemctl status of mosquitto, ingestion, detection,
       dashboard services → active + enabled. List exact unit names.
DEF-2  pytest for raspberry_pi/ passes (in the Pi venv).
DEF-3  Code structure: ingestion / detection / alerts / logging are separate
       modules; detection runs only on the Pi (grep that pc/ has no detector logic).
DEF-4  Alert schema: subscribe as admin to lab/fridge01/security/alerts during
       a run; validate 3 alerts have type, severity, timestamp, experiment_id,
       detector, evidence, reason.
DEF-5  Fault isolation: use the project's documented test flag/method to crash
       one detector (do NOT edit code; if no method exists → WARN). Others keep
       alerting, ingestion continues, detector_health alert emitted.
DEF-6  Broker independence: `systemctl restart <detection service>` → mosquitto
       uptime unchanged (show ActiveEnterTimestamp before/after).

B. ESP32 & lab Wi-Fi
DEF-7  Hotspot: nmcli shows wlan0 hotspot 192.168.60.1/24; mosquitto listener
       on 192.168.60.1; ufw allows 1883 from 192.168.60.0/24 only; no internet
       forwarding (sysctl net.ipv4.ip_forward and nft/iptables NAT rules).
DEF-8  Reference messages arrive: sub 60 s to lab/fridge01/sensors/reference,
       report rate, sequence/boot_id, timestamp synced, sensor_status.
DEF-9  esp32 user cannot publish to primary (ACL) — repeat BRK-7 for esp32.
DEF-10 Physical: ask me to UNPLUG THE PROBE → status becomes invalid/disconnected
       → only availability alert, NO spoofing alert. Ask me to plug back → status ok.
DEF-11 Physical: ask me to POWER OFF the ESP32 → reference_unavailable alert after
       the configured timeout; NO spoofing alert. Power on → auto-reconnect, alert clears.

C. Detection on the dataset (offline replay tool, eval split)
DEF-12 Defense 1: run spoofing + replay eval experiments through the project's
       offline replay tool → correct alert types fire inside the attack window.
DEF-13 Defense 2: controller-manipulation + abnormal-cycle eval experiments →
       state_consistency / cycle_anomaly alerts with evidence.
DEF-14 Defense 3: abnormal-energy eval experiment → energy alerts; energy
       calculation tests pass.
DEF-15 Normal/control eval runs → count false positives per detector.
DEF-16 Offline vs live equivalence: if a live run of the same config exists,
       compare alert sets (WARN if different).

D. Live end-to-end + Edge cost
DEF-17 Live run: start simulator + one attack of each type (README commands,
       agytest-live-*), confirm alerts on the topic and in the alerts table.
DEF-18 Resource measurement: run the project's measure_resources tool during
       DEF-17 → report CPU % (mean/max), RAM MB per service, Pi temp, throttling.
DEF-19 Latency: detection latency median/p95 per attack type; transport latency.

E. Evaluation (Gate G3)
DEF-20 detection.yaml is committed and unchanged since before evaluation
       (git log -- raspberry_pi/config/detection.yaml vs eval result dates).
DEF-21 Run the documented evaluate command (e.g. python -m pc.analysis.evaluate
       --split eval) into test_reports/tmp if it supports an output dir; otherwise
       just run it and compare with existing metrics.csv (report differences,
       don't overwrite if it would — ask me).
DEF-22 Metrics are reported PER ATTACK TYPE: recall, precision, F1, FPR,
       latency, CPU/RAM; unit of evaluation (event vs window) defined in
       docs/evaluation.md. Copy the main table into your report.
DEF-23 Comparison table exists: no-defense vs each defense vs combined
       (vs LSTM-AE if done; if done, check it was trained only on dev normal data).
DEF-24 Dev/eval separation: no eval experiment ID appears in tuning scripts/notebooks.

F. Dashboard & docs
DEF-25 Dashboard reachable from the PC: curl -s -o /dev/null -w "%{http_code}"
       http://192.168.50.10:<port>/ → 200 (or login page). Not reachable from
       other interfaces (ss -tlnp shows bind address).
DEF-26 Open it in the browser: primary (simulated) and ESP32 (physical) shown
       as SEPARATE labeled series; controller states; power/energy; live alerts;
       alert history with experiment IDs. Screenshot into test_reports/tmp/.
DEF-27 Docs present: architecture diagram, MQTT schema, attack procedures,
       defense logic with thresholds, evaluation, Pi resources, limitations.

Verdict rule: G3 READY only if no FAIL. Physical checks may be BLOCKED only if I
said the hardware isn't available.
Write test_reports/part3_<date>.md and print the summary.
```

---

## Prompt T-FINAL — Full reproduction test (fresh clone)

```text
FINAL TEST: reproduce the whole project from a fresh clone. Read-only rules
apply; the clone goes in test_reports/tmp/fresh_clone/ (this is the only place you
may create a venv). Do NOT touch the Pi's live config — use the running broker
and services.

1. git clone the repo into test_reports/tmp/fresh_clone, create its venv,
   install requirements.txt.
2. Follow the README top to bottom for: normal run → one attack of each type →
   offline detection → evaluation → open dashboard. Use agytest-final-* IDs.
3. For every README step record: command, worked yes/no, time taken, output summary.
4. List every README instruction that is missing, wrong, or needed a guess.
5. Final table: each deliverable from PROJECT_PLAN.md Parts 1–3 →
   PRESENT / MISSING / PARTIAL with file path.

Write test_reports/final_<date>.md with the standard report format, plus a
"README fidelity" section. Print the summary.
```

---

## Command Cheat Sheet (expected — confirm against each test report)

> These are the names the build prompts asked for. The agent may have named things slightly differently; the "How to run this part (verified commands)" section of each Antigravity report gives the real ones.

### Connect
```bash
ssh coldpi                                   # = ssh pi@192.168.50.10
ping 192.168.50.10
```

### Broker (on the Pi)
```bash
sudo systemctl status mosquitto
sudo systemctl restart mosquitto
sudo journalctl -u mosquitto -f              # live broker log
sudo ss -tlnp | grep 1883                    # check listeners
```

### Watch MQTT traffic (from PC or Pi)
```bash
source shared/config/secrets.env
mosquitto_sub -h 192.168.50.10 -u admin -P "$ADMIN_PASSWORD" -t 'lab/fridge01/#' -v
mosquitto_sub -h 192.168.50.10 -u admin -P "$ADMIN_PASSWORD" -t 'lab/fridge01/security/alerts' -v
```

### PC — environment & tests
```bash
cd iot-cold-chain-security
source .venv/bin/activate                    # Windows: .venv\Scripts\activate
pytest pc/ -q
./scripts/deploy_pi.sh                       # push Pi code
```

### Part 0 — test publisher
```bash
python pc/tools/test_publisher.py
```

### Part 1 — simulation
```bash
python pc/tools/plot_offline_run.py                                   # offline 24 h plot
python pc/simulation/run_simulator.py --run-id baseline-001 --duration 24h --speedup 60 --seed 42
python pc/tools/export_from_pi.py --run-id baseline-001
python pc/analysis/quality_check.py --run-id baseline-001
python pc/analysis/plot_run.py --run-id baseline-001
```

### Part 2 — attacks
```bash
python pc/attacks/attack_runner.py --config experiments/configurations/control-001.yaml
python pc/attacks/attack_runner.py --config experiments/configurations/spoof-offset.yaml
python pc/attacks/attack_runner.py --config experiments/configurations/replay-verbatim.yaml
python pc/attacks/attack_runner.py --config experiments/configurations/ctrl-forced-defrost.yaml
python pc/analysis/verify_attacks.py --all
python pc/analysis/plot_experiment.py --experiment-id spoof-offset
```

### Part 3 — Pi services
```bash
ssh coldpi
sudo systemctl status coldchain-ingest coldchain-detect coldchain-dashboard
sudo journalctl -u coldchain-detect -f       # live detector log
sqlite3 -readonly ~/coldchain/data/coldchain.db "SELECT type,severity,timestamp FROM alerts ORDER BY timestamp DESC LIMIT 20;"
python raspberry_pi/tools/measure_resources.py --out experiments/results/edge/resources.csv
```

### Part 3 — ESP32 (PlatformIO, from the PC)
```bash
cd esp32/reference_temperature_sensor
pio run -t upload                            # flash
pio device monitor -b 115200                 # serial log
```

### Part 3 — evaluation
```bash
python -m pc.analysis.evaluate --split eval
```

### Dashboard
```bash
# as a service (recommended)
ssh coldpi "sudo systemctl start coldchain-dashboard"
# or manually on the Pi, if Streamlit was chosen:
ssh coldpi "cd ~/coldchain && source .venv/bin/activate && streamlit run dashboard/app.py --server.address 192.168.50.10 --server.port 8501"
# then open in the PC browser:
#   http://192.168.50.10:8501
```

### Full demo order (one terminal each)
```text
T1 (Pi)  : sudo journalctl -u coldchain-detect -f
T2 (PC)  : mosquitto_sub ... -t 'lab/fridge01/security/alerts' -v
T3 (PC)  : python pc/attacks/attack_runner.py --config experiments/configurations/<attack>.yaml
Browser  : http://192.168.50.10:8501
ESP32    : powered, probe in the test environment
```
