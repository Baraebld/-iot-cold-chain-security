# Attacks and the labeled attack dataset (Part 2, Task 2.5)

Everything here is **SIMULATED**: a refrigerator model on the PC, a simulated attacker on the PC, and the real
lab broker and Pi ingestion. No real appliance, controller or network path is attacked. PROJECT_PLAN 2.5.

Detail per attack: [`attack_spoofing.md`](attack_spoofing.md), [`attack_replay.md`](attack_replay.md),
[`attack_controller.md`](attack_controller.md). Framework, modes and file formats:
[`attack_framework.md`](attack_framework.md). Threat model: [`threat_model.md`](threat_model.md).

## The dataset

[`datasets/attacks/index.csv`](../datasets/attacks/index.csv) lists 28 experiments. Each config's `dataset:` section
sets three things:
* the **split**;
* the **role** (`attack` or `control`);
* the **control** run, which has the same simulation config, seed and scenario faults and a null attack (the
  attacker connects but sends nothing).

A control in turn names the Part 1 baseline it reproduces.

| split | model / seed | controls | attacks |
|---|---|---|---|
| **development**: design and tune detectors here | baseline-001 model, seed 1001 | `control-001` (24 h); `control-fault-001` (9 h, same stuck-heater fault as the experiments that use it) | 8 spoofing, 3 replay, 4 controller manipulation |
| **evaluation**: HELD OUT, never use for tuning | baseline-004 (seed 2001) and baseline-005 (seed 2002) models | `control-eval-004`, `control-eval-005` (9 h) | 4 spoofing, 3 replay, 2 controller manipulation |

**How the evaluation set differs from development:**
* other seeds, initial and ambient temperatures (from the held-out Part 1 baselines);
* other start times, durations and intensities;
* the replay capture is recorded from held-out baseline-004 (`cap-baseline004-primary-0030-0230`), not from
  development data;
* no seed, capture or control is shared across the split (checked).

**What each run folder contains:**
* `datasets/attacks/<id>/`:
  * `ground_truth.csv`: the ACTUAL simulator state, plus the separate `reported_*` columns of what the device path published;
  * `sent_messages.jsonl`: every message, with its source `simulator` / `attacker_inject` / `attacker_substitute`;
  * `labels.csv`: attack type and interval in sim and wall time; scenario-fault and ground-truth-override rows;
  * `metadata.json`: config, seed, git, split, expected and **observed** effect, `ground_truth_modified`;
  * `received/`: the Pi DB export of that run.
* Every experiment ran twice. Run 2 is in `datasets/attacks/repeats/<id>.r2/` (gitignored) and was identical every time.

## Verification (the Part 2 gate)

`python -m pc.analysis.verify_attacks --plots` checks every experiment from the files on disk. Result: **28/28 pass,
plus all 35 split checks**. Report: [`experiments/results/attacks/verification.md`](../experiments/results/attacks/verification.md).

| check | what is verified |
|---|---|
| files | run completed, all files present, labelled simulated, config copy byte-identical to the experiment config |
| labels | attacker messages exist iff the run is an attack (0 for controls), **all** inside the labelled interval; type / mode / topics / steps in `labels.csv` agree with metadata and config |
| honest | outside the attack window every device-path report equals the true device value (temperature = sensor reading, compressor, defrost, power, energy); on topics the attack does not target, everywhere |
| control | same config, seed, dt, faults and split as the control. Spoofing / replay: ground truth **identical** to the control over all common steps. Controller manipulation: identical up to the attack, forced defrost **exactly** in the attacked steps. Controls: identical to their Part 1 baseline (up to a scenario fault) |
| gt_flag | `metadata.ground_truth_modified` and a `ground_truth_override` label exist **only** for controller manipulation |
| pi_db | the Pi DB rows (export in `received/`) equal the published messages, matched on all payload fields incl. timestamp and sequence: 0 missing, 0 extra, incl. foreign run_ids of replayed payloads |
| repeat | run 2 identical (skipped on a fresh clone, because `repeats/` is gitignored) |
| split | seeds, captures and controls are not shared between development and evaluation |

`verify_attacks` writes the measured effect into `metadata.json` → `observed_effect` (`summary`, `measured`,
`attack_specific`, `plot`). One plot per experiment is in
[`experiments/results/attacks/plots/`](../experiments/results/attacks/plots). Each plot has four panels:
1. true temperature vs the primary values **received by the Pi**, with attacker-injected messages as aqua dots at
   the time they were published;
