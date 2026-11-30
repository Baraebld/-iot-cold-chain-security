# Baseline statistics (development runs: baseline-001, baseline-002, baseline-003)

Generated 2026-11-30T00:16:52.664Z from `datasets/processed/baseline_stats.json`. SIMULATED data, received at the Pi.

| quantity | n | mean | std | min | median | p5–p95 | max |
|---|---:|---:|---:|---:|---:|---:|---:|
| compressor ON, normal cycle [min] | 276 | 15.1 | 1.3 | 11.7 | 14.8 | 13.3–17.7 | 18.8 |
| compressor ON, post-defrost recovery [min] | 30 | 32.1 | 4.3 | 23.5 | 31.4 | 25.9–40.8 | 42.3 |
| compressor ON, ended by a defrost start [min] | 8 | 6.9 | 3.9 | 3.0 | 5.3 | 3.0–12.1 | 12.2 |
| compressor OFF, normal cycle [min] | 285 | 28.5 | 3.2 | 21.0 | 29.5 | 22.6–32.2 | 33.5 |
| compressor OFF, containing defrost [min] | 30 | 33.5 | 10.9 | 20.0 | 33.1 | 20.0–49.1 | 51.0 |
| switches per sim-hour | 237 | 2.64 | 0.55 | 1.00 | 3.00 | 2.00–3.00 | 4.00 |
| duty cycle per sim-hour [%] | 237 | 36.3 | 11.2 | 22.2 | 33.3 | 23.6–55.9 | 66.7 |
| defrost duration [min] | 30 | 20.0 | 0.0 | 20.0 | 20.0 | 20.0–20.0 | 20.0 |
| interval between defrost starts [h] | 27 | 8.00 | 0.01 | 7.96 | 8.00 | 7.99–8.00 | 8.02 |
| temperature rise during defrost [K] | 30 | 2.77 | 0.18 | 2.46 | 2.74 | 2.51–3.06 | 3.13 |
| daily energy, excl. start-up day [kWh] | 7 | 1.269 | 0.092 | 1.230 | 1.235 | 1.231–1.406 | 1.478 |
| temperature, steady state [°C] | 85989 | 4.12 | 0.74 | 2.70 | 4.06 | 3.16–5.44 | 7.83 |
| temperature, steady, no defrost [°C] | 82389 | 4.06 | 0.66 | 2.70 | 4.02 | 3.16–4.93 | 7.83 |
| dT/dt (10 min) compressor ON [K/h] | 12451 | -7.2 | 1.0 | -10.6 | -7.2 | -8.8–-5.5 | -3.0 |
| dT/dt (10 min) compressor OFF [K/h] | 32849 | 3.8 | 0.9 | 0.1 | 3.7 | 2.2–5.4 | 7.8 |
| dT/dt (10 min) defrost [K/h] | 1800 | 8.5 | 0.9 | 5.8 | 8.5 | 6.9–10.0 | 12.6 |
| sensor noise, measured − true [°C] (ground truth) | 86400 | -0.000 | 0.100 | -0.410 | -0.000 | -0.165–0.165 | 0.454 |

Power levels: 5 W (59.3 % of time; comp 0 defrost 0), 105 W (36.5 % of time; comp 1 defrost 0), 305 W (4.2 % of time; comp 0 defrost 1). Mean power 54.0 W. Overall steady-state duty cycle 38.4 %.
