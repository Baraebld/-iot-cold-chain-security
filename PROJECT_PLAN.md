# IoT Cold-Chain Security Project --- Implementation Plan

## Project objective

Build and evaluate a simulated smart refrigerator / cold-chain
monitoring system, generate realistic IoT attacks from a PC, and detect
them at a Raspberry Pi 5 Edge Gateway. An ESP32 with an independent
physical temperature sensor will be integrated during the defense stage.

The project is organized into exactly three implementation parts:

1.  **Simulation** --- build and validate normal refrigerator operation.
2.  **Attacks** --- generate and validate attacks against the simulated
    system.
3.  **Defense** --- deploy detection on the Raspberry Pi 5 and integrate
    the ESP32 reference sensor.

Do not begin a later part until the completion criteria of the previous
part are met.

------------------------------------------------------------------------

# Architecture and responsibilities

## PC --- Refrigerator simulator and attack generator

The PC runs Python programs that represent the refrigerator and the
attacker.

**Normal simulation responsibilities** - Simulate internal refrigerator
temperature and ambient influence. - Simulate compressor ON/OFF
behavior. - Simulate defrost/heating behavior. - Simulate energy
consumption. - Publish telemetry to the Raspberry Pi 5 MQTT broker. -
Support repeatable runs and configurable simulation parameters.

**Attack responsibilities** - Generate spoofed temperature messages. -
Replay previously captured telemetry. - Manipulate controller telemetry
so reported state differs from simulated actual state. - Allow each
attack to be started and stopped independently.

The PC is not the security decision point. Detection and security
alerting run on the Raspberry Pi 5.

## Raspberry Pi 5 --- MQTT broker and Edge Security Gateway

The Raspberry Pi 5 is the central system.

-   Run the Mosquitto MQTT broker.
-   Receive normal simulator telemetry and, later, ESP32 reference
    measurements.
-   Run the detection services.
-   Log received data, detection results and alerts.
-   Measure resource use and detection latency.
-   Keep the detection pipeline running locally on the Pi.

The Pi should not depend on the PC to perform detection. The PC sends
data; the Pi processes it.

## ESP32 --- Independent physical reference sensor

The ESP32 is introduced in Part 3, not required to complete the initial
software simulation or attack experiments.

-   Read a physical temperature sensor.
-   Publish reference measurements to the Pi's MQTT broker.
-   Include timestamps or sequence numbers where practical.
-   Provide an independent measurement for comparison with the simulated
    / primary telemetry.

The ESP32 is a reference sensor, not a replacement for the PC
refrigerator simulator.

## Network

Initially connect the PC and Raspberry Pi 5 to the same trusted local
network. Use the Pi's LAN IP address as the MQTT broker address on the
PC and ESP32.

Do not expose the MQTT broker to the public internet. Start with a
controlled lab network. Before attack testing, configure broker
authentication and restrict access to the lab network. Document any
intentionally weakened settings used for a specific experiment and
restore the secure configuration afterward.

------------------------------------------------------------------------

# Part 1 --- Refrigerator simulation

## Goal

Create a repeatable normal-operation environment that produces
believable temperature, controller and energy telemetry. Establish a
clean baseline before writing attack scripts.

## 1.1 Prepare the development environment

**PC** - \[ \] Choose the development environment (Windows with WSL or
Linux). - \[ \] Install Python 3 and create a project virtual
environment. - \[ \] Install the Python packages needed for MQTT,
numerical simulation and data handling. - \[ \] Create the project
repository and initial README. - \[ \] Add a configuration file for
broker address, publish interval and simulation parameters.

**Raspberry Pi 5** - \[ \] Install and update Raspberry Pi OS. - \[ \]
Set a stable LAN address or DHCP reservation. - \[ \] Install Mosquitto
broker and MQTT command-line clients. - \[ \] Start Mosquitto as a
service and verify it starts after reboot. - \[ \] Create a dedicated
MQTT user and password. - \[ \] Restrict broker access to the local lab
network. - \[ \] Record the Pi's LAN IP address for the PC
configuration.

