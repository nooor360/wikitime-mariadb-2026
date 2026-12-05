# System-time partitioning: history-depth scaling experiment

## Environment and protocol

- MariaDB: `11.8.10-MariaDB-ubu2404`; Python: `3.13.7`.
- Client: `macOS-26.6.2-arm64-arm-64bit-Mach-O`; port 3308; InnoDB buffer pool: 128 MiB.
- Recorded on December 5, 2026 UTC. Synthetic records; pinned source counts remained 6 articles and 72 revisions.
- Three configurations: ordinary InnoDB, unpartitioned system-versioned, and system-versioned with separate CURRENT/HISTORY partitions.
- 10,000 current rows and 256-byte ASCII payloads; 1, 4, 10, 19 and 30 committed full-table update rounds.
- Three independent trial builds per scale and configuration; 20 timed samples and three warm-ups for each of 12 query cases per trial. Client round-trip included. Configuration and query order shuffled with seed 20261203.
- All 15 trial assertions passed; 3,600 timed reads, 540 warm-up reads, and 576 committed update timings.
- Summaries below are medians of the three trial medians (or trial p95s where stated), not pooled samples. Ranges are descriptive, not confidence intervals. Storage is allocated data/index metadata, not disk-image size.

## Current aggregate scans

| Total versions | Ordinary ms | Unpartitioned ms | Partitioned ms | Speedup | Unpartitioned trial range ms | Partitioned trial range ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20,000 | 1.231 | 2.233 | 1.252 | 1.78x | 2.205–2.459 | 1.230–1.312 |
| 50,000 | 1.320 | 5.296 | 1.349 | 3.93x | 4.831–5.904 | 1.230–1.413 |
| 110,000 | 1.455 | 11.354 | 1.439 | 7.89x | 10.993–19.048 | 1.389–1.446 |
| 200,000 | 5.291 | 43.954 | 4.679 | 9.39x | 43.273–53.126 | 4.204–5.152 |
| 310,000 | 5.231 | 79.697 | 5.188 | 15.36x | 72.982–102.116 | 4.275–5.258 |

![Current scan and update scaling](../docs/figures/partition-crossover-current.svg)

## Update and storage trade-offs

| Versions | Ordinary update ms | Unpartitioned update ms | Partitioned update ms | Ordinary MiB | Unpartitioned MiB | Partitioned MiB | Partitioned minus unpartitioned MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20,000 | 6.864 | 22.671 | 34.138 | 3.516 | 7.516 | 7.031 | -0.484 |
| 50,000 | 7.167 | 28.451 | 24.469 | 3.516 | 24.547 | 21.062 | -3.484 |
| 110,000 | 6.915 | 30.328 | 28.726 | 3.516 | 53.594 | 54.094 | 0.500 |
| 200,000 | 7.714 | 62.227 | 46.689 | 3.516 | 99.641 | 100.156 | 0.516 |
| 310,000 | 9.414 | 104.856 | 91.067 | 3.516 | 145.766 | 131.281 | -14.484 |

## Historical and indexed query behaviour

![Historical and storage scaling](../docs/figures/partition-crossover-history.svg)

Each cell below is the median of trial medians / median of trial p95s, in ms.

### Current scan

| Versions | Ordinary InnoDB | Unpartitioned | Partitioned |
| ---: | ---: | ---: | ---: |
| 20,000 | 1.231 / 1.347 | 2.233 / 2.357 | 1.252 / 1.421 |
| 50,000 | 1.320 / 1.552 | 5.296 / 5.778 | 1.349 / 1.533 |
| 110,000 | 1.455 / 3.237 | 11.354 / 18.046 | 1.439 / 1.746 |
| 200,000 | 5.291 / 5.638 | 43.954 / 69.407 | 4.679 / 5.544 |
| 310,000 | 5.231 / 5.612 | 79.697 / 111.867 | 5.188 / 5.569 |

### Current point

| Versions | Ordinary InnoDB | Unpartitioned | Partitioned |
| ---: | ---: | ---: | ---: |
| 20,000 | 0.313 / 0.378 | 0.322 / 0.401 | 0.319 / 0.402 |
| 50,000 | 0.358 / 0.417 | 0.355 / 0.425 | 0.342 / 0.450 |
| 110,000 | 0.398 / 0.497 | 0.375 / 0.526 | 0.384 / 0.499 |
| 200,000 | 0.445 / 0.537 | 0.454 / 0.601 | 0.401 / 0.559 |
| 310,000 | 0.439 / 0.552 | 0.493 / 0.577 | 0.411 / 0.553 |

### History scan

