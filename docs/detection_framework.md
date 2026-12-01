# Pi detection framework (Task 3.1)

PROJECT_PLAN 3.1. Everything on this page runs **on the Raspberry Pi**. The PC only publishes. The only
detector so far is a trivial `heartbeat`; real detection rules start in Task 3.2.

## Architecture

```
            Mosquitto (127.0.0.1:1883 + 192.168.50.10:1883, auth + ACL)
               │ lab/fridge01/#                       ▲ lab/fridge01/security/alerts
   ┌───────────┴───────────────┐        ┌──────────────┴──────────────────────────────────────┐
   │ coldchain-ingest          │        │ coldchain-detect                                     │
   │ client coldchain-pi-      │        │ client coldchain-pi-detection                        │
   │   ingestion               │        │                                                      │
   │ Ingestion: raw JSONL →    │        │ Ingestion: validate → internal queue → worker:       │
   │  validate → internal      │        │   detect_input_YYYYMMDD.jsonl (exact input)          │
   │  queue → worker:          │        │   DetectionEngine → detectors (isolated)             │
   │  SQLite tables / invalid  │        │   → alerts: JSONL + SQLite `alerts` + MQTT publish   │
   └───────────────────────────┘        └──────────────────────────────────────────────────────┘
```

The two services are **separate processes with separate MQTT sessions**, and they share
`raspberry_pi/mqtt/ingestion.py`:
* the network thread validates each message and puts an `IngestedMessage` on a bounded internal queue;
* if the queue is full, the message is dropped and counted rather than blocking MQTT;
* a worker thread hands each message to the service's sink: storage for ingest, the detection engine for detect.

Because detection is a different process from ingestion, a crash, kill, hang or bug in detection cannot stop
ingestion or the broker.

Both sessions are persistent (`clean_session=False`, QoS 1), so the broker queues messages for a service that
is restarting.

| module | role |
|---|---|
| `raspberry_pi/mqtt/ingestion.py` | `IngestedMessage`, `Ingestion` (raw log, validation, queue), `QueueWorker`, `make_client` |
| `raspberry_pi/mqtt/subscriber.py` | ingest service (`python -m raspberry_pi.mqtt.subscriber`) |
| `raspberry_pi/mqtt/storage.py` | SQLite store; schema v3 (unique `alert_id`, `ingest_seq` arrival order) |
| `raspberry_pi/detection/base.py` | `Detector` interface |
| `raspberry_pi/detection/engine.py` | `DetectionEngine`: runs detectors, isolation, error counters, `detector_health` |
| `raspberry_pi/detection/heartbeat.py` | the heartbeat detector |
| `raspberry_pi/detection/crash_test.py` | deliberately failing detector, only for the isolation demo (disabled) |
| `raspberry_pi/detection/registry.py` + `raspberry_pi/config/detection.yaml` | which detectors run, with which parameters |
| `raspberry_pi/detection/service.py` | detect service (`python -m raspberry_pi.detection.service`) |
| `raspberry_pi/alerts/schema.py`, `sink.py` | `Alert` / `AlertDraft`, schema check, outputs |
| `raspberry_pi/jsonlog.py` | structured JSON logs |
| `raspberry_pi/services/*.service`, `install_services.sh` | systemd units and installer |
| `raspberry_pi/tools/replay_detect.py` | offline replay through the detectors |

## Detector interface

```python
class Detector(ABC):
    name: ClassVar[str]                                   # unique; the `detector` field of its alerts
    message_types: ClassVar[tuple[str, ...] | None]       # e.g. ("primary",); None = all, incl. invalid messages
    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]: ...
```

`IngestedMessage` carries:
* `topic`, `receive_time` (Pi clock, UTC Z), `valid`, `message_type`;
* the parsed `payload`, plus `run_id`, `sequence` and `sim_time_s`;
* the validation `reason` for invalid messages.

A detector keeps its own (bounded) state and returns `AlertDraft(type, severity, reason, run_id, timestamp,
evidence, triggering_messages, sim_time_s)`. The engine adds the alert id, the per-run sequence, the detector
name and the emitted time.

**Rules for every detector, so that replay equals live:**
* deterministic: the output depends only on the messages seen so far, never on the wall clock, randomness or I/O;
* an alert's `timestamp` is the `receive_time` of the message that triggered it;
* no blocking calls.

