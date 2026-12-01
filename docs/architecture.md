# System architecture and data flow

All refrigerator values are **SIMULATED** on the PC. Only the DHT11 temperature and humidity are **PHYSICAL**. The
ESP8266 NodeMCU + DHT11 replaces the ESP32 of the original plan (see [`reference_sensor.md`](reference_sensor.md)).

```mermaid
flowchart LR
  subgraph PC["PC · Windows · 192.168.50.1"]
    SIM["Simulator (pc/simulation)"]
    ATT["Attack runner (pc/attacks)"]
    GT[("ground_truth.csv, labels.csv")]
    ANA["Analysis / evaluation (pc/analysis)"]
    BR["Browser"]
  end
  subgraph PI["Raspberry Pi 5 · 192.168.50.10 / Wi-Fi 192.168.60.1"]
    MQ{{"Mosquitto 1883 (auth + ACL)"}}
    ING["coldchain-ingest"]
    DET["coldchain-detect (D1, D2, D3)"]
    DB[("SQLite coldchain.db")]
    DASH["coldchain-dashboard :8080 (read-only)"]
  end
  ESP["ESP8266 + DHT11 · 192.168.60.x"]

  SIM -- "actual state" --> GT
  SIM -- "reported: primary, ctrl/telemetry, energy (QoS 1)" --> MQ
  ATT -- "inject as attacker / substitute in reporting layer" --> MQ
  ESP -- "sensors/reference (Wi-Fi WPA2, QoS 0)" --> MQ
  MQ --> ING --> DB
  MQ --> DET
  DET -- "security/alerts" --> MQ
  DET --> DB
  DB --> DASH -- "HTTP + login, lab cable only" --> BR
  ANA -- "ssh: export, offline replay" --> DB
```

## Data flow

1. **Simulation:** the simulator writes the **actual** state to `ground_truth.csv` and publishes the **reported**
   values over MQTT. Ground truth never leaves the PC.
2. **Attacks:** attacks either publish with a leaked credential (`attacker`, inject) or replace values inside the
   simulator's reporting layer (substitute = simulated MITM). Every experiment writes `labels.csv`.
3. **Reference sensor:** the ESP8266 publishes the physical DHT11 reading every 10 s on the isolated Pi hotspot,
   with NTP time from the Pi.
4. **Ingestion:** Mosquitto authenticates every client and applies the ACL. `coldchain-ingest` validates and stores
   every message with the Pi receive time.
5. **Detection:** `coldchain-detect` runs all detectors on the Pi (the PC makes no security decisions). Alerts are
   published on `lab/fridge01/security/alerts` and stored in the DB.
6. **Dashboard:** `coldchain-dashboard` reads the DB read-only.
7. **Evaluation:** `pc.analysis.evaluate` replays the stored windows on the Pi through the frozen config and compares
   the alerts with `labels.csv`.

Details: [`network_setup.md`](network_setup.md), [`broker_setup.md`](broker_setup.md),
[`mqtt_schema.md`](mqtt_schema.md), [`defenses.md`](defenses.md), [`evaluation.md`](evaluation.md).
