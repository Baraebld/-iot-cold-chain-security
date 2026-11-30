# Baseline data-quality report (Task 1.3)

Generated 2026-11-30T00:16:51.375Z by `pc/analysis/quality_check.py`. All data is **SIMULATED** (normal operation, no attacks). Received = what the Pi ingestion stored. Ground truth = `ground_truth.csv`.

## Summary

| run | split | sim h | published | received | missing seq | dup seq | invalid rx | impossible values | ≠ ground truth | latency p50 / p99 / max [ms]* | result |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| baseline-001 | development | 24 | 25920 | 25920 | 0 | 0 | 0 | 0 | 0 | -3.6 / 296.3 / 503.4 | **PASS** |
| baseline-002 | development | 48 | 51840 | 51840 | 0 | 0 | 0 | 0 | 0 | -4.0 / 296.0 / 567.0 | **PASS** |
| baseline-003 | development | 168 | 181440 | 181440 | 0 | 0 | 0 | 0 | 0 | -3.3 / 299.7 / 583.7 | **PASS** |
| baseline-004 | evaluation | 48 | 51840 | 51840 | 0 | 0 | 0 | 0 | 0 | -3.6 / 269.4 / 608.4 | **PASS** |
| baseline-005 | evaluation | 24 | 25920 | 25920 | 0 | 0 | 0 | 0 | 0 | -4.3 / 292.6 / 458.7 | **PASS** |

\* publish→receive latency corrected for the measured Pi−PC clock offset (see below). 'impossible values' counts every value-rule violation, including power inconsistent with the reported states.

## baseline-001 (development)

Seed 1001, 24 sim-h, speedup 1000, 8640 ground-truth steps. Broker acks 25920, unacked 0. Reporter `identity`, attack `None`, data origin `simulated`.

Clock offset Pi − PC: -893.4 ms (drift over run -1.6 ms, uncertainty ±4.7 ms). The PC clock is ahead, so the raw latency (Pi receive − PC timestamp) is negative.

| check | primary | controller | energy |
|---|---:|---:|---:|
| published / received | 8640 / 8640 | 8640 / 8640 | 8640 / 8640 |
| sequence range | 1..8640 | 1..8640 | 1..8640 |
| missing / duplicate / out-of-order | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| timestamp decreasing / sim_time ≠ seq·dt | 0 / 0 | 0 / 0 | 0 / 0 |
| publish interval mean / median (expected) [ms] | 10.00 / 12.00 (10.00) | 10.00 / 12.00 (10.00) | 10.00 / 12.00 (10.00) |
| latency raw p50 [ms] | -897.0 | -897.0 | -897.0 |
| latency corrected p50 / p95 / p99 / max [ms] | -3.6 / 142.4 / 294.4 / 502.4 | -3.6 / 145.4 / 295.4 / 503.4 | -3.6 / 149.4 / 300.4 / 503.4 |
| value-rule violations | 0 | 0 | 0 |
| mismatches vs ground truth | 0 | 0 | 0 |

Reported temperature = round(measured, 3) for every step; reported − true: mean +0.0015 °C, std 0.1002 °C (configured noise σ 0.1 °C), max |·| 0.376 °C. Compressor, defrost, power and energy are identical to ground truth (mismatches: 0).

**Issues:** none.

## baseline-002 (development)

Seed 1002, 48 sim-h, speedup 1000, 17280 ground-truth steps. Broker acks 51840, unacked 0. Reporter `identity`, attack `None`, data origin `simulated`.

Clock offset Pi − PC: -896.0 ms (drift over run -3.3 ms, uncertainty ±5.0 ms). The PC clock is ahead, so the raw latency (Pi receive − PC timestamp) is negative.

| check | primary | controller | energy |
|---|---:|---:|---:|
| published / received | 17280 / 17280 | 17280 / 17280 | 17280 / 17280 |
| sequence range | 1..17280 | 1..17280 | 1..17280 |
| missing / duplicate / out-of-order | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| timestamp decreasing / sim_time ≠ seq·dt | 0 / 0 | 0 / 0 | 0 / 0 |
| publish interval mean / median (expected) [ms] | 10.00 / 12.00 (10.00) | 10.00 / 12.00 (10.00) | 10.00 / 12.00 (10.00) |
| latency raw p50 [ms] | -900.0 | -900.0 | -899.0 |
| latency corrected p50 / p95 / p99 / max [ms] | -4.0 / 131.0 / 293.0 / 565.0 | -4.0 / 137.0 / 296.2 / 567.0 | -3.0 / 140.0 / 301.2 / 567.0 |
| value-rule violations | 0 | 0 | 0 |
| mismatches vs ground truth | 0 | 0 | 0 |

Reported temperature = round(measured, 3) for every step; reported − true: mean -0.0003 °C, std 0.0994 °C (configured noise σ 0.1 °C), max |·| 0.381 °C. Compressor, defrost, power and energy are identical to ground truth (mismatches: 0).

**Issues:** none.

## baseline-003 (development)

