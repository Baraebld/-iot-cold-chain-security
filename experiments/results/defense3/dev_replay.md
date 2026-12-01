# Defense 3: offline replay of the development experiments

Generated 2026-12-01T02:37:34.289Z by `python -m pc.analysis.defense3_dev_replay` (config `raspberry_pi/config/detection.yaml`, recovery 7200 sim-s). SIMULATED data.

False positives: **0** alerts in 264 sim-h of event-free controls; **0** outside any labelled window in all 23 development experiments (435 sim-h).

| Experiment | Role | Attack / fault | Inside window (first: sim-s after start) | After (recovery) | Outside (FP) |
|---|---|---|---|---|---|
| control-001 | control | null_attack inject | – | – | – |
| control-fault-001 | control | null_attack inject; fault forced_defrost@7200+5400s | sustained_power ×1 (4970 s), window_1h ×1 (2350 s) | sustained_power ×1, window_6h ×3, window_1h ×1 | – |
| energy-degraded-001 | control | null_attack inject; fault degraded_compressor@14400+93600s | sustained_power ×3 (10440 s), window_24h ×6 (72010 s), window_6h ×16 (15500 s) | – | – |
| fault-shortcycle-fast-001 | control | null_attack inject; fault short_cycle@7200+3600s | – | – | – |
| fault-shortcycle-slow-001 | control | null_attack inject; fault short_cycle@10800+7200s | – | – | – |
| ctrl-cool-energy-fake | attack | controller_manipulation substitute report=normal_cooling; energy=falsified | sustained_power ×1 (4970 s), integration_mismatch ×1 (5400 s), window_1h ×1 (5400 s) | sustained_power ×1 | – |
| ctrl-cool-energy-honest | attack | controller_manipulation substitute report=normal_cooling; energy=honest | sustained_power ×1 (4970 s), window_1h ×1 (2340 s), measured_heater ×2 (20 s) | sustained_power ×1, window_1h ×1 | – |
| ctrl-freeze-energy-fake | attack | controller_manipulation substitute report=freeze; energy=falsified | integration_mismatch ×1 (5400 s), window_1h ×1 (5400 s) | sustained_power ×1 | – |
| ctrl-freeze-energy-honest | attack | controller_manipulation substitute report=freeze; energy=honest | sustained_power ×1 (4970 s), window_1h ×1 (2340 s), measured_heater ×2 (20 s) | sustained_power ×1, window_1h ×1 | – |
| replay-refreshed | attack | replay substitute variant=refreshed; capture_id=cap-baseline001-primary-0030-0400; fault forced_defrost@7200+5400s | sustained_power ×2 (6770 s), window_1h ×2 (4150 s) | – | – |
| replay-retimed | attack | replay inject variant=retimed; capture_id=cap-baseline001-primary-0030-0400; fault forced_defrost@7200+5400s | sustained_power ×2 (6770 s), window_1h ×2 (4150 s) | – | – |
| replay-verbatim | attack | replay inject variant=verbatim; capture_id=cap-baseline001-primary-0030-0400; fault forced_defrost@7200+5400s | sustained_power ×1 (4970 s), window_1h ×1 (2350 s) | sustained_power ×1, window_1h ×1 | – |
| spoof-const-abnormal-inject | attack | temperature_spoofing inject variant=constant; value_c=40.0; sequence=smart | – | – | – |
| spoof-const-abnormal-sub | attack | temperature_spoofing substitute variant=constant; value_c=-20.0 | – | – | – |
| spoof-const-plausible-inject-naive | attack | temperature_spoofing inject variant=constant; value_c=4.0; noise_std_c=0.1; sequence=naive | – | – | – |
| spoof-const-plausible-inject-smart | attack | temperature_spoofing inject variant=constant; value_c=4.0; noise_std_c=0.1; sequence=smart | – | – | – |
| spoof-const-plausible-sub | attack | temperature_spoofing substitute variant=constant; value_c=4.0; noise_std_c=0.1 | – | – | – |
| spoof-drift-sub | attack | temperature_spoofing substitute variant=drift; offset_c=0.0; drift_c_per_h=-1.5 | – | – | – |
| spoof-hide-fault-sub | attack | temperature_spoofing substitute variant=constant; value_c=4.0; noise_std_c=0.1; fault forced_defrost@7200+5400s | sustained_power ×2 (6770 s), window_1h ×2 (4150 s) | window_6h ×3 | – |
| spoof-offset-sub | attack | temperature_spoofing substitute variant=offset; offset_c=-3.0 | – | – | – |
| baseline-001 | baseline (Part 1) | ambient 22.0 C, start 6.0 C | – | – | – |
| baseline-002 | baseline (Part 1) | ambient 25.0 C, start 8.0 C | – | – | – |
| baseline-003 | baseline (Part 1) | ambient 20.0 C, start 5.0 C | – | – | – |
