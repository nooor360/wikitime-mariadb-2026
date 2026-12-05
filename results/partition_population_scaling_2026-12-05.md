# System-time partitioning: current population scaling

## Environment and protocol

- MariaDB `11.8.10-MariaDB-ubu2404`; Python `3.13.7`; port 3308.
- Client `macOS-26.6.2-arm64-arm-64bit-Mach-O`; InnoDB buffer pool 128 MiB.
- Recorded December 5, 2026 UTC. Synthetic 256-byte ASCII payloads; the pinned source counts remained six articles and 72 revisions.
- Ordinary InnoDB, unpartitioned system versioning and CURRENT/HISTORY partitioned system versioning. Four committed full-table updates per build; current population varies from 1,000 to 100,000.
- Three trial builds per scale and model, 12 query cases per trial, 20 timed samples and three warm-ups per case. Configuration and query orders are shuffled using seed 20261203; population sizes run in ascending order.
- 15 trial records, 45 model builds, 3,600 measured reads, 540 configured warm-up reads and 180 committed update measurements. Client round-trip is included.
- Each query is checked against its expected result. The offline generator validates recorded checks, counts, raw sample summaries and execution-plan coverage; it does not rerun MariaDB.
- Reported medians and p95s are medians of the respective trial summaries, not pooled percentiles. Trial ranges are descriptive, not confidence intervals.

## Current aggregate scans

| Current rows | Total versions per versioned table | Ordinary ms | Unpartitioned ms | Partitioned ms | Unpartitioned / partitioned | Unpartitioned trial range ms | Partitioned trial range ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 5,000 | 0.346 | 0.745 | 0.381 | 1.95x | 0.664–0.759 | 0.340–0.427 |
| 5,000 | 25,000 | 0.795 | 2.745 | 0.803 | 3.42x | 2.503–3.084 | 0.742–0.890 |
| 10,000 | 50,000 | 1.340 | 5.072 | 1.316 | 3.85x | 4.953–5.246 | 1.302–1.380 |
| 50,000 | 250,000 | 12.089 | 56.913 | 11.943 | 4.77x | 51.123–61.822 | 11.840–12.218 |
| 100,000 | 500,000 | 21.250 | 115.760 | 21.419 | 5.40x | 106.494–120.342 | 21.048–21.716 |

![Current scans and updates](../docs/figures/partition-population-current.svg)

## Updates and allocated storage

| Current rows | Ordinary update ms | Unpartitioned update ms | Partitioned update ms | Ordinary MiB | Unpartitioned MiB | Partitioned MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 1.368 | 4.181 | 6.649 | 0.328 | 2.516 | 2.859 |
| 5,000 | 3.787 | 14.842 | 13.261 | 1.516 | 12.516 | 12.031 |
| 10,000 | 6.758 | 28.019 | 25.350 | 3.516 | 24.547 | 21.062 |
| 50,000 | 41.048 | 193.225 | 166.898 | 15.516 | 111.688 | 97.234 |
| 100,000 | 79.094 | 523.220 | 423.395 | 29.562 | 218.859 | 189.406 |

![Historical scans and storage](../docs/figures/partition-population-history.svg)

Storage is the sum of `DATA_LENGTH` and `INDEX_LENGTH` estimates after ANALYZE, not physical disk usage. Update times summarize all four rounds, not the marginal cost of the final round.

## Query latency by operation

Cells: median of trial medians / median of trial p95s (ms).

### Current scan

| Current rows | Ordinary InnoDB | Unpartitioned | Partitioned |
| ---: | ---: | ---: | ---: |
| 1,000 | 0.346 / 0.441 | 0.745 / 0.801 | 0.381 / 0.444 |
| 5,000 | 0.795 / 1.062 | 2.745 / 3.568 | 0.803 / 1.137 |
| 10,000 | 1.340 / 1.519 | 5.072 / 5.946 | 1.316 / 1.465 |
| 50,000 | 12.089 / 13.115 | 56.913 / 62.362 | 11.943 / 13.230 |
| 100,000 | 21.250 / 23.649 | 115.760 / 126.402 | 21.419 / 22.851 |

### Current point

| Current rows | Ordinary InnoDB | Unpartitioned | Partitioned |
| ---: | ---: | ---: | ---: |
| 1,000 | 0.250 / 0.334 | 0.266 / 0.351 | 0.260 / 0.343 |
| 5,000 | 0.317 / 0.466 | 0.320 / 0.572 | 0.320 / 0.488 |
| 10,000 | 0.323 / 0.407 | 0.321 / 0.425 | 0.325 / 0.413 |
| 50,000 | 0.434 / 0.541 | 0.432 / 0.506 | 0.433 / 0.557 |
| 100,000 | 0.497 / 0.626 | 0.457 / 0.613 | 0.497 / 0.593 |

### History scan

| Current rows | Unpartitioned | Partitioned |
| ---: | ---: | ---: |
| 1,000 | 0.785 / 0.849 | 0.798 / 0.894 |
| 5,000 | 2.849 / 3.750 | 2.846 / 3.534 |
| 10,000 | 5.581 / 6.132 | 5.712 / 6.311 |
| 50,000 | 57.452 / 64.025 | 55.834 / 59.392 |
| 100,000 | 119.546 / 129.972 | 101.887 / 105.211 |

