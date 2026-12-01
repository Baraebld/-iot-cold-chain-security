# Final technical report: outline

| # | Section | Figures / tables (already generated) | Source doc |
|---|---|---|---|
| 1 | Introduction, scope (simulated fridge, physical reference, lab network) | – | `PROJECT_PLAN.md` |
| 2 | Threat model | ACL test table P/N | [`threat_model.md`](threat_model.md), [`broker_setup.md`](broker_setup.md) |
| 3 | Architecture | Mermaid diagram | [`architecture.md`](architecture.md), [`mqtt_schema.md`](mqtt_schema.md) |
| 4 | Simulation and baseline | `experiments/results/baseline/baseline-001.png`, `baseline_distributions.png`, `baseline_stats.md`, `quality_report.md` | [`simulation_model.md`](simulation_model.md), [`baseline.md`](baseline.md) |
| 5 | Reference sensor (ESP8266 + DHT11) | `datasets/processed/reference_agreement.json` | [`reference_sensor.md`](reference_sensor.md) |
| 6 | Attacks | `experiments/results/attacks/*.md`, `experiments/results/attacks/plots/<id>.png`, `datasets/attacks/ctrl-cool-energy-fake/plots/actual_vs_reported.png` | [`attacks.md`](attacks.md) |
| 7 | Defenses | `experiments/results/defense{1,2,3}/dev_replay.md` | [`defenses.md`](defenses.md) |
| 8 | Edge operation and Pi resources | `experiments/results/edge/summary.md`, `resources.csv`, `load_test.csv` | [`edge_operation.md`](edge_operation.md) |
| 9 | Held-out evaluation | `experiments/results/evaluation/results.md` (§1–11), `detection_matrix.png`, `confusion_window.png`, `latency.png`, `metrics.csv` | [`evaluation.md`](evaluation.md) |
| 10 | Dashboard | `docs/figures/dashboard_attack_run.png`, `docs/figures/dashboard_live.png` | [`../dashboard/README.md`](../dashboard/README.md) |
| 11 | Limitations and failure cases | evaluation.md §5–6 | [`limitations.md`](limitations.md) |
| 12 | Conclusion and future work | – | – |
| A | Reproduction | – | `README.md` "Reproduce from scratch" |
