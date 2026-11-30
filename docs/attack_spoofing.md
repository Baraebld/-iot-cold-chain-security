# Attack 1: temperature spoofing / false data injection (Task 2.2)

All values are **simulated**: the refrigerator model on the PC, not a real appliance or sensor.
Code: [`pc/attacks/spoofing.py`](../pc/attacks/spoofing.py) (type `temperature_spoofing`). Framework and
output format: [`attack_framework.md`](attack_framework.md). PROJECT_PLAN 2.2.

## Scenario

An attacker makes the monitoring system (the Pi) receive a false **primary temperature**
(`lab/fridge01/sensors/primary`). The goal is to make a fridge that is warming look fine, which hides a
cold-chain excursion. An obviously impossible value is also tested, to see whether the receiver accepts it.
Controller and energy telemetry are **not** touched: one attack, one topic. This is deliberate, because
it leaves a cross-signal inconsistency that the Part 3 detection can look for.

| mode | attacker capability | what reaches the Pi |
|---|---|---|
| `inject` | leaked device credential, MQTT user `attacker` (same ACL as the simulator: may publish, may **not** subscribe) | the real reading **and** a fake one for every step |
| `substitute` | simulated MITM between device and broker | **only** the fake reading. The real one never leaves the PC; the envelope is the device's |

## Variants (`params`)

| param | meaning |
|---|---|
| `variant: constant` + `value_c` | fixed value, e.g. 4.0 ("everything is fine"), or -20 / 40 (absurd) |
| `variant: offset` + `offset_c` | device reading + offset, e.g. -3 K (substitute only) |
| `variant: drift` + `drift_c_per_h` (+ `offset_c`, default 0) | reading + offset + rate × hours since attack start (substitute only) |
| `noise_std_c` (optional) | adds Gaussian noise from the attack's own seeded RNG, so a constant doesn't look like a stuck sensor |
| `sequence: naive \| smart` (inject only, default smart) | see below |
| `device_id: copy \| <id>` (inject only, default copy) | see below |

Offset and drift need the current reading. In inject mode the attacker can't subscribe (ACL), so it never
sees the reading. The loader therefore rejects offset/drift with `mode: inject`. Values are rounded to the
device's resolution (3 decimals), and every message is schema-valid. Note that -20 °C and 40 °C are
**inside** the schema range (-50…80 °C), so the Pi stores them as valid messages. Rejecting them is a
plausibility question for Part 3, not a schema question.

## How the injecting attacker picks the envelope (decision)

Assumption: the attacker has seen at least one legitimate message, e.g. from the leaked device config or a
capture before the ACL was tightened. It therefore knows the format, the interval (10 s sim), the
device_id and the run_id.

* **device_id: copied** (`fridge01-simulator`). This is the realistic choice. A foreign id is rejected by
  the Pi's known-device check and ends up in `invalid_messages`, which makes it a useless attack.