| Versions | Unpartitioned | Partitioned |
| ---: | ---: | ---: |
| 20,000 | 2.248 / 2.359 | 2.239 / 2.265 |
| 50,000 | 5.640 / 6.496 | 5.672 / 6.257 |
| 110,000 | 13.293 / 22.095 | 13.380 / 14.952 |
| 200,000 | 66.646 / 76.850 | 69.858 / 79.370 |
| 310,000 | 108.917 / 117.077 | 107.784 / 109.965 |

### History point

| Versions | Unpartitioned | Partitioned |
| ---: | ---: | ---: |
| 20,000 | 0.336 / 0.405 | 0.344 / 0.417 |
| 50,000 | 0.395 / 0.487 | 0.400 / 0.515 |
| 110,000 | 0.414 / 0.514 | 0.484 / 0.620 |
| 200,000 | 0.562 / 0.833 | 0.636 / 0.835 |
| 310,000 | 0.627 / 0.908 | 0.692 / 0.880 |

### Initial asof scan

| Versions | Unpartitioned | Partitioned |
| ---: | ---: | ---: |
| 20,000 | 3.021 / 3.129 | 2.930 / 3.118 |
| 50,000 | 7.081 / 7.474 | 6.942 / 7.565 |
| 110,000 | 15.098 / 15.900 | 15.437 / 27.432 |
| 200,000 | 70.324 / 76.670 | 74.250 / 81.327 |
| 310,000 | 102.159 / 121.588 | 111.890 / 115.570 |

## Execution plans

All 15 partitioned current-scan plans selected only `p_current`; every full-history scan selected both `p_current` and `p_history`. The following are optimizer estimated rows, not observed row visits.

| Versions | Unpartitioned estimated rows (median) | Partitioned estimated rows (median) |
| ---: | ---: | ---: |
| 20,000 | 19,767 | 9,850 |
| 50,000 | 49,290 | 9,850 |
| 110,000 | 104,742 | 9,850 |
| 200,000 | 195,039 | 9,850 |
| 310,000 | 287,801 | 9,850 |

## Interpretation and limitations

- Current aggregate scans benefited at every measured scale (1.78x to 15.36x). The smallest tested scale already shows an advantage: an exact crossover is not identified. No zero-history or sub-20,000-version fixed-current baseline was measured.
- At 20,000 versions partitioned updates were slower, while their median was lower at the other four depths. At 310,000 versions one trial had a slower partitioned update median than unpartitioned. These are whole-build summaries across update rounds, not marginal costs at the final depth.
- Full-history and initial-state AS OF scans do not consistently improve. At 310,000 versions initial AS OF is slower with partitioning. Current point lookups show much smaller differences than aggregate scans.
- Storage differences are not monotonic: partitioning sometimes costs additional allocated pages and sometimes uses fewer. Metadata estimates are not exact physical disk occupancy; page allocation and statistics can vary.
- Both ordinary and partitioned current scan latency rises at the two largest depths even though their current row counts are fixed. Shared buffer/cache pressure is a plausible explanation (128 MiB buffer pool), not an isolated causal finding. Sequential scale order, shared resources and only three trials limit inference.
- As a deliberately simplified example at 20,000 versions, the median extra partitioned full-table update cost is about 11.47 ms and the median current-scan saving is about 0.98 ms. Dividing gives roughly 12 current scans per full-table update to offset the measured extra update latency, ignoring all other operations and storage. This is an illustrative cost model, not an experimentally observed mixed-workload break-even.
- A workload-wide break-even depends on query mix, update frequency, storage budget and the value of historical access. No universal crossover or throughput claim follows from these data. This is CURRENT/HISTORY partitioning, not yearly partitioning or real Wikipedia-scale history.

## Reproduction

Use the disposable secondary database with scratch-table privileges and the pinned fixture. Run from the repository root with the virtual environment active. Keep enough free host and Docker space. The following is a POSIX shell example:

```bash
for rounds in 1 4 10 19 30; do
  WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py \
    --rows 10000 --rounds "$rounds" --trials 3 \
    --repeats 20 --warmups 3 || break
done
```

New runs use distinct timestamped filenames. The report generator deliberately reads the five original evidence files below; it will not silently substitute reruns. Regenerate the published report and figures with `python scripts/report_partition_crossover.py`.

## Raw evidence

- [temporal_benchmark_20261205T010523Z_b28506.json](temporal_benchmark_20261205T010523Z_b28506.json)
- [temporal_benchmark_20261205T010539Z_72f303.json](temporal_benchmark_20261205T010539Z_72f303.json)
- [temporal_benchmark_20261205T010549Z_e53a9c.json](temporal_benchmark_20261205T010549Z_e53a9c.json)
- [temporal_benchmark_20261205T010623Z_1b9994.json](temporal_benchmark_20261205T010623Z_1b9994.json)
- [temporal_benchmark_20261205T010727Z_9efa44.json](temporal_benchmark_20261205T010727Z_9efa44.json)