**Isolation in `DetectionEngine`:**
* every `process()` call is wrapped in try/except;
* an exception, or a return value that is not a list of `AlertDraft`, increments that detector's error counter
  and raises a `detector_health` alert:
  * `detector` is `engine`;
  * severity is `high`;
  * the evidence holds the detector name, error type and message, the code location and the error count;
* after `max_errors_per_detector` errors (default 5) the detector is **disabled**, with one more alert of
  severity `critical`;
* the other detectors keep running.

**Unclean exits of the whole service.** If the detect service crashes, is killed or loses power, the next start
emits a `detector_health` alert ("restarted after an unclean exit", severity `medium`). A marker file
(`data/detect/running.json`) is present while the service runs and removed on a clean stop.

## Heartbeat detector

For every run_id:
* one `heartbeat` alert (severity `info`) at the first valid primary message;
* then one alert every `interval_sim_s` (default 3600) of **simulated** time.

The evidence counts the messages per type, and the invalid messages, since the previous heartbeat. A 3 sim-h
run gives 3 heartbeats: at 10 s, 1 h and 2 h. Using simulated time keeps the detector deterministic.

## Alerts

* **Format:** [`shared/schemas/alert.schema.json`](../shared/schemas/alert.schema.json), finalised in this task.
* **Fields:**
  * `alert_id`, `type`, `severity` (info/low/medium/high/critical), `detector`;
  * `timestamp`: the event time, i.e. the Pi receive time of the triggering message;
  * `emitted_time`;
  * `run_id`, and `experiment_id` (the run_id without a `.rN` repeat suffix);
  * `sequence`: counts per run_id;
  * `sim_time_s`, `mode` (live/replay), `triggering_messages` (topic, sequence, receive_time, run_id), `evidence`,
    `reason`;
  * `device_id` is `fridge01-pi-detector`.

**Outputs of each live alert.** Each one is independent, so one failing doesn't lose the others:
1. `~/coldchain/data/detect/alerts/alerts_YYYYMMDD.jsonl`
2. the SQLite `alerts` table, with the full alert in `payload_json`
3. MQTT `lab/fridge01/security/alerts`, QoS 1. The ACL allows only the `detector` account to publish there.

The ingest service receives the published alert too and stores it with `INSERT OR IGNORE`. Thanks to the unique
`alert_id`, each alert appears once in the table. The detect service does not feed its own alerts to the detectors.

## Logs

Both services write one JSON object per line to stderr (journald) **and** to
`~/coldchain/data/logs/<service>.jsonl`, rotated at 20 MB × 5. The Pi journal is volatile, so these files are what
survives a reboot.

Fields: `ts` (UTC Z), `level`, `service`, `logger`, `msg`, plus `run_id`, `alert_id` and similar where they apply.
The detect service also logs a `detection stats` line every 60 s: messages, alerts, errors and time per detector,
queue length and dropped messages.

## systemd services

`raspberry_pi/services/coldchain-ingest.service` and `coldchain-detect.service`. `install_services.sh` fills in
the user and home directory and installs both units.

| setting | why |
|---|---|
| `After=network-online.target mosquitto.service` | start once the broker is up |
| **no** `Requires=`/`BindsTo=`/`PartOf=` on mosquitto (checked by a unit test) | the services never stop, restart or block mosquitto, and a mosquitto restart only makes them reconnect |
| `Restart=on-failure`, `RestartSec=5`, `StartLimitIntervalSec=0` | restart after a crash or SIGKILL, forever. `systemctl stop` / SIGTERM is a clean stop and does not restart |
| `WantedBy=multi-user.target` (enabled) | start at boot |
| `Nice=5/10`, `CPUQuota=100%` (detect), `MemoryMax=512M`, `OOMScoreAdjust=300/500` | the broker keeps priority; the OOM killer picks detection first |
| `ProtectSystem=strict`, `ProtectHome=read-only`, `ReadWritePaths=~/coldchain/data`, `NoNewPrivileges` and others | the services can write only their data directory |

Install or update, on the Pi:

```bash
cd ~/coldchain/app && sudo bash raspberry_pi/services/install_services.sh
```

The installer also stops a manually started Task 1.2 subscriber, which used the same MQTT client id.

## Offline replay (`raspberry_pi/tools/replay_detect.py`)

Feeds recorded messages through the **same** `DetectionEngine` and detector config, in `replay` mode and without
waiting: about 70,000–95,000 messages/s on the Pi. It does not touch the broker or the live DB.