**Suggested PC packages**

``` bash
python -m venv .venv
# Activate the environment, then:
python -m pip install paho-mqtt numpy pandas matplotlib
```

**Suggested Pi packages**

``` bash
sudo apt update
sudo apt install mosquitto mosquitto-clients
sudo systemctl enable --now mosquitto
sudo systemctl status mosquitto
```

**Completion check** - \[ \] PC can reach the Pi over the local
network. - \[ \] An MQTT client on the PC can publish to the Pi. - \[ \]
A subscriber on the Pi can receive the test message. - \[ \] Broker
authentication works.

## 1.2 Define the refrigerator model

Implement the model in small steps. Keep simulation state separate from
MQTT publishing code.

**Temperature model** - \[ \] Define target temperature / setpoint. - \[
\] Define initial internal temperature and ambient temperature. - \[ \]
Model temperature rising when cooling is off. - \[ \] Model temperature
falling when the compressor is on. - \[ \] Model a faster temperature
rise during defrost. - \[ \] Add small configurable measurement noise. -
\[ \] Use a fixed simulation time step and document its relationship to
real time.

**Controller model** - \[ \] Define actual compressor state: ON or
OFF. - \[ \] Define actual defrost state: ON or OFF. - \[ \] Implement a
simple thermostat with separate ON and OFF thresholds (hysteresis) to
avoid rapid switching. - \[ \] Prevent physically inconsistent states
unless a specific experiment deliberately creates them. - \[ \] Keep
actual internal state separate from the values later reported over MQTT.

**Energy model** - \[ \] Define compressor power when ON. - \[ \] Define
baseline / standby power when OFF. - \[ \] Define any additional defrost
energy. - \[ \] Calculate energy per simulation interval and cumulative
energy. - \[ \] Document units (W for power, Wh or kWh for accumulated
energy).

**Important:** These are simulation values, not real refrigerator
measurements. Keep parameters configurable and label generated data as
simulated.

**Completion check** - \[ \] Temperature responds correctly to
compressor and defrost state. - \[ \] Compressor cycles without rapid
ON/OFF oscillation. - \[ \] Energy increases consistently with simulated
power and elapsed time. - \[ \] The simulation can run for an extended
period without crashing.

## 1.3 Define MQTT topics and message formats

Use a consistent topic namespace. Suggested initial topics:

  ----------------------------------------------------------------------------------
  Topic                              Publisher               Purpose
  ---------------------------------- ----------------------- -----------------------
  `lab/fridge01/sensors/primary`     PC simulator            Primary simulated
                                                             temperature

  `lab/fridge01/ctrl/telemetry`      PC simulator            Reported compressor and
                                                             defrost state

  `lab/fridge01/energy`              PC simulator            Power and cumulative
                                                             energy

  `lab/fridge01/security/alerts`     Pi detection service    Detection alerts

  `lab/fridge01/sensors/reference`   ESP32, Part 3           Independent physical
                                                             temperature
  ----------------------------------------------------------------------------------

Each message should use a documented JSON schema. Include: - Device
ID. - Measurement or event timestamp. - Sequence number that increases
for each message from that publisher. - Relevant values and units. -
Simulation run ID where useful.

Example primary-temperature message:

``` json
{
  "device_id": "fridge01-simulator",
  "run_id": "baseline-001",
  "sequence": 120,
  "timestamp": "2026-11-29T18:00:00Z",
  "temperature_c": 4.2
}
```

Example controller message:

``` json
{
  "device_id": "fridge01-simulator",
  "run_id": "baseline-001",
  "sequence": 120,
  "timestamp": "2026-11-29T18:00:00Z",
  "compressor_reported": 1,
  "defrost_reported": 0
}
```

Use UTC timestamps in stored records where possible. Document the schema
and validate incoming JSON rather than assuming every message is valid.

