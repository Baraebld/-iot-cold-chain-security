# Edge defense in operation (Task 3.6)

This page covers the integrated Pi-side defense: all detectors running live in one systemd service, how to measure it,
and how its fault isolation was demonstrated. The results are in
[`experiments/results/edge/summary.md`](../experiments/results/edge/summary.md).

## Pipeline

```
PC simulator / attack runner --MQTT QoS1--> mosquitto (Pi, 192.168.50.10:1883, auth + ACL)
ESP8266 + DHT11 ------------MQTT QoS0--/        |
                                                +--> coldchain-ingest : validate -> SQLite (all messages)
                                                +--> coldchain-detect : validate -> detect input log -> DetectionEngine
                                                       heartbeat | Defense 1: reference_check, timestamp_check,
                                                       sequence_check, duplicate_check | Defense 2: cycle_monitor,
                                                       state_consistency | Defense 3: energy_monitor
                                                       -> alerts: lab/fridge01/security/alerts (MQTT) + SQLite
                                                          `alerts` table + alerts_YYYYMMDD.jsonl
```

### Common alert format

Alerts follow [`shared/schemas/alert.schema.json`](../shared/schemas/alert.schema.json) on the common topic
`lab/fridge01/security/alerts`. Each alert has these fields:

- `type`
- `severity`
- `timestamp` (event time = the Pi receive time of the triggering message)
- `emitted_time`
- `experiment_id`
- `run_id`
- `detector`
- `reason`
- `evidence`
- `triggering_messages`

Since schema version 5 (Task 3.6), the SQLite `alerts` table also has `experiment_id`, `emitted_time` and `evidence`
as their own columns, next to `type`, `severity`, `timestamp` and `detector`. The full payload is in `payload_json`.

### Correlation (optional layer)

[`raspberry_pi/alerts/correlate.py`](../raspberry_pi/alerts/correlate.py) groups raw alerts into incidents:

- same `experiment_id`;
- consecutive alerts at most 120 s apart;
- heartbeat and `detector_health` are left out.

The raw alerts are never changed or dropped. The correlation runs offline:

```
python -m raspberry_pi.alerts.correlate alerts.jsonl
```

A live correlation service was not added.

## Lab setting: which runs Defense 1 compares with the DHT11

In the lab the DHT11 measures **room air**, not the inside of the simulated refrigerator. Comparing a standalone
simulated fridge at 4 °C with a 25–31 °C room produced `reference_disagreement` in every standalone run while the
ESP8266 was online (seen in Tasks 3.3–3.5).

To prevent this, `reference_check` now takes the parameter `paired_run_id_pattern`. In the lab it is set to
`(coupled|live-ref)-.*`, so only reference-coupled runs, whose true temperature follows the DHT11, are compared.
Unpaired primary messages are counted (`skipped_unpaired`) and still checked by timestamp_check, sequence_check and
duplicate_check. A real installation, with the reference inside the fridge, uses `.*`. This is recorded in
[`weakened_settings.md`](weakened_settings.md).

## Reference-coupled attack experiments

`pc.attacks.attack_runner` now accepts `simulation.mode: reference-coupled`, which requires `speedup: 1` and an
optional `coupling: {window_s, max_age_s, physical_setup}`. The true temperature then follows the smoothed physical
DHT11, exactly as in `run_simulator --mode reference-coupled` (shared code:
[`pc/simulation/coupled_setup.py`](../pc/simulation/coupled_setup.py)). The physical values go to
`reference_coupling.csv`, never into `ground_truth.csv`.

The Task 3.6 integration configs are in `experiments/configurations/edge/`. They are not part of the attack dataset
(no development/evaluation split) and each has its own seed (3601–3605), so the duplicate/replay detector never sees
one run's values again in another run.

## Fault isolation test flag

```
COLDCHAIN_FAULT_INJECT=DETECTOR[:AFTER_N]      (or --fault-inject; raspberry_pi/detection/fault_inject.py)
```

After AFTER_N messages (default 100), the named detector raises `InjectedFault` on every call. The engine then:

1. reports each error as a `detector_health` alert (high);
2. disables the detector after `max_errors_per_detector` (5) with a critical alert.

At start-up an active flag is announced with its own `detector_health` alert, so it can't be left on unnoticed.
`scripts/edge_session.sh fault` does the following:

1. sets the flag with `systemctl set-environment`;
2. restarts `coldchain-detect`;
3. runs `edge-fi-001`;
4. unsets the flag and restarts again;
5. checks that the new process's environment no longer contains it.

## Measurement tools

| Tool | Where | What |
|---|---|---|
| `raspberry_pi/tools/measure_resources.py` | Pi | 1 s samples to CSV: CPU % (of one core) and RSS per unit (mosquitto, coldchain-ingest, coldchain-detect; MainPID from systemctl, /proc), system CPU/memory/load, SoC temperature and `get_throttled` (vcgencmd). Read-only, no root |
| `raspberry_pi/tools/edge_query.py` | Pi | read-only JSON for a wall-clock window: alerts, message receive times, ESP8266 rows, invalid counts, detect input counts, detect stats log lines, mosquitto journal lines about the ESP8266 client |
| `pc/tools/load_test.py` | PC | valid primary messages at 1/10/50/100/300/1000 msg/s with QoS 1 under the simulator account, plus a fresh-run_id probe every 5 s (each one triggers a heartbeat alert, which measures alert latency under load) |
| `pc/tools/clock_offset.py` | PC | Pi − PC offset (min-RTT echo over ssh, ±5 ms) |
| `pc/analysis/edge_report.py` | PC | detection latency, transport latency (drift-corrected), drops, ESP8266, load test, isolation, resources, incidents -> `experiments/results/edge/` |
| `scripts/edge_session.sh` | PC | session phases `live`, `fault`, `load` |

### Latency definitions

- **Detection latency** = `emitted_time` of the first alert after the event − Pi receive time of the first
  attack/fault message. Both are on the Pi clock, so no clock correction is needed. At speedup 1000, the sim-time
  latency (alert `sim_time_s` − event start) is the physically meaningful one.
- **Transport latency** = Pi receive time − payload `timestamp` (PC publish time). It is corrected with the Pi − PC
  offset interpolated between the two measurements.

## Reproduce

```
# Pi: start the sampler for the session
ssh coldpi 'cd ~/coldchain/app && nohup ~/coldchain/venv/bin/python -m raspberry_pi.tools.measure_resources --out ~/coldchain/data/edge/resources_session.csv > /dev/null 2>&1 & echo $! > ~/coldchain/data/edge/sampler.pid'
.\.venv\Scripts\python.exe -c "import json; from pc.tools.clock_offset import measure; print(json.dumps(measure()))" > experiments/results/edge/clock_before.json
.\.venv\Scripts\python.exe -m pc.attacks.attack_runner experiments/configurations/edge/live-ref-edge-spoof-001.yaml --out-root datasets/edge
bash scripts/edge_session.sh live
PI_SUDO_PASS=... bash scripts/edge_session.sh fault        # or let it prompt for the sudo password
bash scripts/edge_session.sh load
.\.venv\Scripts\python.exe -c "..." > experiments/results/edge/clock_after.json
ssh coldpi 'kill $(cat ~/coldchain/data/edge/sampler.pid)'; scp coldpi:coldchain/data/edge/resources_session.csv experiments/results/edge/resources.csv
.\.venv\Scripts\python.exe -m pc.analysis.edge_report      # reads experiments/results/edge/session.json
```