| source | order / receive time | equal to live? |
|---|---|---|
| `--input data/detect/detect_input_*.jsonl` | exactly what the live engine processed, in its order | **identical** by construction |
| `--db data/coldchain.db` | ingest receive_time, then `ingest_seq` (ingest arrival order) | identical for detectors that do not use the receive time down to the ms (the two services stamp receive times independently) |
| `--raw data/raw/mqtt_raw_*.jsonl` | ingest arrival order | same as `--db` |

Options:
* `--run-id` (repeatable), `--since` / `--until`;
* `--out alerts.jsonl`;
* `--compare-db DB`: compares every replayed alert of the selected runs with the live alerts in the DB, field by
  field except `alert_id`, `emitted_time` and `mode`. It exits 1 on any difference.
* `--with-crash-test`: adds the failing detector to show isolation.

## Verification (2026-11-30, on the Pi)

* **Pi tests:** 61 unit tests on the Pi (Python 3.13). On the PC, `raspberry_pi/tests` and `pc/tests` together:
  253 tests.
* **Services:** both installed, `active`, `enabled`. mosquitto stayed `active (running)` throughout, same PID.
* **Live run `t31-live-001`** (3 sim-h, speedup 1000):
  * the ingest DB stored 1080 messages on each topic;
  * `mosquitto_sub -t lab/fridge01/security/alerts` showed the 3 heartbeat alerts;
  * the `alerts` table holds 3 rows, not 6: each alert is stored once although both services saw it.
* **Replay:**
  * from the detect input log and from the raw JSONL: **IDENTICAL** to live (3 alerts each);
  * from the DB: identical after `ingest_seq` was added (run `t31-live-002`). Before that, messages in the same
    millisecond were re-ordered by table and the heartbeat counts differed;
  * a full Part 2 run (`spoof-offset-sub`, 19,440 messages) replays from the DB in 0.26 s.
* **Isolation:**
  * `--with-crash-test` produced 4 `detector_health` alerts of severity high, then a critical one when the
    detector was disabled; the heartbeat alerts were unchanged;
  * during the live 24 sim-h run `t31-kill-001`, `kill -9` of the detect process gave:
    * ingest stored all 25,920 messages, same PID, 0 restarts;
    * detect was restarted by systemd after about 5 s (`NRestarts=1`) and emitted the "unclean exit" alert;
    * thanks to the persistent session it still processed all 25,920 messages, with no gap in the sequence numbers.
* **Reboot.** The Pi was power-cycled: power pulled, no clean shutdown.
  * mosquitto, `coldchain-ingest` and `coldchain-detect` all came up `active`, `enabled`, with 0 restarts.
  * The detect service raised the "unclean exit" `detector_health` alert at boot.
  * The SQLite `integrity_check` returned `ok`.
* **Live run after the reboot (`t31-reboot-001`, 24 sim-h):**
  * `mosquitto_sub -t lab/fridge01/security/alerts` received 25 heartbeats and 1 `detector_health` alert;
  * a `kill -9` of the detect process 30 s into the run left ingestion running: 25,920 of 25,920 messages, same PID;
  * the detector was restarted (`NRestarts=1`) and processed all 25,920 messages, with no sequence gaps.

## Limitations

* **Detector state is in memory.**
  * After a restart, detectors start from scratch. The heartbeat, for example, reports "first seen" again: 25
    instead of 24 heartbeats in `t31-kill-001`.
  * Live alerts of a run that spans a restart therefore differ from a single offline replay of that run. The
    "unclean exit" alert marks such runs.
* **Messages in flight at a hard kill.** paho acknowledges a QoS 1 message to the broker when it is received.
  Messages already in the detect service's internal queue at a SIGKILL are lost for detection, though not for
  ingestion. None were lost in the test, and `detect_input_*.jsonl` shows exactly what was processed.
* **One detection thread.** A detector that hangs (rather than raises) blocks the other detectors, but not
  ingestion or the broker. There is no per-call timeout yet; `max_call_ms` in the stats line shows slow detectors.
* **Shared account.** Both services use the MQTT account `detector`, which may read everything and publish alerts.
* **DB replay vs receive time.** It is exact only for detectors that don't depend on the millisecond receive time
  of the detect service. Use the detect input log when exact equality matters (Task 3.7).
* **Power loss can damage the last log line.** A power cut can leave NUL bytes in the line being written to
  a log file: 60 bytes in `coldchain-detect.jsonl` after the power-cycle test. Readers of the JSON logs must
  skip lines that don't parse. The SQLite DB (WAL) passed its integrity check.
* **Raw JSONL replay is slow.** It parses the whole day file, about 375 msg/s with a day of Part 2 data.
