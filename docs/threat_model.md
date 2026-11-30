# Threat model (initial, Task 0.2)

Scope: the lab MQTT deployment. A PC refrigerator **simulator** publishes to a Mosquitto
broker on the Raspberry Pi 5, where detection runs. An ESP32 reference sensor is added in Part 3.
All refrigerator data is **simulated**. This document will be extended in Part 2 (attacks).

## Assets

| Asset | Why it matters |
|---|---|
| Primary temperature telemetry (`lab/fridge01/sensors/primary`) | Cold-chain compliance decisions depend on it |
| Controller telemetry (`lab/fridge01/ctrl/telemetry`) | Reports compressor/defrost state |
| Energy telemetry (`lab/fridge01/energy`) | Side channel for checking controller behaviour |
| Reference temperature (`lab/fridge01/sensors/reference`, Part 3) | Independent physical check |
| Security alerts (`lab/fridge01/security/alerts`) | The defender's output. Must not be forgeable by data publishers |
| Broker credentials | Control who can publish/subscribe |

## Attacker model: compromised / leaked credential

The project's attacker **holds a valid MQTT credential with the same rights as the
legitimate simulator**. For example, the credential leaked from the device's config, or
the field device itself was compromised. In the lab this is the separate broker account
**`attacker`**, whose ACL is identical to `simulator`:

* **Can:** connect to the broker on the lab link, and publish well-formed messages to
  `sensors/primary`, `ctrl/telemetry` and `energy`, in parallel with (or instead of)
  the legitimate simulator.
* **Cannot (enforced by the ACL, verified in Task 0.2 tests N5, N9):** subscribe to or
  read any topic, publish to the reference-sensor topic, or publish/forge security alerts.
* **Cannot (by network design):** reach the broker from outside the lab cable. The broker
  listens on 192.168.50.10 and 127.0.0.1 only, and ufw allows 1883 only from 192.168.50.0/24.

Why a separate account rather than reusing `simulator`: the broker log then shows which
connections belong to the attack. That's useful for **ground-truth labelling** of
experiments. **The detectors on the Pi must not use the username as a detection signal**,
because a real attacker with a leaked credential would log in as `simulator`.
Detection must rely on message content, timing, sequence numbers and physical consistency.
This is a deliberate experimental simplification, and it must be stated in the results.

Attacks this model enables (implemented in Part 2): temperature spoofing / false data
injection, replay of captured telemetry, controller-state manipulation.

### How attacks are injected (Task 2.1)

Details: [`attack_framework.md`](attack_framework.md).

* **inject:** the attacker publishes its own messages as `attacker`, in parallel with the
  legitimate simulator. This is the leaked-credential threat above.
* **substitute:** a simulated man-in-the-middle. While the attack is active, the simulator's
  reporting layer hands a topic's values to the attack, and what the attack returns (or a drop)
  is sent instead, on the simulator's connection. This models an on-path attacker without
  attacking the real network, which stays out of scope (below).

In both modes the simulator's TrueState is never changed. Ground truth stays separate from
what is reported.

## Explicitly out of scope (for now)

* Passive sniffing or active MITM on the Ethernet cable (no TLS on the lab link). Part 2's
  "substitute" mode only *simulates* MITM inside the simulator process.
* Compromise of the Raspberry Pi itself, the broker, or the detection service.
* Denial of service / flooding of the broker.
* Attacks on the ESP32 or its Wi-Fi (Part 3 may revisit this).
* Physical tampering with the reference sensor.

## Defensive assumptions

* The Pi, the broker and the `detector` / `admin` credentials are trusted.
* The PC↔Pi cable is a trusted, dedicated link. The Pi's internet via Windows ICS is
  outbound-only NAT. Nothing on the internet can open connections to the Pi.
* Clocks are NTP-synchronized (needed for replay/freshness checks later).
