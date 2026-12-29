# Weakened / non-production settings

Every place where an experiment or the lab set-up uses a weaker setting than a real deployment would, with the reason
and how it is restored (project security rule). Broker authentication, the ACL and the lab-only listeners were never
weakened.

| Since | Setting | Where | Why | Restore / production value |
|---|---|---|---|---|
| 2026-12-01 (Task 3.6) | `reference_check.paired_run_id_pattern: "(coupled\|live-ref)-.*"`. Defense 1 compares the primary only with reference-coupled runs | `raspberry_pi/config/detection.yaml` | In the lab the DHT11 measures room air, not the simulated fridge. Comparing a 4 °C simulated fridge with a 25–31 °C room alerted in every standalone run (lab artefact). Standalone runs are still checked by timestamp/sequence/duplicate checks | A real installation, with the reference inside the compartment, sets `".*"` (the code default) |
| 2026-12-01 03:27–03:28 UTC (Task 3.6, temporary) | `COLDCHAIN_FAULT_INJECT=energy_monitor:300` in the systemd manager environment: a test flag that deliberately breaks one detector | Pi, `coldchain-detect` | Fault-isolation test (run `edge-fi-001`) | Restored straight away: `systemctl unset-environment` + restart. Verified that the new process has no flag (`scripts/edge_session.sh fault` prints "flag in detect env: 0") |