**Completion check** - \[ \] PC publishes each message type to the Pi. -
\[ \] Pi receives and parses all message types. - \[ \] Timestamps,
sequence numbers, device IDs and units are consistent. - \[ \] Invalid
or malformed messages do not crash the receiver.

## 1.4 Collect and inspect normal baseline data

-   [ ] Run the simulator with no attacks.
-   [ ] Save raw telemetry to CSV on the PC or to a data store on the
    Pi.
-   [ ] Record the simulation configuration and run ID with each
    experiment.
-   [ ] Plot temperature over time.
-   [ ] Plot compressor and defrost states over time.
-   [ ] Plot power and cumulative energy over time.
-   [ ] Check for missing messages, duplicate sequence numbers and
    impossible values.
-   [ ] Collect multiple runs with different starting conditions and
    durations.

**Completion check** - \[ \] At least one complete normal run is saved
and reproducible. - \[ \] Plots show understandable temperature and
compressor cycles. - \[ \] Baseline data contains no attack labels or
injected attack behavior. - \[ \] A short baseline description and
parameter table are documented.

## Part 1 deliverables

-   Working Python refrigerator simulator on the PC.
-   Mosquitto broker running on Raspberry Pi 5.
-   PC-to-Pi MQTT communication.
-   Documented MQTT topic and JSON schema.
-   Normal-operation CSV dataset and plots.
-   README instructions to reproduce a normal run.

**Gate: Do not start Part 2 until all Part 1 completion checks pass.**

------------------------------------------------------------------------

# Part 2 --- Attack generation

## Goal

Create controlled, repeatable attack scripts on the PC. Each attack must
have a clear threat scenario, a known start and end, and evidence that
it changes the intended data or behavior.

The Pi continues to act as the MQTT broker and receiver. In this part,
detection is not yet implemented; first verify that the attacks are
successfully generated and observable.

## 2.1 Prepare attack experiment controls

-   [ ] Create a separate attack runner; do not mix attack logic into
    the normal simulator.
-   [ ] Add configuration for attack type, start time, duration and
    intensity.
-   [ ] Record attack start/end times and experiment ID.
-   [ ] Preserve the normal simulator's actual state for later
    comparison.
-   [ ] Save clean baseline data and attacked data separately.
-   [ ] Ensure only one attack is active per experiment initially.

For each experiment, record: - Experiment ID. - Attack type. - Start and
end timestamps. - Attack parameters. - Simulator configuration. -
Expected effect. - Observed effect.

## 2.2 Attack 1 --- Temperature spoofing / false data injection

**Scenario:** An attacker publishes manipulated temperature readings so
the monitoring system receives a false value.

Tasks: - \[ \] Implement a spoofing script on the PC. - \[ \] Support a
constant false value and a configurable offset from the true simulated
value. - \[ \] Publish manipulated readings to the primary temperature
topic. - \[ \] Keep the true simulator temperature available in a
separate ground-truth log. - \[ \] Test values that are plausible as
well as obviously abnormal. - \[ \] Save the attack interval and
generated messages.

**Validation** - \[ \] Pi receives the spoofed values. - \[ \] The
ground-truth log shows the actual simulated temperature. - \[ \] The
difference between actual and spoofed readings can be measured. - \[ \]
The attack can be repeated with the same configuration.

## 2.3 Attack 2 --- Replay attack

**Scenario:** An attacker republishes previously captured normal
telemetry so that old values appear to be current.

Tasks: - \[ \] Capture a segment of normal temperature telemetry. - \[
\] Store the original payloads and timestamps. - \[ \] Implement a
replay script that republishes the captured payloads. - \[ \] Test
replay with original timestamps unchanged. - \[ \] Optionally test
replay with refreshed transport timing while retaining stale measurement
timestamps. - \[ \] Record the replay interval and source capture ID.

**Validation** - \[ \] Pi receives repeated historical readings. - \[ \]
Original timestamps and sequence numbers can be inspected. - \[ \]
Replay data is distinguishable from the current simulator ground
truth. - \[ \] The experiment is reproducible.

## 2.4 Attack 3 --- Controller-state manipulation

