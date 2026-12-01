# Attack 2: replay of captured telemetry (Task 2.3)

All values are **simulated**: the refrigerator model on the PC, not a real appliance or sensor.
Code: [`pc/attacks/capture.py`](../pc/attacks/capture.py) (capture tool),
[`pc/attacks/replay.py`](../pc/attacks/replay.py) (attack type `replay`),
[`pc/attacks/verify_replay.py`](../pc/attacks/verify_replay.py) (analysis). Framework:
[`attack_framework.md`](attack_framework.md). PROJECT_PLAN 2.3.

## Scenario

The attacker earlier recorded legitimate primary-temperature messages. It republishes them, so old,
normal-looking values appear current, for example while the compartment is actually warming. Only the
primary topic is replayed; controller and energy telemetry stay truthful (one attack per run).

## Capture

```powershell
# from a recorded run (exact payloads + original Pi receive times from its export)
.\.venv\Scripts\python.exe -m pc.attacks.capture from-run datasets/baseline/baseline-001 --from-sim-s 1800 --to-sim-s 14400 --capture-id cap-baseline001-primary-0030-0400
# live, as MQTT user admin (stands in for a passive eavesdropper; the attacker account cannot subscribe)
.\.venv\Scripts\python.exe -m pc.attacks.capture live --capture-id cap-live-001 --seconds 60
```

Output: `datasets/attacks/captures/<capture_id>.jsonl` plus `<capture_id>.meta.json`.

* **One record per message**, in original order. Each record holds:
  * `payload_text`: the exact bytes that were on the wire;
  * `original_sequence`, `original_timestamp` and `original_sim_time_s`;
  * `original_receive_time` with `receive_clock`: `pi` is the receive time from the Pi DB export, `pc` means a live capture.
* **Meta file:** source, segment, count, interval, gaps, and a sha256 of the `.jsonl`. The sha256 is checked
  every time the capture is loaded, so an edited capture is refused.

The experiments use `cap-baseline001-primary-0030-0400`:
* 1260 messages from baseline-001, sim 0:30–4:00, normal thermostat cycling, no gaps.
* Sequences 180–1439, timestamps 2026-11-29T23:51:30.501Z…23:51:43.092Z, Pi receive times included.

The live mode was tested: 2584 messages captured during a short run, with no gaps.

## Variants

| variant | mode | payload | sending pattern |
|---|---|---|---|
| **verbatim** | inject (leaked credential) | captured bytes, unchanged: old `timestamp`, `sequence`, `sim_time_s` and `run_id` | the whole capture in **one burst** at the window start. Transport timing is not refreshed |
| **retimed** | inject | the same unchanged bytes, so the measurement timestamps stay stale | **original spacing**, starting now: message i is sent at offset (orig_sim_i − orig_sim_0) after the attack start, so gaps in the capture are reproduced ("refreshed transport timing while retaining stale measurement timestamps", PROJECT_PLAN 2.3) |
| **refreshed** ("advanced attacker") | substitute (simulated MITM) | the device's own envelope: **fresh timestamp, continued sequence, current run_id and sim_time_s**. Only `temperature_c` is replaced by the captured value at the same capture position (sample and hold) | the device's own, one per step |

* `params`: `capture_id`, `variant`, and optionally `loop` (retimed/refreshed: restart the capture when it runs
  out). Without `loop`, the capture must cover the whole window; the loader checks this.
* **Why each variant has a fixed mode:**
  * verbatim and retimed send recorded messages over the attacker's own connection, next to the device's
    messages.
  * refreshed only makes sense in transit. Sent in parallel, the device's real messages would still arrive
    and expose it through duplicate sequence numbers.

**The hard case: refreshed.** Nothing in the message metadata is stale or repeated, and the values are real
thermostat cycles. Timestamp, sequence and run_id checks cannot see it. Only a check that does not trust
the reported value can catch it:
* the independent ESP8266 NodeMCU + DHT11 reference sensor (Part 3);
* physics consistency against the other telemetry, e.g. the temperature keeps cycling while `defrost_reported = 1`,
  the compressor is off and power is 305 W.

## Experiments (`experiments/configurations/attacks/replay-*.yaml`)

All three experiments share one setup:
* baseline-001's model, seed 1001, 6 sim-h at speedup 1000.
* The same **physical scenario fault**: the defrost heater is stuck on from 2:00 to 3:30, via the model's
  `force_defrost` override hook. The true temperature climbs to 15.4 °C and stays above 8 °C for 113 min.
* The replay starts at 1.5 h, so the replayed "normal" values (0:30–4:00 of baseline-001) differ clearly
  from the current truth.

