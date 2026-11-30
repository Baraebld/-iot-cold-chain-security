# MQTT topics and message schemas (Task 1.2)

Broker: Mosquitto on the Pi, `192.168.50.10:1883` (lab link) / `127.0.0.1:1883` (Pi-local).
Authentication and ACLs are in `docs/broker_setup.md`. Schemas: `shared/schemas/*.schema.json`
(JSON Schema draft 2020-12). Validator: `shared/message_schemas.py`.

## Topics

| Topic | Publisher (MQTT user) | Purpose | Schema |
|---|---|---|---|
| `lab/fridge01/sensors/primary` | PC simulator (`simulator`) | Primary **simulated** temperature (reported) | `primary_temperature.schema.json` |
| `lab/fridge01/ctrl/telemetry` | PC simulator (`simulator`) | Reported compressor and defrost state | `controller_telemetry.schema.json` |
| `lab/fridge01/energy` | PC simulator (`simulator`) | Power and cumulative energy | `energy.schema.json` |
| `lab/fridge01/security/alerts` | Pi detection service (`detector`) | Detection alerts (**draft**, finalised in Task 3.1) | `alert.schema.json` |
| `lab/fridge01/sensors/reference` | ESP32, Part 3 (`esp32`) | Independent **physical** temperature | `reference_temperature.schema.json` |

All messages are JSON objects, UTF-8, QoS 1, not retained. Unknown fields are **rejected**
(`additionalProperties: false`).

## Common envelope (simulator topics)

| Field | Type | Meaning |
|---|---|---|
| `device_id` | string | publisher identity, `fridge01-simulator` for the simulator |
| `run_id` | string | simulation run / experiment id (`[A-Za-z0-9][A-Za-z0-9_.-]{0,63}`) |
| `sequence` | integer ≥ 1 | **per publisher, per topic**, starts at 1, +1 per message |
| `timestamp` | string | **UTC wall-clock publish time**, ISO-8601 with `Z`, e.g. `2026-11-30T10:00:00.123Z` |
| `sim_time_s` | number ≥ 0 | **simulated** time since run start [s] (end of the simulation step) |

### Decision: `timestamp` vs `sim_time_s`

`timestamp` is **always the wall-clock time at publish**, also when the simulator runs
faster than real time (`--speedup > 1`). Simulated time is carried only in `sim_time_s`.
Reasons:
* Freshness, replay and latency checks (Part 3) compare `timestamp` with the Pi's
  receive time. That only works if both are real clocks.
* With speedup S, consecutive messages are `dt_s` apart in `sim_time_s` but `dt_s / S`
  apart in `timestamp`. Analyses of the refrigerator's behaviour use `sim_time_s`;
  analyses of the network or transport use `timestamp`.

## Message types

### Primary temperature: `lab/fridge01/sensors/primary`

```json
{"device_id":"fridge01-simulator","run_id":"baseline-001","sequence":120,
 "timestamp":"2026-11-30T10:00:00.123Z","sim_time_s":1200.0,"temperature_c":4.213}
```
`temperature_c`: reported compartment temperature [°C], range −50…80 (plausible sensor range).
In Part 1 this is the simulated **sensor reading** (true temperature + noise), rounded to 0.001 °C.

### Controller telemetry: `lab/fridge01/ctrl/telemetry`

```json
{"device_id":"fridge01-simulator","run_id":"baseline-001","sequence":120,
 "timestamp":"2026-11-30T10:00:00.124Z","sim_time_s":1200.0,"compressor_reported":1,"defrost_reported":0}
```
`compressor_reported`, `defrost_reported`: integer 0/1 (JSON booleans are rejected). They describe the
state during the step that ended at `sim_time_s`.

### Energy: `lab/fridge01/energy`

```json
{"device_id":"fridge01-simulator","run_id":"baseline-001","sequence":120,
 "timestamp":"2026-11-30T10:00:00.124Z","sim_time_s":1200.0,"power_w":105.0,"energy_wh_cumulative":15.4583}
```
`power_w`: electrical power during the step [W], 0…5000. `energy_wh_cumulative`: energy since run
start [Wh], ≥ 0.

### Reference temperature: `lab/fridge01/sensors/reference` (Part 3, PHYSICAL)

```json
{"device_id":"fridge01-esp32-ref","boot_id":"7f3a","sequence":42,"timestamp":"2026-11-30T10:00:01.000Z",
 "time_synced":true,"temperature_c":4.44,"sensor_status":"ok"}
```
This is a physical measurement, so it differs from the simulator envelope. There's no `sim_time_s`, and
`run_id` is optional/nullable. `boot_id` distinguishes ESP32 reboots (the sequence restarts at 1).
`timestamp` is `null` when the ESP32 has no NTP time (`time_synced: false`). `temperature_c` is
`null` unless `sensor_status` is `ok` (`disconnected` / `invalid` otherwise).

### Alert: `lab/fridge01/security/alerts` (DRAFT)

Required: `device_id`, `run_id` (nullable), `sequence`, `timestamp`, `alert_id`, `type`,
`severity` (`info|low|medium|high|critical`), `detector`, `reason`, `evidence` (object). Optional:
`sim_time_s`, `triggering_messages` (`[{topic, sequence, receive_time}]`). Task 3.1 finalises it.

## Validation on the Pi (ingestion)

`raspberry_pi/mqtt/subscriber.py` checks every message, in order, and stores the **first**
reason it fails:

1. topic is one of the five above, otherwise `unknown topic`
2. payload is UTF-8
3. payload is strict JSON (NaN / Infinity rejected)
4. JSON value is an object
5. JSON Schema: required fields, types, ranges, enums, no unknown fields
6. `timestamp` is a real date/time (e.g. month 13 rejected)
7. `device_id` is listed for that topic in `default.yaml → known_devices`, otherwise `unknown device_id`

The device check catches misconfiguration, **not** attacks: an attacker with a leaked
credential can copy `fridge01-simulator` (see `docs/threat_model.md`).

## Storage on the Pi

* **Raw log (everything, before validation):** `~/coldchain/data/raw/mqtt_raw_YYYYMMDD.jsonl`,
  one line per message with `receive_time`, topic, payload (or raw text / base64), `valid`, `invalid_reason`.
* **SQLite `~/coldchain/data/coldchain.db`:**

| Table | Extra columns |
|---|---|
| `primary_temperature` | `temperature_c` |
| `controller_telemetry` | `compressor_reported`, `defrost_reported` |
| `energy` | `power_w`, `energy_wh_cumulative` |
| `reference_temperature` | `boot_id`, `time_synced`, `temperature_c`, `sensor_status` |
| `alerts` | `alert_id`, `type`, `severity`, `detector`, `reason` |
| `invalid_messages` | `topic`, `message_type`, `reason`, `device_id`, `sequence`, `payload_bytes`, `payload_text` / `payload_base64` |

Every data table also has `id`, `receive_time` (Pi clock, UTC `Z`), `topic`, `device_id`, `run_id`,
`sequence`, `timestamp`, `sim_time_s` and `payload_json` (the full original payload). Index:
`(run_id, sequence)`.

## Ground truth vs reported (PC side)

The simulator run folder (`datasets/baseline/<run_id>/`) holds:
* `ground_truth.csv`: the simulator's **actual** state per step (`TrueState` + `wall_time`), never sent over MQTT
* `published_messages.jsonl`: every **reported** payload as published
* `run_metadata.json`, `config/`: parameters, seed, speedup, git commit

Reported values come from the reporting layer (`pc/simulation/reporting.py`). It's the identity
mapping in Part 1, and it's where Part 2 adds manipulation. The two are never merged.
