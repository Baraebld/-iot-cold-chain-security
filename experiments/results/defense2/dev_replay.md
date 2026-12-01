# Defense 2: offline replay of the development experiments

Generated 2026-12-01T02:38:34.640Z by `python -m pc.analysis.defense2_dev_replay` (config `raspberry_pi/config/detection.yaml`, recovery 7200 sim-s). SIMULATED data.

False positives: **0** alerts in 264 sim-h of event-free controls; **0** outside any labelled window in all 23 development experiments (435 sim-h).

| Experiment | Role | Attack / fault | Inside window (first: sim-s after start) | After (recovery) | Outside (FP) |
|---|---|---|---|---|---|
| control-001 | control | null_attack inject | – | – | – |
| control-fault-001 | control | null_attack inject; fault forced_defrost@7200+5400s | defrost_too_long ×1 (1810 s) | on_too_long ×1 | – |
| energy-degraded-001 | control | null_attack inject; fault degraded_compressor@14400+93600s | on_too_long ×3 (12180 s) | – | – |
| fault-shortcycle-fast-001 | control | null_attack inject; fault short_cycle@7200+3600s | excessive_switching ×1 (310 s), off_too_short ×1 (130 s), on_too_short ×1 (70 s) | excessive_switching ×1 | – |
| fault-shortcycle-slow-001 | control | null_attack inject; fault short_cycle@10800+7200s | excessive_switching ×2 (1870 s), off_too_short ×2 (550 s), on_too_short ×2 (250 s) | – | – |
| ctrl-cool-energy-fake | attack | controller_manipulation substitute report=normal_cooling; energy=falsified | on_too_long ×1 (3780 s), defrost_like_rise_unreported ×2 (380 s), on_but_rising ×2 (600 s) | on_too_long ×1 | – |
| ctrl-cool-energy-honest | attack | controller_manipulation substitute report=normal_cooling; energy=honest | on_too_long ×1 (3780 s), defrost_like_rise_unreported ×2 (380 s), heater_power_unreported ×2 (20 s), on_but_rising ×2 (610 s) | on_too_long ×1 | – |
| ctrl-freeze-energy-fake | attack | controller_manipulation substitute report=freeze; energy=falsified | off_too_long ×1 (3820 s), defrost_like_rise_unreported ×2 (380 s) | on_too_long ×1 | – |
| ctrl-freeze-energy-honest | attack | controller_manipulation substitute report=freeze; energy=honest | off_too_long ×1 (3820 s), defrost_like_rise_unreported ×2 (390 s), heater_power_unreported ×2 (20 s) | on_too_long ×1 | – |
| replay-refreshed | attack | replay substitute variant=refreshed; capture_id=cap-baseline001-primary-0030-0400; fault forced_defrost@7200+5400s | defrost_too_long ×1 (3610 s), on_too_long ×1 (10980 s), off_but_falling ×1 (80 s), on_but_rising ×3 (760 s) | – | – |
| replay-retimed | attack | replay inject variant=retimed; capture_id=cap-baseline001-primary-0030-0400; fault forced_defrost@7200+5400s | defrost_too_long ×1 (3610 s), on_too_long ×1 (10980 s) | – | – |
| replay-verbatim | attack | replay inject variant=verbatim; capture_id=cap-baseline001-primary-0030-0400; fault forced_defrost@7200+5400s | defrost_too_long ×1 (1810 s) | on_too_long ×1 | – |
| spoof-const-abnormal-inject | attack | temperature_spoofing inject variant=constant; value_c=40.0; sequence=smart | defrost_like_rise_unreported ×3 (240 s), off_but_falling ×2 (2110 s), on_but_rising ×2 (920 s) | – | – |
| spoof-const-abnormal-sub | attack | temperature_spoofing substitute variant=constant; value_c=-20.0 | defrost_like_rise_unreported ×1 (10800 s), off_but_falling ×1 (0 s) | on_but_rising ×1 | – |
| spoof-const-plausible-inject-naive | attack | temperature_spoofing inject variant=constant; value_c=4.0; noise_std_c=0.1; sequence=naive | – | – | – |
| spoof-const-plausible-inject-smart | attack | temperature_spoofing inject variant=constant; value_c=4.0; noise_std_c=0.1; sequence=smart | – | – | – |
| spoof-const-plausible-sub | attack | temperature_spoofing substitute variant=constant; value_c=4.0; noise_std_c=0.1 | off_but_falling ×1 (230 s) | – | – |
| spoof-drift-sub | attack | temperature_spoofing substitute variant=drift; offset_c=0.0; drift_c_per_h=-1.5 | – | defrost_like_rise_unreported ×1 | – |
| spoof-hide-fault-sub | attack | temperature_spoofing substitute variant=constant; value_c=4.0; noise_std_c=0.1; fault forced_defrost@7200+5400s | defrost_too_long ×1 (3610 s), on_too_long ×1 (10980 s), off_but_falling ×1 (140 s) | – | – |
| spoof-offset-sub | attack | temperature_spoofing substitute variant=offset; offset_c=-3.0 | off_but_falling ×1 (30 s) | defrost_like_rise_unreported ×1 | – |
| baseline-001 | baseline (Part 1) | ambient 22.0 C, start 6.0 C | – | – | – |
| baseline-002 | baseline (Part 1) | ambient 25.0 C, start 8.0 C | – | – | – |
| baseline-003 | baseline (Part 1) | ambient 20.0 C, start 5.0 C | – | – | – |