**Scenario:** Reported controller telemetry disagrees with the
simulator's actual controller state.

Tasks: - \[ \] Keep actual compressor and defrost states in the
simulator's ground-truth log. - \[ \] Add a separate reported-state
manipulation module. - \[ \] Simulate forced defrost / heating while
reporting normal cooling status. - \[ \] Example: actual defrost = 1 and
compressor = 0, while reported defrost = 0 and compressor = 1. - \[ \]
Publish manipulated controller telemetry to the controller topic. - \[
\] Record both actual and reported values.

**Validation** - \[ \] Pi receives the manipulated reported state. - \[
\] Ground truth proves that reported state differs from actual state. -
\[ \] Temperature and energy behavior reflect the actual simulated
state, not the falsified report. - \[ \] The mismatch is visible in
experiment plots.

## 2.5 Build the attack dataset and verify scenarios

-   [ ] Run each attack independently.
-   [ ] Run a normal control experiment with the same simulation
    configuration.
-   [ ] Save raw MQTT payloads and ground-truth simulator state.
-   [ ] Label attack type and attack interval in experiment metadata.
-   [ ] Plot normal values, attacked values and ground truth together.
-   [ ] Confirm no attack script silently changes the simulator ground
    truth unless that is explicitly part of the controller attack.
-   [ ] Document limitations of the simulated attacker and MQTT test
    environment.

## Part 2 deliverables

-   Three independent attack scripts: spoofing, replay and controller
    manipulation.
-   Attack configuration and experiment runner.
-   Ground-truth and MQTT message logs.
-   Labeled normal and attacked datasets.
-   Plots demonstrating each attack.
-   Reproducible attack instructions in the README.

**Gate: Do not start Part 3 until each attack is reproducible and its
effect is demonstrated in the logs and plots.**

------------------------------------------------------------------------

# Part 3 --- Edge defense on Raspberry Pi 5 and ESP32 integration

## Goal

Implement the security monitoring system on Raspberry Pi 5. Integrate an
ESP32 as an independent physical temperature reference, implement the
three defense mechanisms, and evaluate detection performance and Edge
resource use.

## 3.1 Prepare the Raspberry Pi 5 Edge software

-   [ ] Create a dedicated detection application on the Pi.
-   [ ] Subscribe to the simulator's MQTT topics.
-   [ ] Validate message format, device ID, timestamp and sequence
    number.
-   [ ] Store received data and detection results.
-   [ ] Separate MQTT ingestion, detection logic, alerting and logging
    into modules.
-   [ ] Ensure a temporary detection error does not stop the MQTT
    broker.
-   [ ] Configure services to start automatically after reboot.
-   [ ] Add structured logs with timestamps and experiment IDs.

**Completion check** - \[ \] Pi receives normal and attacked messages
continuously. - \[ \] Detection application runs locally on the Pi. - \[
\] Data and alerts are saved with traceable timestamps.

## 3.2 Defense 1 --- Independent temperature sensor and telemetry integrity

**Purpose:** Detect disagreement between the primary temperature
telemetry and an independent physical reference measurement, and
identify stale or repeated messages.

**ESP32 integration tasks** - \[ \] Select and connect a suitable
temperature sensor to the ESP32. - \[ \] Read temperature at a
documented interval. - \[ \] Validate sensor readings and handle sensor
disconnection or invalid values. - \[ \] Connect ESP32 to the lab
network. - \[ \] Configure it to publish reference readings to
`lab/fridge01/sensors/reference`. - \[ \] Include device ID, timestamp
and sequence number. - \[ \] Verify that the Pi receives the ESP32
messages.

**Pi detection tasks** - \[ \] Compare primary and reference
temperatures. - \[ \] Establish a justified tolerance based on sensor
accuracy, placement and expected environmental differences. - \[ \]
Require a sustained or repeated discrepancy before raising an alert
where appropriate. - \[ \] Detect stale timestamps, repeated sequence
numbers and duplicate payload patterns. - \[ \] Detect missing
reference-sensor data and report sensor unavailability separately from a
confirmed attack. - \[ \] Log the comparison values and reason for every
alert.

