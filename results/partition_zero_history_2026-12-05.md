# Supplement: partitioning with zero accumulated history

This later experiment extends the [original five-scale report](partition_crossover_2026-12-05.md), which remains reproducible from its original five JSON files.

## Protocol

- Recorded UTC: `20261205T011654Z`; MariaDB `11.8.10-MariaDB-ubu2404`; Python `3.13.7`.
- Client `macOS-26.6.2-arm64-arm-64bit-Mach-O`; port 3308; buffer pool 128 MiB.
- 10,000 current rows, 256-byte payload, zero update rounds, three trial builds per configuration.
- 720 measured reads and 108 configured warm-up reads; no committed update samples.
- Both versioned tables had exactly 10,000 total versions and no historical rows. The pinned source counts remained 6 articles and 72 revisions.

## Baseline results

Query cells show median of trial medians / median of trial p95s (ms). Storage is data/index allocation metadata, not physical disk usage.

| Measurement | Ordinary | Unpartitioned | Partitioned |
| --- | ---: | ---: | ---: |
| current scan | 1.333 / 1.427 | 1.520 / 1.666 | 1.354 / 1.461 |
| current point | 0.315 / 0.359 | 0.289 / 0.370 | 0.303 / 0.367 |
| history scan | N/A | 1.291 / 1.436 | 1.342 / 1.425 |
| history point | N/A | 0.306 / 0.389 | 0.301 / 0.367 |
| initial asof scan | N/A | 1.908 / 2.140 | 1.957 / 2.083 |
| Allocated MiB | 3.516 | 3.516 | 3.531 |

| Trial | Unpartitioned current scan (ms) | Partitioned current scan (ms) |
| ---: | ---: | ---: |
| 1 | 1.432 | 1.263 |
| 2 | 1.550 | 1.388 |
| 3 | 1.520 | 1.354 |

## Combined six-scale summary

| Total versions | Ordinary (ms) | Unpartitioned (ms) | Partitioned (ms) | Speedup |
| ---: | ---: | ---: | ---: | ---: |
| 10,000 | 1.333 | 1.520 | 1.354 | 1.12x |
| 20,000 | 1.231 | 2.233 | 1.252 | 1.78x |
| 50,000 | 1.320 | 5.296 | 1.349 | 3.93x |
| 110,000 | 1.455 | 11.354 | 1.439 | 7.89x |
| 200,000 | 5.291 | 43.954 | 4.679 | 9.39x |
| 310,000 | 5.231 | 79.697 | 5.188 | 15.36x |

## Interpretation

- With zero history, partitioning reduced median current scan latency by 10.9% (0.165 ms; 1.12x), with 16 KiB additional estimated allocation. The partitioned scan was faster in each of the three paired trials.
- All three current scan plans selected only p_current; full-history scans selected both partitions. The unpartitioned current scan also includes a system-time visibility predicate in its plan. This is a plausible contributor to the baseline difference, not a separately isolated cause.
- No current-scan latency crossover was observed across the six sampled depths. A small benefit was already observed at zero history. This does not establish a universal crossover or a workload-wide economic break-even.
- The baseline was run separately after the five-scale experiment, not randomized jointly with it. Three trials are descriptive evidence, not a significance test. Other query types did not consistently benefit.
- Zero rounds means update timing is not applicable, not zero latency. The original report remains the source for update and workload trade-offs.

## Reproduction

Run with the patched benchmark on the secondary database, with the virtual environment active:

```bash
WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py --rows 10000 --rounds 0 --trials 3 --repeats 20 --warmups 3
```

The benchmark writes a new timestamped JSON file. This report generator intentionally uses the preserved baseline and five earlier files, not a silently substituted rerun.

```bash
python scripts/report_zero_history.py
```

- [Raw baseline evidence](temporal_benchmark_20261205T011654Z_d28d8a.json)
- [Original five-scale report](partition_crossover_2026-12-05.md)
- [Report generator](../scripts/report_zero_history.py)
