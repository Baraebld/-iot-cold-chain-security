# Raspberry Pi 5 resource measurements (consolidated)

Hardware: Raspberry Pi 5, Debian 13, Python 3.13, no heatsink or fan. CPU % is of **one core** (the Pi 5 has 4) unless
it says "system". The tools only read `/proc` and `vcgencmd`, and need no root:

- `raspberry_pi/tools/measure_resources.py` samples every 1 s;
- `/usr/bin/time`-style getrusage is used for offline replays;
- `/proc/<pid>/stat` ticks are used for the dashboard.

## 1. Live services (Task 3.6, 2026-12-01, 36 min session)

Source: [`experiments/results/edge/summary.md`](../experiments/results/edge/summary.md), `resources.csv`, `load_test.csv`.

| Unit | CPU mean | CPU p95 | CPU max | RSS max |
|---|---|---|---|---|
| mosquitto | 0.6 % | 3 % | 9 % | 9.2 MB |
| coldchain-ingest | 3.6 % | 17 % | 57 % | 34.3 MB |
| coldchain-detect | 3.7 % | 18 % | 56 % | 60.3 MB |
| system (all cores) | 2.8 % | – | 37.5 % | 371 MB used |

Load test (60 s per step, QoS 1, valid primary messages):

| Rate [msg/s] | dropped | detect CPU mean / max | ingest CPU | mosquitto CPU | detect RSS max | alert processing max | SoC temp max |
|---|---|---|---|---|---|---|---|
| 1 | 0 | 0.2 / 1 % | 0.1 % | 0.0 % | 33 MB | 9 ms | 64.2 °C |
| 10 | 0 | 0.8 / 2 % | 0.8 % | 0.2 % | 34 MB | 1 ms | 63.7 °C |
| 50 | 0 | 3.0 / 4 % | 3.1 % | 0.6 % | 35 MB | 1 ms | 63.7 °C |
| 100 | 0 | 5.7 / 8 % | 6.1 % | 1.1 % | 38 MB | 1 ms | 64.2 °C |
| 300 | 0 | 16.1 / 19 % | 16.7 % | 3.2 % | 46 MB | 1 ms | 66.4 °C |
| 1000 | 0 | 41.5 / 46 % | 41.3 % | 6.8 % | 60 MB | 2 ms | 73.0 °C |

Normal operation is **0.3 msg/s** (3 topics every 10 s, plus the DHT11 every 10 s); the speedup-1000 experiments run
at about 300 msg/s. At 1000 msg/s the whole machine used 24 %. **Headroom: more than 1000× the real-time load with 0
drops.**

Per-message processing time is ≤ 3 ms in every live run (`emitted_time` − `timestamp` of the triggering message).

## 2. Offline replay of the evaluation (Task 3.7)

Source: [`experiments/results/evaluation/results.md`](../experiments/results/evaluation/results.md) §9.

All 15 held-out experiments (228 615 messages) through all detectors cost **20.9 CPU-s in total**:

- ≈ 11 000 messages per CPU-s;
- ≈ 0.1 CPU-s per simulated hour;
- peak RSS 46–106 MB, growing with the remembered fingerprints of `duplicate_check` (up to 50 000).

## 3. Dashboard (Task 3.8)

Source: [`../dashboard/README.md`](../dashboard/README.md), measured 2026-12-01 with CPU ticks before and after 20
poll rounds from the PC.

| Situation | CPU | RSS |
|---|---|---|
| idle | 0 ticks in 30 s | 50 MB |
| one tab, live 30 min with speedup-1000 data in the window (15 000 rows per stream) | ~0.07 CPU-s per 5 s poll ≈ 1.5 % | 55 MB |
| live 12 h window (200 000 rows per stream) | ~1.9 CPU-s per computation, cached 30 s | 55 MB |

During a 300 msg/s run with the dashboard open, the pipeline itself measured: detect 16.4 %, ingest 16.2 %,
mosquitto 1.9 % (mean, 60 s), system 9.7 %. These match the load test at 300 msg/s.

The service is capped at `CPUQuota=50%` and `MemoryMax=256M` and runs at `Nice=15`.

## 4. Thermal

- **SoC temperature:** mean 61.9 °C, max 73.0 °C (at 1000 msg/s).
- **Throttling:** `vcgencmd get_throttled` showed `0xe0000` (has occurred since boot) and no **active** throttling
  during the measurements.
- A heatsink is recommended for sustained high load.

## 5. Storage

- **SQLite DB:** 0.57 GB after all Part 1–3 experiments, about 600 000 primary rows (2026-12-01).
- **Raw JSONL and detect input logs:** grow alongside the DB.
- **Retention:** none implemented (see [`limitations.md`](limitations.md) §7).
