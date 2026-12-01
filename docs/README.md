# Documentation map

Start with [`architecture.md`](architecture.md). Each topic below has **one** main document; the per-task documents
hold the details and the raw results.

| Topic | Main document | Details / evidence |
|---|---|---|
| System architecture, data flow (Mermaid) | [`architecture.md`](architecture.md) | – |
| Network: lab cable, Wi-Fi hotspot, firewall | [`network_setup.md`](network_setup.md) | `raspberry_pi/network/` |
| MQTT topics and message schemas | [`mqtt_schema.md`](mqtt_schema.md) | `shared/schemas/*.schema.json`; alert format in [`edge_operation.md`](edge_operation.md#common-alert-format) |
| Broker security: auth, ACL, listeners, tests | [`broker_setup.md`](broker_setup.md) | `raspberry_pi/broker/` (`coldchain.conf`, `acl`, `test_broker_acl.sh`) |
| Threat model and credential model | [`threat_model.md`](threat_model.md) | [`weakened_settings.md`](weakened_settings.md) (temporary weakenings, all restored) |
| Refrigerator simulation | [`simulation_model.md`](simulation_model.md) | [`baseline.md`](baseline.md), `experiments/results/baseline/` |
| Physical reference sensor (ESP8266 NodeMCU + DHT11) | [`reference_sensor.md`](reference_sensor.md) | `esp8266/reference_temperature_sensor/README.md` |
| Attack procedures | [`attacks.md`](attacks.md) | [`attack_framework.md`](attack_framework.md), [`attack_spoofing.md`](attack_spoofing.md), [`attack_replay.md`](attack_replay.md), [`attack_controller.md`](attack_controller.md), `experiments/results/attacks/` |
| Defense logic: every rule, threshold and why | [`defenses.md`](defenses.md#rule-summary) | [`detection_framework.md`](detection_framework.md), `raspberry_pi/config/detection.yaml`, `experiments/results/defense{1,2,3}/` |
| Live edge operation, latency, fault isolation | [`edge_operation.md`](edge_operation.md) | `experiments/results/edge/summary.md` |
| Evaluation results (held-out) | [`evaluation.md`](evaluation.md) | `experiments/results/evaluation/results.md`, `metrics.csv`, plots |
| Pi resource measurements | [`pi_resources.md`](pi_resources.md) | `experiments/results/edge/`, evaluation §9, `dashboard/README.md` |
| Dashboard | [`../dashboard/README.md`](../dashboard/README.md) | `figures/dashboard_*.png` |
| Limitations (all in one place) | [`limitations.md`](limitations.md) | – |
| Final report skeleton | [`report_outline.md`](report_outline.md) | – |
| Full reproduction from scratch | [`../README.md`](../README.md) | – |

## Naming of the hardware

The plan (`PROJECT_PLAN.md`) names an ESP32. This project uses an **ESP8266 NodeMCU + DHT11** instead; the change is
explained in [`reference_sensor.md`](reference_sensor.md).

"ESP32" still appears only in places that explain the change:

- the deleted broker account `esp32` (`broker_setup.md`, the ACL test N14);
- the tests that reject the old device id;
- the plan itself.

It also appears in **recorded** run configurations, which are kept byte-identical for reproducibility:
`datasets/**/config/default.yaml` lists the then-planned device id `fridge01-esp32-ref`, and the `expected_effect` text
of `replay-refreshed.yaml` names the then-planned sensor.
