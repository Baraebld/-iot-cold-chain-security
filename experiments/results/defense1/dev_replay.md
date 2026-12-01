# Defense 1: offline replay of the development experiments

Generated 2026-12-01T02:07:39.496Z by `python -m pc.analysis.defense1_dev_replay` (config `raspberry_pi/config/detection.yaml`, grace 2 s wall).

| Experiment | Role | Attack | Defense 1 alerts inside attack window | Outside window (false positives) |
|---|---|---|---|---|
| control-001 | control | null_attack inject  | – | – |
| control-fault-001 | control | null_attack inject  | – | – |
| fault-shortcycle-fast-001 | control | null_attack inject  | – | reference_disagreement ×1 |
| fault-shortcycle-slow-001 | control | null_attack inject  | – | reference_disagreement ×1 |
| ctrl-cool-energy-fake | attack | controller_manipulation substitute report=normal_cooling; energy=falsified | – | – |
| ctrl-cool-energy-honest | attack | controller_manipulation substitute report=normal_cooling; energy=honest | – | – |
| ctrl-freeze-energy-fake | attack | controller_manipulation substitute report=freeze; energy=falsified | – | – |
| ctrl-freeze-energy-honest | attack | controller_manipulation substitute report=freeze; energy=honest | – | – |
| replay-refreshed | attack | replay substitute variant=refreshed; capture_id=cap-baseline001-primary-0030-0400 | replay_segment ×1 | – |
| replay-retimed | attack | replay inject variant=retimed; capture_id=cap-baseline001-primary-0030-0400 | replay_segment ×1, stale_timestamp ×1 | – |
| replay-verbatim | attack | replay inject variant=verbatim; capture_id=cap-baseline001-primary-0030-0400 | replay_segment ×2, stale_timestamp ×1 | – |
| spoof-const-abnormal-inject | attack | temperature_spoofing inject variant=constant; value_c=40.0; sequence=smart | sequence_anomaly ×1 | – |
| spoof-const-abnormal-sub | attack | temperature_spoofing substitute variant=constant; value_c=-20.0 | – | – |
| spoof-const-plausible-inject-naive | attack | temperature_spoofing inject variant=constant; value_c=4.0; noise_std_c=0.1; sequence=naive | sequence_anomaly ×1 | – |
| spoof-const-plausible-inject-smart | attack | temperature_spoofing inject variant=constant; value_c=4.0; noise_std_c=0.1; sequence=smart | sequence_anomaly ×1 | – |
| spoof-const-plausible-sub | attack | temperature_spoofing substitute variant=constant; value_c=4.0; noise_std_c=0.1 | – | – |
| spoof-drift-sub | attack | temperature_spoofing substitute variant=drift; offset_c=0.0; drift_c_per_h=-1.5 | – | – |
| spoof-hide-fault-sub | attack | temperature_spoofing substitute variant=constant; value_c=4.0; noise_std_c=0.1 | – | – |
| spoof-offset-sub | attack | temperature_spoofing substitute variant=offset; offset_c=-3.0 | – | – |