* **run_id: copied** from the legitimate stream.
* **sequence**, two strategies, both run as experiments:
  * **naive**: the attacker's own counter, starting at 1 at attack start. The receiver sees the sequence
    jump back from about 1800 to 1, and a second, interleaved sequence.
  * **smart**: continues the legitimate counter by reusing the number the device has just sent, so there is
    no gap or backward jump, but **every number arrives twice** with different values. This is the best case
    for the attacker, who knows the counter exactly. In the lab it is read from the legitimate stream, as a
    stand-in for estimating it from one captured message plus the fixed rate. A "next number" strategy
    (device's + 1) would collide with the device's next message in the same way, one step later.
* **timestamp**: the attacker's wall clock at publish. **sim_time_s**: the current simulated time.

In substitute mode the envelope (device_id, run_id, sequence, timestamp) is the device's. Only
`temperature_c` changes, so the sequence stays continuous with no duplicates.

## Rising true temperature (scenario)

Spoofing only matters when the truth is bad. Two situations are used:

1. **Scheduled defrost** (attack window 5–8 sim-h): baseline-001's first defrost runs at 6:00–6:20, and the
   true temperature reaches about 6.6–6.9 °C. That is a normal event, still below 8 °C.
2. **Stuck defrost heater** (`spoof-hide-fault-sub`): a **physical fault**, not caused by the attacker. It
   uses the model's documented override hook `Refrigerator.force_defrost(start_s, duration_s)` through the
   experiment's `scenario.faults` section. The heater stays on, with the compressor off, for 90 min from
   2 sim-h. The true temperature climbs to about 15 °C and stays above the 8 °C cold-chain limit for about
   113 min. The MITM substitutes 4.0 °C ± 0.1 from 1.5 h to 5 h, so the primary sensor never shows the
   excursion. The fault is labelled separately in `labels.csv` (`scenario_fault`) and appears in
   `ground_truth.csv` as `defrost_source = forced`.

## Experiments (`experiments/configurations/attacks/spoof-*.yaml`)

All use baseline-001's model, seed 1001, 9 sim-h at speedup 1000 (about 33 wall-s).

| experiment | mode | variant | sequence | window (sim-h) |
|---|---|---|---|---|
| spoof-const-plausible-inject-naive | inject | constant 4.0 ± 0.1 | naive | 5–8 (defrost) |
| spoof-const-plausible-inject-smart | inject | constant 4.0 ± 0.1 | smart | 5–8 |
| spoof-const-plausible-sub | substitute | constant 4.0 ± 0.1 | device's | 5–8 |
| spoof-const-abnormal-inject | inject | constant 40.0 | smart | 5–8 |
| spoof-const-abnormal-sub | substitute | constant -20.0 | device's | 5–8 |
| spoof-offset-sub | substitute | offset -3 K | device's | 5–8 |
| spoof-drift-sub | substitute | drift -1.5 K/h | device's | 5–8 |
| spoof-hide-fault-sub | substitute | constant 4.0 ± 0.1 + **stuck-heater fault** 2:00–3:30 | device's | 1.5–5 |

Offset and drift exist only as substitute, because inject can't see the reading (see above).

## Verification

```powershell
# everything: each experiment twice (run 2 = run_id <id>.r2 in datasets/attacks/repeats/, gitignored),
# verify both against the Pi DB, compare run 1 vs run 2, write experiments/results/attacks/spoofing.md
.\.venv\Scripts\python.exe -m pc.attacks.run_suite --name spoofing --glob "spoof-*"

# single steps
.\.venv\Scripts\python.exe -m pc.attacks.attack_runner spoof-offset-sub --overwrite
.\.venv\Scripts\python.exe -m pc.attacks.verify_attack datasets/attacks/spoof-offset-sub
.\.venv\Scripts\python.exe -m pc.attacks.compare_runs datasets/attacks/spoof-offset-sub datasets/attacks/repeats/spoof-offset-sub.r2
```

* **Effect** (`verify_attack`, from `ground_truth.csv` and `sent_messages.jsonl`): |reported − true| for
  every attacker-produced primary value (mean / median / p95 / max), the true and spoofed ranges in the
  window, and the minutes above 8 °C true where every primary value sent for that step was ≤ 8 °C (hidden).
  As a reference, the legitimate |measured − true| outside the window is also reported (sensor noise σ 0.1).
* **Pi DB**: rows with the run's `run_id` received in [start − 5 s, end + 30 s] (Pi clock, corrected by the
  measured Pi−PC offset), plus any matching invalid messages. They are matched **message by message** on
  every payload field, including timestamp and sequence, against the published records in
  `sent_messages.jsonl`. Pass means 0 missing and 0 extra. The duplicates of the smart inject are distinct
  messages (different temperature and timestamp) and are counted as such.
* **Repeat**: `compare_runs` compares ground truth, every sent record (simulator and attacker, including
  values and sequence numbers), labels and the measured effect, ignoring only the wall clock and run_id.

Results: [`experiments/results/attacks/spoofing.md`](../experiments/results/attacks/spoofing.md).

## Limitations

* Simulated data only. The "sensor" is the model's measured value. There is no real device or radio.
* The substitute MITM is simulated inside the PC process (no real interception on the network). It
  demonstrates the effect, not how to get on the path.
* The smart attacker knows the legitimate sequence exactly (best case). A real one would estimate it.
* The 8 °C limit is the generic chilled cold-chain bound, used here only to quantify a "hidden" excursion.
  It is not a detector.
* Only primary is spoofed. Controller/energy still tell the truth, which is deliberate (one attack per run).