**Important experimental limitation:** The ESP32 sensor is a physical
reference while the PC refrigerator is simulated. They may not naturally
measure the same thermal environment. For a valid comparison experiment,
define a controlled test procedure and clearly distinguish physical
reference measurements from simulated ground truth. Do not claim that
two unrelated temperatures should always match exactly.

**Completion check** - \[ \] Pi receives independent ESP32 readings. -
\[ \] Sensor disagreement can be detected under a controlled test. - \[
\] Stale / duplicate telemetry tests produce the expected integrity
alerts. - \[ \] Sensor disconnection is not mislabeled as a confirmed
spoofing attack.

## 3.3 Defense 2 --- Compressor behavior and controller-state monitoring

**Purpose:** Detect abnormal compressor cycles and inconsistencies
between reported controller states and observed system behavior.

Tasks: - \[ \] Establish normal compressor ON/OFF cycle characteristics
from Part 1 baseline runs. - \[ \] Define features such as ON duration,
OFF duration, switching frequency and defrost duration. - \[ \] Monitor
reported controller states over time. - \[ \] Compare reported state
patterns with temperature trends and energy behavior. - \[ \] Detect
implausible or abnormal cycle durations and excessive switching. - \[ \]
Detect controller-state inconsistencies, including the forced-defrost
scenario. - \[ \] Log the feature values and evidence supporting each
alert.

**Optional model:** Evaluate a time-series anomaly detector such as an
LSTM Autoencoder only after a reliable normal baseline dataset exists.
Compare it against a simple rule-based or statistical baseline. Do not
assume Deep Learning is better without experimental evidence.

**Completion check** - \[ \] Normal cycle behavior is characterized. -
\[ \] Controller manipulation is detected in the defined test. - \[ \]
Abnormal cycle experiments generate traceable alerts. - \[ \] False
alarms during normal runs are measured.

## 3.4 Defense 3 --- Energy consumption anomaly detection

**Purpose:** Identify unusual energy patterns that may indicate abnormal
compressor or defrost behavior.

Tasks: - \[ \] Consume the power and cumulative-energy telemetry from
the simulator. - \[ \] Establish normal energy patterns from baseline
runs. - \[ \] Check consistency between compressor state and expected
power. - \[ \] Detect unexpected high consumption, continuous
consumption and abnormal energy accumulation. - \[ \] Compare energy
anomalies with temperature and controller events. - \[ \] Generate
alerts with timestamps and supporting measurements.

**Optional model:** Compare a simple statistical threshold or
moving-window baseline with a time-series anomaly detector if enough
data is available.

**Completion check** - \[ \] Normal energy behavior is characterized. -
\[ \] Designed energy anomalies are detected. - \[ \] Energy
calculations and units are validated. - \[ \] False positive behavior is
measured on normal runs.

## 3.5 Integrate and operate the complete Edge defense

-   [ ] Run the MQTT broker and all detection services on Raspberry Pi
    5.
-   [ ] Connect the PC simulator and attack generator to the Pi broker.
-   [ ] Connect the ESP32 reference sensor.
-   [ ] Route all detection alerts to a common alert topic and log.
-   [ ] Include alert type, severity, timestamp, experiment ID and
    supporting evidence.
-   [ ] Test that one detector failing does not silently disable the
    others.
-   [ ] Measure CPU, RAM and detection latency on the Pi.
-   [ ] Confirm the Pi can continue receiving data while detection is
    running.

## 3.6 Evaluation and experiments

Run controlled experiments with the same or comparable configurations.

  -----------------------------------------------------------------------
  Experiment                          Expected defense
  ----------------------------------- -----------------------------------
  Normal operation                    No unnecessary alerts

  Temperature spoofing                Independent sensor / integrity
                                      validation

  Replay attack                       Timestamp, sequence and freshness
                                      validation

  Controller manipulation             Compressor and state-consistency
                                      monitoring

  Abnormal compressor cycle           Compressor behavior monitoring

  Abnormal energy consumption         Energy anomaly detection

  Reference sensor disconnected       Sensor availability alert
  -----------------------------------------------------------------------