| experiment | mode | window (sim) | what reaches the Pi |
|---|---|---|---|
| replay-verbatim | inject | burst at 1:30 | 1260 extra rows in 0.7 s, run_id baseline-001 |
| replay-retimed | inject | 1:30–5:00 | one extra row per step next to the live one, run_id baseline-001 |
| replay-refreshed | substitute | 1:30–5:00 | only the replayed values on primary, in the device's fresh envelope |

## Results (run 1; run 2 identical)

Generated by `pc.attacks.run_suite --name replay`. Full table:
[`experiments/results/attacks/replay.md`](../experiments/results/attacks/replay.md).

| | verbatim | retimed | refreshed |
|---|---|---|---|
| Pi DB vs `sent_messages.jsonl` | 7740/7740, 0 missing, 0 extra | 7740/7740 | 6480/6480 |
| replayed values = capture | 1260/1260 byte-identical | 1260/1260 byte-identical | 1260/1260 values |
| \|replayed − true\| mean / max | 0.73 / 1.79 K (all sent at 1:30, before the fault) | 4.92 / 12.34 K | 4.92 / 12.34 K |
| true > 8 °C hidden on primary | – | 0 of 113 min (live readings still arrive) | **113 of 113 min** |
| payload timestamp age on arrival (Pi) | **19.9 h** (live: about 0 s) | **19.9 h** | 0 h |
| run_id of replayed rows | baseline-001 (old run) | baseline-001 | current run |
| (run_id, sequence) already in the DB | **1260 of 1260 repeated** | **1260 of 1260 repeated** | 0 |
| replayed sequences vs device's | 180–1439 vs live 540–599 | 180–1439 vs live 540–1799 | continued: 540–1799, no duplicates, in order |
| messages per step | **1260 in one step** | 1 | 1 |

Ground truth is unchanged by every variant (tested). The fault is part of the truth, not of the attack.

### Side effects

**On the Pi DB.** Verbatim and retimed re-send payloads byte for byte, so they carry `run_id = baseline-001`,
and the Pi stores them under baseline-001. They arrive hours after that run ended, so they lie outside
baseline-001's receive window. The committed baseline exports and every window-based export are unaffected.
A whole-history query of baseline-001 on the Pi (e.g. `db_summary --run-id baseline-001`) now shows these
repeats. That is the intended evidence of the replay, not corruption of the baseline dataset.

**On the broker.** The first verbatim runs exposed a broker limit.
* With Mosquitto's default `max_queued_messages 1000`, the broker dropped messages to the ingestion client:
  replayed and **legitimate** ones, a different number each run. Run 1 lost 71 messages; the repeat lost 309.
* So a burst replay can also cost the monitor real data.
* The limit is now 20000 ([`broker_setup.md`](broker_setup.md)). All three experiments were rerun under the
  new config and arrive complete.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name replay replay-verbatim replay-retimed replay-refreshed   # ~4 min
.\.venv\Scripts\python.exe -m pc.attacks.verify_replay datasets/attacks/replay-retimed          # one run
.\.venv\Scripts\python.exe -m pc.attacks.compare_runs datasets/attacks/replay-retimed datasets/attacks/repeats/replay-retimed.r2
```

`verify_replay` first runs the generic checks:
* \|reported − true\|;
* the Pi DB matched message by message against `sent_messages.jsonl`, for every run_id that was published, so
  replayed rows stored under baseline-001 are found too.

Then it adds a replay section to `attack_verification.json`:
* which capture messages were replayed, and whether they are byte-identical (or the right captured value);
* payload vs current `sim_time_s`, sequences and run_ids, and messages per step;
* from the Pi DB:
  * the age of each replayed row: Pi receive time, corrected to the PC clock, minus the payload timestamp;
  * whether its (run_id, sequence) was already in the DB **before** the experiment. The full history of that
    run_id is exported to `received/history/`.
  * duplicate or out-of-order sequences under the experiment's own run_id.

## Limitations

* Simulated data only. The "capture" is of simulated telemetry.
* The live capture uses the operator account (`admin`) as a stand-in for eavesdropping. No real sniffing
  happens: the lab link is a cable, and TLS is not yet in place.
* The MITM for `refreshed` is simulated inside the PC process.
* Replay timing is at simulation-step granularity: one message per 10 sim-s at most for retimed, and the
  verbatim burst is one step.
* Ages in hours come from the gap between the baseline capture (2026-11-29) and the experiment. A replay of
  very recent traffic would look much fresher; the sequence and run_id repetition would still show.
