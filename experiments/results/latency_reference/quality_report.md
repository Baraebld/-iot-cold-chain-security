# Baseline data-quality report (Task 1.3)

Generated 2026-11-30T00:16:51.746Z by `pc/analysis/quality_check.py`. All data is **SIMULATED** (normal operation, no attacks). Received = what the Pi ingestion stored. Ground truth = `ground_truth.csv`.

## Summary

| run | split | sim h | published | received | missing seq | dup seq | invalid rx | impossible values | ≠ ground truth | latency p50 / p99 / max [ms]* | result |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| latency-10x | – | 0.333333 | 360 | 360 | 0 | 0 | 0 | 0 | 0 | -1.7 / 3.3 / 43.3 | **PASS** |

\* publish→receive latency corrected for the measured Pi−PC clock offset (see below). 'impossible values' counts every value-rule violation, including power inconsistent with the reported states.

## latency-10x (no split)

Seed 1001, 0 sim-h, speedup 10, 120 ground-truth steps. Broker acks 360, unacked 0. Reporter `identity`, attack `None`, data origin `simulated`.

Clock offset Pi − PC: -917.3 ms (drift over run -2.1 ms, uncertainty ±4.8 ms). The PC clock is ahead, so the raw latency (Pi receive − PC timestamp) is negative.

| check | primary | controller | energy |
|---|---:|---:|---:|
| published / received | 120 / 120 | 120 / 120 | 120 / 120 |
| sequence range | 1..120 | 1..120 | 1..120 |
| missing / duplicate / out-of-order | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| timestamp decreasing / sim_time ≠ seq·dt | 0 / 0 | 0 / 0 | 0 / 0 |
| publish interval mean / median (expected) [ms] | 999.92 / 1002.00 (1000.00) | 999.92 / 1002.00 (1000.00) | 999.92 / 1002.00 (1000.00) |
| latency raw p50 [ms] | -921.0 | -919.0 | -918.0 |
| latency corrected p50 / p95 / p99 / max [ms] | -3.7 / -2.7 / -2.7 / -2.7 | -1.7 / 2.3 / 3.3 / 37.3 | -0.7 / 3.3 / 4.1 / 43.3 |
| value-rule violations | 0 | 0 | 0 |
| mismatches vs ground truth | 0 | 0 | 0 |

Reported temperature = round(measured, 3) for every step; reported − true: mean +0.0100 °C, std 0.0910 °C (configured noise σ 0.1 °C), max |·| 0.254 °C. Compressor, defrost, power and energy are identical to ground truth (mismatches: 0).

**Issues:** none.