Seed 1003, 168 sim-h, speedup 1000, 60480 ground-truth steps. Broker acks 181440, unacked 0. Reporter `identity`, attack `None`, data origin `simulated`.

Clock offset Pi − PC: -903.7 ms (drift over run -12.1 ms, uncertainty ±5.0 ms). The PC clock is ahead, so the raw latency (Pi receive − PC timestamp) is negative.

| check | primary | controller | energy |
|---|---:|---:|---:|
| published / received | 60480 / 60480 | 60480 / 60480 | 60480 / 60480 |
| sequence range | 1..60480 | 1..60480 | 1..60480 |
| missing / duplicate / out-of-order | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| timestamp decreasing / sim_time ≠ seq·dt | 0 / 0 | 0 / 0 | 0 / 0 |
| publish interval mean / median (expected) [ms] | 10.00 / 12.00 (10.00) | 10.00 / 12.00 (10.00) | 10.00 / 12.00 (10.00) |
| latency raw p50 [ms] | -907.0 | -907.0 | -906.0 |
| latency corrected p50 / p95 / p99 / max [ms] | -3.3 / 132.7 / 295.7 / 569.7 | -3.3 / 136.7 / 299.7 / 570.7 | -2.3 / 140.7 / 302.7 / 583.7 |
| value-rule violations | 0 | 0 | 0 |
| mismatches vs ground truth | 0 | 0 | 0 |

Reported temperature = round(measured, 3) for every step; reported − true: mean -0.0004 °C, std 0.1003 °C (configured noise σ 0.1 °C), max |·| 0.454 °C. Compressor, defrost, power and energy are identical to ground truth (mismatches: 0).

**Issues:** none.

## baseline-004 (evaluation)

Seed 2001, 48 sim-h, speedup 1000, 17280 ground-truth steps. Broker acks 51840, unacked 0. Reporter `identity`, attack `None`, data origin `simulated`.

Clock offset Pi − PC: -911.4 ms (drift over run -2.8 ms, uncertainty ±4.8 ms). The PC clock is ahead, so the raw latency (Pi receive − PC timestamp) is negative.

| check | primary | controller | energy |
|---|---:|---:|---:|
| published / received | 17280 / 17280 | 17280 / 17280 | 17280 / 17280 |
| sequence range | 1..17280 | 1..17280 | 1..17280 |
| missing / duplicate / out-of-order | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| timestamp decreasing / sim_time ≠ seq·dt | 0 / 0 | 0 / 0 | 0 / 0 |
| publish interval mean / median (expected) [ms] | 10.00 / 12.00 (10.00) | 10.00 / 12.00 (10.00) | 10.00 / 12.00 (10.00) |
| latency raw p50 [ms] | -915.0 | -915.0 | -915.0 |
| latency corrected p50 / p95 / p99 / max [ms] | -3.6 / 134.4 / 266.4 / 594.4 | -3.6 / 138.4 / 269.4 / 595.4 | -3.6 / 141.4 / 271.4 / 608.4 |
| value-rule violations | 0 | 0 | 0 |
| mismatches vs ground truth | 0 | 0 | 0 |

Reported temperature = round(measured, 3) for every step; reported − true: mean -0.0016 °C, std 0.1004 °C (configured noise σ 0.1 °C), max |·| 0.484 °C. Compressor, defrost, power and energy are identical to ground truth (mismatches: 0).

**Issues:** none.

## baseline-005 (evaluation)

Seed 2002, 24 sim-h, speedup 1000, 8640 ground-truth steps. Broker acks 25920, unacked 0. Reporter `identity`, attack `None`, data origin `simulated`.

Clock offset Pi − PC: -913.7 ms (drift over run -1.3 ms, uncertainty ±5.0 ms). The PC clock is ahead, so the raw latency (Pi receive − PC timestamp) is negative.

| check | primary | controller | energy |
|---|---:|---:|---:|
| published / received | 8640 / 8640 | 8640 / 8640 | 8640 / 8640 |
| sequence range | 1..8640 | 1..8640 | 1..8640 |
| missing / duplicate / out-of-order | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| timestamp decreasing / sim_time ≠ seq·dt | 0 / 0 | 0 / 0 | 0 / 0 |
| publish interval mean / median (expected) [ms] | 10.00 / 13.00 (10.00) | 10.00 / 13.00 (10.00) | 10.00 / 13.00 (10.00) |
| latency raw p50 [ms] | -918.0 | -918.0 | -917.0 |
| latency corrected p50 / p95 / p99 / max [ms] | -4.3 / 130.7 / 289.7 / 457.7 | -4.3 / 131.7 / 291.4 / 458.7 | -3.3 / 138.7 / 295.4 / 458.7 |
| value-rule violations | 0 | 0 | 0 |
| mismatches vs ground truth | 0 | 0 | 0 |

Reported temperature = round(measured, 3) for every step; reported − true: mean +0.0004 °C, std 0.1001 °C (configured noise σ 0.1 °C), max |·| 0.393 °C. Compressor, defrost, power and energy are identical to ground truth (mismatches: 0).

**Issues:** none.

