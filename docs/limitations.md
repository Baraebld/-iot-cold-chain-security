# Limitations (consolidated)

One place for every known limitation; each item links to where it is measured or discussed. Read this before quoting
any number from the project.

## 1. Simulated vs physical data

- **The refrigerator is simulated.** Primary temperature, compressor / defrost state, power and energy come from a
  thermal model on the PC ([`simulation_model.md`](simulation_model.md)). It is plausible, but it is not a calibrated
  model of a real appliance.
- **The thresholds came from the same simulator family** (development baselines 001–003). The held-out runs differ in
  seed, ambient and attack parameters, not in the model. Detection rates on a real fridge would differ.
- **Only the DHT11 temperature / humidity is physical.** It sits in **room air on the desk**, not inside a fridge.
  That is why only reference-coupled runs (`coupled-*`, `live-ref-*`) are compared with it (`paired_run_id_pattern`,
  [`edge_operation.md`](edge_operation.md)). In those runs the simulator follows the room temperature.
- **Labelling:** files, plots and the dashboard always say "simulated" or "physical". The two are never merged in
  one series.

## 2. DHT11 accuracy and the minimum detectable spoof offset

| Property | Value | Consequence |
|---|---|---|
| Accuracy | ±2 °C (temperature), ±5 %RH | the primary-vs-reference tolerance must be ≥ 2 °C plus noise: **2.5 °C** ([`reference_sensor.md`](reference_sensor.md)) |
| Resolution | 1 °C | values step; 60 s medians are needed |
| Range | 0–50 °C, 20–90 %RH | cannot measure a freezer. Near 20 %RH (dry room) the status flaps to `invalid` → reference **unavailable** (the live spoof run of Task 3.6 fell into such an outage) |
| Interface | not waterproof, ≥ 2 s between reads, NaN on a failed read | no ice bath or wet fridge tests |

**Minimum detectable offset of the reference comparison** (spoof overlay on the physical recording `coupled-001`,
development data; [`evaluation.md`](evaluation.md) §4, `experiments/results/defense1/spoof_overlay_coupled-001.json`):

- |offset| ≤ 2 K: **never** detected;
- ±2.5 K: intermittently;
- ≥ 3 K: always, after about 70 s, with 0 false positives.

A sustained 2 K bias can hide a real warming from about 6.9 °C to 4.9 °C. This is the **main residual risk**. The
other defenses see such a spoof only when it starts or stops abruptly, not while it lasts.

## 3. Detection failure cases (held-out evaluation)

From [`evaluation.md`](evaluation.md) §5:

1. A **gradual drift** spoof (−0.8 K/h) was detected only **after** it ended, when the value jumped back.
2. **Sustained sub-tolerance offsets** (≤ 2 K) are visible to D2 only at their onset or end.
3. **Refreshed replay** (fresh envelope, old values): D1 is blind to it. D2 caught it only because the replayed curve
   contradicted the live controller state. Replaying controller and energy streams consistently as well would defeat it.
4. Verbatim / retimed replays are caught by stale timestamps only. Sequence repeats are not seen, because the replayed
   run_id is outside the detector's memory.
5. Slow faults (degraded compressor) take ~1–1.5 sim-hours to show in the energy and cycle statistics.

## 4. Small dataset

- **Size:** 11 held-out attack / fault events and 90 sim-h of normal data.
- **Recall:** 11/11 has a 95 % Clopper–Pearson lower bound of about **0.72**.
- **False positives:** 0 in 90 sim-h still allows up to about **0.8 per 24 sim-h** (95 %).
- **Reference results:** there is **no held-out recording** with the DHT11. The overlay and the disconnect test are
  development data (owner decision).
- **Variants:** one fridge, one firmware version, one attack implementation per variant.

## 5. Lab network and transport security

- **No TLS anywhere:** MQTT on 1883 in clear text, the dashboard over plain HTTP. Anyone on the lab cable or in the
  Wi-Fi with the PSK can sniff credentials and data. This is acceptable only because the cable is a dedicated PC↔Pi
  link and the hotspot is isolated (no routing, ufw). Network MITM is out of scope; the "substitute" mode only
  *simulates* it ([`threat_model.md`](threat_model.md)).
- **ESP8266 limits:** it supports WPA2-PSK only and has too little RAM for TLS. A real deployment needs a TLS-capable
  device.
- **ICS internet (owner's deviation):** it shares the cable (192.168.137.0/24). No project service binds to or allows
  that subnet, but the PC is a NAT router for the Pi while it is on. During Task 3.8 ICS was broken: the Pi had no
  internet and used its own clock as the chrony reference.
- **Clock sync:** the PC's Windows Time service is not running. The Pi−PC offset is measured over ssh (±5 ms) and
  corrected linearly. Transport latencies below ~5 ms are not resolvable ([`../experiments/results/edge/summary.md`](../experiments/results/edge/summary.md)).
  After the Pi lost power, its clock was set by hand. The ESP8266 kept an old NTP time until it re-synced, and
  `timestamp_check` correctly raised `stale_timestamp` on the reference.
- **Speedup 1000:** at 1000× the wall-clock latencies are not physically meaningful; the sim-time latencies are.

## 6. Credential threat model

- **The attacker holds a valid device credential** (`attacker` = same ACL as `simulator`). The separate account
  exists only for ground-truth labelling. **The detectors never use the username.**
- **Trusted credentials:** `detector` (publishes alerts) and `admin`. Whoever holds them can forge or suppress alerts.
  Compromise of the Pi itself is out of scope.
- **The `esp8266` credential is flashed into the NodeMCU.** Whoever extracts it can spoof the reference itself.
  Spoofing primary **and** reference consistently defeats Defense 1.
- **Dashboard:**
  - one shared user with a strong random password;
  - the Pi stores only a PBKDF2 hash;
  - no roles, no audit log;
  - sessions are lost on restart;
  - the cookie is not `Secure` (no HTTPS).

Full table: [`threat_model.md`](threat_model.md) "Part 3 additions".

## 7. Operation

- **Database growth:** the Pi DB grows without bound (0.57 GB on 2026-12-01). There is no retention policy, and
  dashboard live windows are capped at the newest 200 000 rows per stream.
- **Detector state is in memory.** After a restart the sequence and duplicate memories are empty, and a replay of
  data sent before the restart is caught only by timestamps.
- **Re-alert suppression** (once per sim-hour for D2/D3) keeps the alert volume low. It also makes window-level
  recall low (0.26).
- **No heatsink or fan on the Pi:** the SoC reached 73 °C at 1000 msg/s, and the "throttling occurred" bits were set
  at boot.
- **Not done:** the optional deep-learning detector (Task 3.7b) was not built. The project stays at rules and
  statistics, as the plan requires.

## 8. Known issues at the end of the project (2026-12-01, left as they are)

- **Pi clock:** after a power loss the Pi booted with an old saved time. Because ICS was down (see below), it was set
  by hand from the PC (offset Pi − PC about −0.3 s, then 0.0002 s). chrony now serves the Pi's own clock (local
  stratum 10), not an upstream NTP server.
- **Windows ICS is broken:** the Pi has no internet. That does not affect the lab (no project service uses
  192.168.137.0/24), but `deploy_pi.sh --venv` and `apt` cannot run until ICS is reset as Administrator on the PC.
- **ESP8266 time:** the NodeMCU had synced NTP while the Pi clock was wrong. Its reference timestamps were about 7 h
  old until its hourly re-sync at 05:35 UTC. Meanwhile `timestamp_check` raised `stale_timestamp` on the reference
  every minute (45 alerts, correct behaviour; they are visible in the dashboard).
