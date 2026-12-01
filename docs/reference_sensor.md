# Physical reference sensor: ESP8266 NodeMCU + DHT11 (Task 3.2)

> **Hardware change:** the project plan names an ESP32. This project uses an **ESP8266 NodeMCU + DHT11** instead
> (see `AGENTS.md`). Everything below is about that hardware.

## What is physical and what is simulated

| Stream | Origin | Topic |
|---|---|---|
| **Reference** | **PHYSICAL**: a real DHT11 measurement by the ESP8266 | `lab/fridge01/sensors/reference` |
| **Primary** | **SIMULATED**: the PC refrigerator simulator; in *reference-coupled* mode its true temperature is driven by the DHT11 | `lab/fridge01/sensors/primary` |

The two are never merged. The Pi stores them in separate tables (`reference_temperature`, `primary_temperature`).
In coupled runs the simulator logs the DHT11 values it used to `reference_coupling.csv`, separate from
`ground_truth.csv`.

## Firmware summary

`esp8266/reference_temperature_sensor/` (PlatformIO, `nodemcuv2`, Arduino). Flashing and wiring are in its README.

* Reads the DHT11 every **5 s** (the DHT11 allows ≥ 2 s). Publishes every **10 s**, and at once when the status changes.
* Publishes the **latest valid read**, not a median. With two reads per 10 s, a median adds nothing to the 1 °C
  resolution and only adds lag. Smoothing is done by the receivers: the coupled simulator here, and the Defense 1
  detector in Task 3.3.
* Status rules: `ok` means a valid read with 0–50 °C and 20–90 %RH. `invalid` means out of range, or a jump > 5 °C
  from the previous read. `disconnected` means ≥ 3 failed (NaN) reads in a row, which is reported within ~15 s.
  One or two failed reads keep the previous status (`consecutive_read_failures` shows the glitch). When the status
  isn't `ok`, `temperature_c` and `humidity_pct` are `null`.
* Time: SNTP from the Pi (chrony, 192.168.60.1). Until it syncs, `"timestamp": null` and `"time_synced": false`.
* `boot_id` is a random 32-bit hex value per boot (hardware RNG). `sequence` restarts at 1 on every boot.
* Non-blocking loop (millis timers, no `delay()`). Wi-Fi auto-reconnects; MQTT is retried every 5 s. QoS 0
  (PubSubClient), so a lost message shows up as a sequence gap.

## Done-when tests on the real board (2026-11-30/12-01, from the Pi DB)

| Test | Observed | Result |
|---|---|---|
| Continuous data | boot `c655b86d`, seq 1→12 every 10.00 s, all `ok` (~30.2 °C, ~20.4 %RH), ESP timestamp → Pi receive ≈ 10 ms, 0 invalid messages | pass |
| DHT11 data wire pulled | `consecutive_read_failures` 2 at 23:59:14, **`disconnected`** at 23:59:19 (≤ 15 s after the pull), `temperature_c` null | pass |
| Wire re-inserted | `ok` again at 23:59:59 | pass |
| NodeMCU USB unplugged / replugged | last message seq 24 at 00:00:39, nothing for 51 s, then **new boot_id `5b2bb6ca`, seq 1** at 00:01:30, with no action from the owner | pass |
| esp8266 publishes to primary | `Publish 1 failed: Not authorized`, not delivered (ACL test N7, both listeners) | pass |

Observation: seq 13–15 were `invalid` before the wire was pulled, with 0 read failures. The room air was at
~20 %RH, the DHT11's lower limit, and the specified rule (RH outside 20–90 % → `invalid`) triggered. The rule is
kept as specified. In very dry rooms it costs usable readings (see the agreement results). The DHT11 used here
also reports tenths of a degree (e.g. 30.3 °C), finer than the 1 °C in the datasheet. Accuracy is still ±2 °C.

## DHT11 limits and why they matter

| Limit | Value | Consequence |
|---|---|---|
| Accuracy | ±2 °C | A primary/reference difference below ~2 °C can't be called an attack |
| Resolution | 1 °C (integer steps) | The reference moves in steps. It is smoothed before comparing, and identical consecutive values are **normal**, not a replay |
| Range | 0–50 °C, 20–90 %RH | A freezer (< 0 °C) can't be measured. In a fridge (2–8 °C) the DHT11 works near the bottom of its range. High fridge humidity (> 90 %) makes the status `invalid` |
| Read rate | ≥ 2 s between reads | 5 s read and 10 s publish periods |
| Failed read | returns NaN | Handled as glitch (1–2 in a row) or `disconnected` (≥ 3) |
| Not waterproof | — | No ice-water bath; condensation damages it |

**Consequence for detection:** the comparison tolerance is about 2.5–3 °C, so spoofing offsets smaller than that
can't be detected by the reference comparison. That is a documented limitation, not a bug. The numbers are in
`datasets/processed/reference_agreement.json`.

## Physical setups (keep the DHT11 dry)