### History point

| Current rows | Unpartitioned | Partitioned |
| ---: | ---: | ---: |
| 1,000 | 0.280 / 0.387 | 0.285 / 0.379 |
| 5,000 | 0.333 / 0.428 | 0.327 / 0.488 |
| 10,000 | 0.371 / 0.498 | 0.355 / 0.478 |
| 50,000 | 0.470 / 0.573 | 0.534 / 0.655 |
| 100,000 | 0.537 / 0.692 | 0.547 / 0.712 |

### Initial asof scan

| Current rows | Unpartitioned | Partitioned |
| ---: | ---: | ---: |
| 1,000 | 0.912 / 0.987 | 0.941 / 0.998 |
| 5,000 | 3.601 / 4.622 | 3.550 / 4.167 |
| 10,000 | 6.840 / 7.719 | 7.100 / 7.995 |
| 50,000 | 66.206 / 69.080 | 62.236 / 65.826 |
| 100,000 | 132.688 / 141.328 | 114.076 / 119.207 |

## Optimizer plans

All 15 partitioned current-scan plans selected `p_current` only. Full-history scans selected both partitions. The following estimated row counts are not measured row visits.

| Current rows | Unpartitioned estimated rows (median) | Partitioned estimated rows (median) |
| ---: | ---: | ---: |
| 1,000 | 4,836 | 1,000 |
| 5,000 | 24,422 | 4,950 |
| 10,000 | 47,711 | 9,850 |
| 50,000 | 238,832 | 49,050 |
| 100,000 | 459,821 | 98,100 |

## Interpretation and limitations

- At 100,000 current rows (500,000 total versions per versioned table), current aggregate scans fell from 115.760 to 21.419 ms with partitioning (5.40x, 81.5% lower). Ordinary InnoDB took 21.250 ms, but retains no historical versions.
- Current scan speedup increased across the five observed populations; current indexed point queries remained sub-millisecond in all trial medians. These are aggregate scans, not bulk content transfer measurements.
- At the largest scale, partitioned update median was 423.395 ms versus 523.220 ms unpartitioned and 79.094 ms ordinary. At 1,000 rows partitioned updates instead cost more than unpartitioned. No universal crossover is established.
- At 100,000 rows, full-history scan medians were 119.546 and 101.887 ms. Initial AS OF scans also improved at that scale, but partitioning does not consistently improve these queries at smaller scales. History point lookups did not show a consistent benefit.
- The largest allocated storage estimates were 29.562, 218.859 and 189.406 MiB respectively. Partitioned allocation exceeds unpartitioned at 1,000 rows but is lower at larger tested sizes. This is not a guarantee of physical disk savings.
- Current population and total history grow together at a fixed four-to-one historical/current ratio. The separate [history-depth experiment](partition_crossover_2026-12-05.md) varies the ratio at a fixed population. These are complementary one-dimensional sweeps, not a full factorial design.
- The largest versioned allocation estimates exceed the configured 128 MiB buffer pool. Cache effects are plausible but not isolated; population order, shared resources and only three trials limit causal and statistical inference. No controlled cold-cache or concurrent workload is measured.
- Synthetic rows and CURRENT/HISTORY partitions are distinct from the real Wikipedia metadata yearly-partition experiment. The production bitemporal schema is unchanged.

## Reproduction

Use the disposable secondary database with scratch-table privileges, the pinned fixture and adequate free storage. Run from the repository root with its virtual environment active.

```bash
for rows in 1000 5000 10000 50000 100000; do
  WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py \
    --rows "$rows" --rounds 4 --trials 3 \
    --repeats 20 --warmups 3 || break
done
```

New runs create distinct timestamped files. The generator reads the five original files below, not repeat runs. Regenerate the archived report and figures with `python scripts/report_population_scaling.py`.

## Raw evidence

- [temporal_benchmark_20261205T174657Z_1994d2.json](temporal_benchmark_20261205T174657Z_1994d2.json): SHA-256 `637714eb4ef36c2d4eca4e1d58e7bca81ce63140310f9cff08836b21621410de`.
- [temporal_benchmark_20261205T174700Z_814271.json](temporal_benchmark_20261205T174700Z_814271.json): SHA-256 `da17bc63fbe7a29ebaa0ac49291eae94eb46f31b2f496f20ad53b5e16907d7ba`.
- [temporal_benchmark_20261205T174704Z_2ffb50.json](temporal_benchmark_20261205T174704Z_2ffb50.json): SHA-256 `9e7ee8fe0ea5a1866761801a3659c503e22bd5c878be29394fd923e95be0e935`.
- [temporal_benchmark_20261205T174737Z_0d31f1.json](temporal_benchmark_20261205T174737Z_0d31f1.json): SHA-256 `2488b964a59a312da842d57dca8e2f139617f8c15f0274470b1bff04b352f14d`.
- [temporal_benchmark_20261205T174845Z_f8f1fb.json](temporal_benchmark_20261205T174845Z_f8f1fb.json): SHA-256 `f952b1c4bb6183a3eab52ed881d466d0281d278750654bc9de983deaa0f7fde8`.