Calculate and report: - Detection rate / recall. - Precision. -
F1-score. - False positive rate. - Detection latency. - CPU and RAM
usage on Raspberry Pi 5.

Define the unit of evaluation clearly (message-level or
attack-event-level). Use separate runs for development and final
evaluation to avoid tuning and testing on the same data. Report results
for each attack separately, not only one combined score.

Compare: - Baseline system without defenses. - Rule-based / statistical
defenses. - Any optional Deep Learning detector. - Combined defense
system.

## 3.7 Final dashboard and documentation

-   [ ] Build a dashboard showing temperature, controller state and
    energy.
-   [ ] Show primary and ESP32 reference readings separately.
-   [ ] Display detected attacks and security alerts.
-   [ ] Show alert history and experiment identifiers.
-   [ ] Include a system architecture diagram.
-   [ ] Include MQTT topic and message schema documentation.
-   [ ] Document attack procedures and defense logic.
-   [ ] Present experimental metrics and limitations.
-   [ ] Document Raspberry Pi 5 resource measurements.

## Part 3 deliverables

-   Raspberry Pi 5 MQTT broker and Edge detection application.
-   ESP32 with independent physical temperature sensor.
-   Three defense mechanisms.
-   Optional, experimentally justified time-series anomaly detector.
-   Common security alert and logging system.
-   Evaluation results, plots and dashboard.
-   Final technical report and reproducible README.

------------------------------------------------------------------------

# Suggested repository structure

``` text
iot-cold-chain-security/
│
├── pc/
│   ├── simulation/
│   │   ├── refrigerator.py
│   │   ├── temperature.py
│   │   ├── compressor.py
│   │   └── energy.py
│   │
│   └── attacks/
│       ├── spoofing.py
│       ├── replay.py
│       ├── controller_manipulation.py
│       └── attack_runner.py
│
├── raspberry_pi/
│   ├── mqtt/
│   │   └── subscriber.py
│   ├── detection/
│   │   ├── sensor_integrity.py
│   │   ├── compressor_monitor.py
│   │   ├── energy_monitor.py
│   │   └── models/
│   ├── alerts/
│   └── services/
│
├── esp32/
│   └── reference_temperature_sensor/
│
├── shared/
│   ├── schemas/
│   └── config/
│
├── datasets/
│   ├── baseline/
│   ├── attacks/
│   └── processed/
│
├── experiments/
│   ├── configurations/
│   ├── logs/
│   └── results/
│
├── dashboard/
├── docs/
├── requirements.txt
└── README.md
```

# Working rules

1.  **Respect the three-part order:** simulation → attacks → defense.
2.  **Keep ground truth:** retain the simulator's actual state
    separately from MQTT-reported values.
3.  **Make experiments reproducible:** record configuration, timestamps,
    run IDs and attack parameters.
4.  **Keep responsibilities clear:** PC simulates and attacks; Raspberry
    Pi 5 brokers and detects; ESP32 provides a physical reference
    measurement.
5.  **Start simple:** validate rules and statistical baselines before
    adding Deep Learning.
6.  **Do not overclaim:** clearly distinguish simulated behavior from
    measurements made by physical hardware.
7.  **Test each module independently** before integrating it into the
    complete system.

# First milestone --- Start here

The first implementation session should complete only these tasks:

-   [ ] Prepare the PC Python environment.
-   [ ] Install Mosquitto on Raspberry Pi 5.
-   [ ] Connect PC and Pi to the same local network.
-   [ ] Verify MQTT publish/subscribe communication.
-   [ ] Create a minimal Python script that publishes a test temperature
    every 10 seconds.
-   [ ] Verify the Pi receives and logs the messages.

**Stop after this milestone and verify the communication before
implementing the full refrigerator model.**