1. **Room air (easiest):** the NodeMCU and DHT11 on the desk, away from the PC exhaust and from sunlight. The
   temperature is stable at ~20–25 °C. This is enough to characterise agreement.
2. **Inside a real fridge:** put the DHT11 (or the whole NodeMCU, on a USB power bank) in a small **sealed plastic
   box** (zip bag / food box) so it stays dry. The temperature is 2–8 °C, at the bottom of the DHT11's range.
   Wi-Fi through a fridge door is weak: keep the Pi close, or run only the sensor cable through the door seal.
3. **Not allowed:** ice-water bath, or a bare sensor in a humid fridge (DHT11 isn't waterproof).

## Reference-coupled simulator mode (controlled comparison procedure)

```powershell
.\.venv\Scripts\python.exe -m pc.simulation.run_simulator --mode reference-coupled --run-id coupled-001 --duration 2h --speedup 1
```

* Subscribes to the reference topic as **`simreader`**, a read-only MQTT user (ACL: read `sensors/reference` only).
* Uses only messages that pass the shared schema, come from `fridge01-esp8266-ref` and have `sensor_status` `ok`.
* **TRUE temperature** = moving average of the valid DHT11 readings received in the last **60 s**. This smooths the
  1 °C steps into ramps. If no valid reading arrived for **30 s**, the last value is held and the step is logged as
  `stale` in `reference_coupling.csv`.
* **Measured/primary** = true + the simulator's own sensor noise (σ = 0.1 °C, `simulation.yaml`), as in standalone
  mode. The controller and energy run unchanged on the measured value. In room air the simulated compressor
  therefore stays ON all the time; that is expected and doesn't matter for this procedure.
* Real time only (`--speedup 1`). Output goes to `datasets/reference/<run_id>/`: `ground_truth.csv`,
  `published_messages.jsonl`, `reference_coupling.csv` (PHYSICAL values), and `run_metadata.json`
  (`mode`, smoothing parameters, readings used/rejected).
* Standalone remains the default. Its output is unchanged by this mode (test: `test_standalone_refrigerator_unchanged_by_hook`).

## Agreement characterisation and tolerance

```powershell
.\.venv\Scripts\python.exe -m pc.analysis.reference_agreement datasets/reference/coupled-001
```
This exports the run's primary messages and the reference messages from the Pi DB (by Pi receive time). It pairs
each primary message with the latest `ok` reference received ≤ 30 s earlier, and compares raw and smoothed values
(60 s rolling medians, as Defense 1 will). It writes `datasets/processed/reference_agreement.json`.

Tolerance: `round_up_0.5( 2.0 (DHT11 accuracy) + max(0.5 (half resolution), observed p99 |smoothed diff|) )`. In the
coupled lab setup the DHT11's absolute error cancels, because the primary is derived from it. The observed spread
is only resolution, lag and noise, so the ±2 °C accuracy is added for the real case of an independent primary
sensor.

### Results: coupled-001 (2026-12-01 00:02–02:02 UTC, 2 h real time)

Setup: NodeMCU on USB, DHT11 module on D0, in room air on the desk next to the PC (PHYSICAL measurement).
Primary = SIMULATED (reference-coupled mode, seed 42). Data: `datasets/reference/coupled-001/`,
`datasets/processed/reference_agreement.json`.

| Quantity | Value |
|---|---|
| primary messages / paired with a fresh `ok` reference | 720 / 720 (0 skipped) |
| reference messages during the run | 718, all `ok`, one boot_id, 0 sequence gaps |
| reference interval | 10.0 ± 0.2 s (p1 8.8 s, p99 11.1 s) |
| ESP8266 → Pi latency (receive − NTP timestamp) | median 0.074 s, p99 1.4 s (Wi-Fi) |
| room temperature (DHT11) / humidity | 24.5–27.4 °C / 26–31 %RH |
| primary − reference, raw | mean −0.004 °C, std 0.115, p99 \|diff\| 0.30 °C |
| primary − reference, smoothed (60 s medians) | mean −0.005 °C, std 0.077, max \|diff\| 0.40, **p99 \|diff\| 0.284 °C** |
| **tolerance** | round_up_0.5(2.0 + max(0.5, 0.284)) = **2.5 °C** |
| spoof offset never detected / always detected (lab) | < 2.22 °C / > 2.78 °C |
| worst case with an independent primary | 4.78 °C (tolerance + p99 + 2 °C DHT11 error) |

The tolerance is copied to `raspberry_pi/config/detection.yaml` (`reference_check.tolerance_c`); a Pi test checks
that both are equal. The 2 min export margin before/after the run is used only to warm up the smoothing; the stream
statistics above cover the run itself (the margin contained the earlier power-cycle test).

Not seen in this run: `invalid` readings. On 2026-11-30 the room was drier (~20 %RH) and the DHT11 status flapped
at its 20 %RH limit; during coupled-001 the humidity stayed at 26–31 %RH.