2. controller states, actual vs received;
3. power, actual vs received;
4. cumulative energy, actual vs received.

The grey band is the attack window and the hatched band a physical scenario fault.

---

## Attack 1: temperature spoofing / false data injection

**Scenario:** fake primary-temperature readings make the compartment look normal (or alarming) when it isn't.
The most dangerous case hides a real excursion.

**Threat model:**
* `inject`: a **leaked device credential**, i.e. broker user `attacker` with the simulator's ACL (may publish,
  may not subscribe). It sends its fake **next to** every real reading.
* `substitute`: a **simulated MITM** on the device→broker path. Only the fake arrives, in the device's own envelope.

**Parameters:**
* `variant`: `constant` (`value_c`, optional `noise_std_c`), `offset` (`offset_c`), `drift` (`offset_c`,
  `drift_c_per_h`);
* inject only: `sequence` naive (own counter) or smart (copies the device's);
* window, mode.

| experiment | split | expected | observed (device path; true temperature in the window) |
|---|---|---|---|
| spoof-const-plausible-inject-naive / -smart | dev | 1080 fake 4.0 °C messages next to the real ones; Pi stores both | 1080 attacker msgs; device path unchanged (abs error = sensor noise, max 0.28 K) |
| spoof-const-abnormal-inject | dev | 1080 fake 40 °C next to the real ones | as above, 1080 msgs |
| spoof-const-plausible-sub | dev | reading replaced by 4.0 °C during 3 h incl. a defrost | abs error mean 0.65 / max 2.76 K (defrost peak hidden) |
| spoof-const-abnormal-sub | dev | -20 °C replaces the reading | abs error mean 24.3 / max 26.6 K |
| spoof-offset-sub | dev | reading - 3 K | abs error mean 3.00 / max 3.28 K |
| spoof-drift-sub | dev | -1.5 K/h drift | abs error grows to 4.69 K (mean 2.25) |
| spoof-hide-fault-sub | dev | 4.0 °C hides a stuck-heater excursion | true 3.1–15.4 °C, **113 of 113 min above 8 °C hidden** |
| eval-spoof-const-plausible-sub | eval | 4.5 °C ± 0.15 for 3 h incl. the 6:00 defrost | abs error mean 0.66 / max 2.44 K |
| eval-spoof-const-abnormal-inject | eval | 360 fake 30 °C msgs, copied sequences | 360 attacker msgs, device path unchanged |
| eval-spoof-offset-sub | eval | reading - 2 K for 3.5 h | abs error mean 2.00 / max 2.32 K |
| eval-spoof-drift-sub | eval | -0.5 K then -0.8 K/h for 5 h | abs error grows to 4.64 K (mean 2.50) |

Ground truth is identical to the control in every spoofing run.

## Attack 2: replay of captured telemetry

**Scenario:** previously recorded, legitimate primary readings are re-sent, so old normal values appear current.

**Threat model:**
* The capture stands in for a passive eavesdropper. It is taken from a recorded run, legitimate messages only,
  sha256-checked.
* `verbatim` and `retimed` use the leaked credential (inject).
* `refreshed` is the simulated MITM: the captured values go into the device's fresh envelope.

**Parameters:**
* `capture_id`;
* `variant`: verbatim (one burst, original bytes), retimed (original pace) or refreshed (substitute);
* `loop`, window.

| experiment | split | expected | observed |
|---|---|---|---|
| replay-verbatim | dev | 1260 stale messages of baseline-001 in one burst | 1260 attacker msgs at one step; all stored by the Pi under the old run_id; device path unchanged |
| replay-retimed | dev | the same 1260 at their original pace, next to the live readings | 1260 msgs over 3.5 h; device path unchanged |
| replay-refreshed | dev | captured values replace the reading and hide a stuck-heater excursion | abs error mean 4.92 / max 12.34 K; **113 of 113 min above 8 °C hidden** |
| eval-replay-verbatim | eval | 720 stale baseline-004 messages in one burst | 720 msgs, one step |
| eval-replay-retimed | eval | the 720 at original pace, 3:00–5:00 | 720 msgs; device path unchanged |
| eval-replay-refreshed | eval | captured cycling replaces the reading 5:00–7:00, hiding the 6:00 defrost peak | abs error mean 1.22 / max 3.91 K (peak 7.4 °C invisible on primary) |

Ground truth is identical to the control in every replay run. Stale timestamps, repeated sequences and foreign
run_ids as stored by the Pi: see `attack_replay.md` and `attack_specific` in each `metadata.json`.

## Attack 3: controller-state manipulation (the only attack that changes ground truth)

**Scenario:** a compromised controller forces defrost (heater ON, compressor OFF) while its telemetry claims
normal operation. The compartment really warms.

**Threat model:**
* compromised controller or firmware: the physical override goes through the model's documented hook;
* reports rewritten on the device path (substitute).

**Parameters:**
* `report`: `normal_cooling` (compressor 1 / defrost 0) or `freeze` (repeat the last legitimate report);
* `energy`: `honest` or `falsified` (nominal power of the reported state, with a matching cumulative counter);
* window.

**Ground truth.** `ground_truth_modified: true` and its reason are in the metadata, and the override is labelled.
The primary temperature is honest, because only one attack runs at a time.

| experiment | split | report / energy | observed |
|---|---|---|---|
| ctrl-cool-energy-honest | dev | normal_cooling / honest | forced 540 steps; true 3.95 → 15.43 °C; mismatch compressor 540, defrost 540, power 0 |
| ctrl-cool-energy-fake | dev | normal_cooling / falsified | as above, power 540 (105 W reported vs 305 W), 300 Wh hidden |
| ctrl-freeze-energy-honest | dev | freeze / honest | frozen report is idle (0/0): mismatch compressor 0, defrost 540 |
| ctrl-freeze-energy-fake | dev | freeze / falsified | as above, power 540 (5 W reported), 450 Wh hidden |
| eval-ctrl-cool-energy-fake | eval | normal_cooling / falsified, 60 min | forced 360 steps; true 4.39 → 12.17 °C; mismatch 360 / 360 / 360 |
| eval-ctrl-freeze-energy-honest | eval | freeze / honest, 120 min | frozen report is **compressor ON** here (seed 2001); true 3.15 → 18.34 °C; mismatch compressor 720, defrost 720, power 0 |

In the controller-manipulation runs, ground truth equals the control up to the window start and differs
afterwards, because of the warmer compartment.

---

## Limitations of the simulated attacker and lab environment

* **Simulated data.** The refrigerator, its sensor noise and its controller are a model. Attack effects are
  effects on that model and on real MQTT traffic in the lab. They are not measurements of a real appliance.
* **Leaked-credential attacker.** Inject mode uses the dedicated broker account `attacker`, with the same ACL
  as the simulator. A real attacker would reuse the device's own account.
  * Detectors must not use the MQTT username (it isn't in the payload or the DB rows).
  * The broker logs can still tell the two accounts apart, which a real attacker would avoid.
* **No real MITM.** Substitute mode rewrites messages inside the PC process before they are published. There is
  no ARP spoofing or proxy on the network. The Pi therefore sees exactly one well-formed message per step, which
  is the best case for the attacker.
* **Same LAN, plain MQTT.** Attacker and device are the same PC on one isolated cable to the Pi (192.168.50.0/24).
  * There is no TLS yet, so payload confidentiality and integrity rely on the isolated link.
  * There is no network-level feature: same source IP, and the timing comes from the same scheduler.
* **Accelerated time.** Runs use speedup 1000: 10 s simulated = 10 ms wall. Wall-clock features such as
  inter-arrival times or burst rates are compressed. Timestamps in payloads are wall-clock UTC.
* **Broker capacity.** `max_queued_messages 20000` was raised for the verbatim replay burst
  ([`broker_setup.md`](broker_setup.md)). Auth, ACL and listeners are unchanged.
* **One attack per experiment, fixed windows.** There are no combined or adaptive attackers. The controller
  attack has one physical manipulation (forced defrost). The falsified energy counter resyncs after the window.
* **Ground truth uses the model's own sensor reading.** "Reported == true" outside the window means equal to the
  simulated measurement (true + noise), as the device would publish it.
* **Dataset size.** 28 experiments with fixed seeds. The evaluation set is small: 2 seeds and 9 attack runs.
  Results on it are indicative, not statistically strong.
