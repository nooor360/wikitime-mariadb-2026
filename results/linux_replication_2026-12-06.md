# Independent Linux replication of selected full-size workloads

## Provenance and scope

- [GitHub Actions run 47685632205](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47685632205), attempt 1, December 6, 2026; commit `427dddddac2f6484a6b7e0289989c8478a0ed1a3`.
- Eight successful jobs on disposable Ubuntu 24.04 x86-64 runners; Python 3.13.18, MariaDB 11.8.10, 128 MiB InnoDB buffer pool. Original measurements used a macOS ARM64 client and Docker.
- Same pinned inputs and selected full-size configurations; each timed workload has three trial builds per model. The concurrency workload has three repetitions of five schedules. The runner CPU models and environments differ by job; this is not a controlled OS or hardware comparison.
- The workflow bootstraps and runs the application suite, checks scratch cleanup and reruns the suite before uploading evidence. The offline verifier checks recorded parameters, counts, assertions and available raw statistics/plans; it does not rerun MariaDB.

## Temporal scaling: current and historical scans

Times are milliseconds, medians of trial medians. The three configurations vary history depth or current population; they are not a complete scaling sweep on Linux.

| Current rows | Versions per history-retaining table | Environment | Ordinary current | Unpartitioned current | Partitioned current | Current speedup | Unpartitioned history | Partitioned history |
| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 110,000 | Mac | 1.542 | 12.078 | 1.563 | 7.73x | 13.703 | 14.114 |
| 10,000 | 110,000 | Linux | 1.650 | 15.101 | 1.717 | 8.79x | 17.136 | 18.887 |
| 10,000 | 310,000 | Mac | 5.231 | 79.697 | 5.188 | 15.36x | 108.917 | 107.784 |
| 10,000 | 310,000 | Linux | 17.951 | 314.760 | 17.239 | 18.26x | 325.924 | 399.841 |
| 100,000 | 500,000 | Mac | 21.250 | 115.760 | 21.419 | 5.40x | 119.546 | 101.887 |
| 100,000 | 500,000 | Linux | 64.844 | 419.361 | 65.674 | 6.39x | 417.150 | 329.291 |

Current scans select `p_current` alone in every partitioned build; historical scans and initial `AS OF` scans select both partitions. The current-scan advantage recurs in all three configurations on both environments. Historical scans do not consistently improve. Larger Linux workloads are substantially slower in absolute terms, so these results do not isolate a platform effect.

### Between-build variability: current scan

Ranges are minimum and maximum of three build medians (ms), not confidence intervals.

| Workload | Environment | Unpartitioned range | Partitioned range |
| --- | --- | ---: | ---: |
| baseline | Mac | 11.486–17.960 | 1.500–1.639 |
| baseline | Linux | 14.823–15.871 | 1.641–1.720 |
| deep-history | Mac | 72.982–102.116 | 4.275–5.258 |
| deep-history | Linux | 259.294–343.893 | 16.815–17.259 |
| large-population | Mac | 106.494–120.342 | 21.048–21.716 |
| large-population | Linux | 411.868–424.365 | 64.522–66.992 |

## Historical timestamp models

All nine builds per environment verified source content and metadata. Replay uses measured import-time mappings, direct insertion uses historical system timestamps, and bitemporal lookup uses application validity.

| Model | Mac import (ms) | Linux import (ms) | Mac lookup (ms) | Linux lookup (ms) |
| --- | ---: | ---: | ---: | ---: |
| replay | 240.609 | 140.996 | 0.476 | 0.196 |
| direct | 135.977 | 105.586 | 0.480 | 0.191 |
| bitemporal | 137.499 | 114.920 | 0.490 | 0.194 |

Direct insertion and bitemporal import both beat per-revision replay in these builds. Their meanings are not interchangeable; the bitemporal model retains the two clocks independently.

## Yearly partitioning and actual execution plans

Both environments used 19,507 revision metadata records (not full text). Replay concentrated all 19,501 historical records in the import year; both direct models retained historical end dates across 26 years. Each environment captured 279 SELECT runtime plans.

| Model | Environment | Current rows read | Current pages accessed | Historical median rows read | Historical median pages accessed |
| --- | --- | ---: | ---: | ---: | ---: |
| replay_yearly | Mac | 6 | 1 | 1032.5 | 19.5 |
| replay_yearly | Linux | 6 | 1 | 1032.5 | 19.5 |
| direct_yearly | Mac | 6 | 1 | 1032.5 | 79 |
| direct_yearly | Linux | 6 | 1 | 1032.5 | 79 |
| direct_plain | Mac | 19507 | 96 | 1032.5 | 15.5 |
| direct_plain | Linux | 19507 | 96 | 1032.5 | 15.5 |

Current partition pruning reads six rows instead of 19,507 on both environments. Historical queries can traverse many partitions. Runtime row counters describe table access, and buffer-pool page accesses are not physical disk reads.

## Compression

| Model | Mac allocation (KiB) | Linux allocation (KiB) | Mac lookup (ms) | Linux lookup (ms) |
| --- | ---: | ---: | ---: | ---: |
| plain | 5,648 | 5,648 | 0.457 | 0.297 |
| native | 2,576 | 2,576 | 0.574 | 0.570 |
| explicit | 2,576 | 2,576 | 0.607 | 0.595 |

All content hashes and periods verified. Both compression approaches reduced estimated allocation by 54.39% in each environment, at the cost of higher median historical lookup latency. Allocation is engine metadata rather than a physical file-size measurement.

## Native versus explicit audit history

| Model | Environment | Update (ms) | Current scan (ms) | Full-history scan (ms) | Initial AS OF scan (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| ordinary | Mac | 6.731 | 0.882 | N/A | N/A |
| ordinary | Linux | 17.818 | 1.579 | N/A | N/A |
| manual | Mac | 24.471 | 0.966 | 7.662 | 5.360 |
| manual | Linux | 53.003 | 1.587 | 15.590 | 11.335 |
| trigger | Mac | 35.098 | 0.976 | 7.668 | 5.395 |
| trigger | Linux | 89.778 | 1.604 | 15.396 | 11.602 |
| native | Mac | 29.079 | 4.792 | 4.385 | 6.928 |
| native | Linux | 61.761 | 10.144 | 8.738 | 13.813 |

All twelve Linux builds passed rollback and deletion/restoration assertions; the nine history-retaining builds also retained the deletion gap. Native history preserved 60,000 versions per build. Both environments show the same update ranking (ordinary, manual, native, trigger); native full-history scans were faster than explicit history, but current scans were slower. Ordinary storage is a no-history reference, not an equivalent auditing model.

## Concurrent temporal integrity

Linux reproduced 3 overlapping cases out of three unguarded check-then-write schedules; none of twelve protected schedules overlapped. This agrees with the original local result. Both the native constraint and logical-key lock protocol passed the tested commit, rollback and sequential positive controls. It does not establish production throughput or safety for arbitrary writers.

## Limits and reproduction

The results support repeatability of selected correctness checks and qualitative trade-offs, not equality of latency distributions or a universal performance ranking. The jobs use different runner hardware, three builds per model, warm queries and distinct cache and scheduling conditions. Full-size replication covers these eight configurations, not every original scaling point or standalone experiment. The main application schema is unchanged.

Use the [manual workflow](../.github/workflows/research-replication.yml) on a fresh checkout to repeat the selected workload matrix. Download its eight artifacts. Archived evidence below preserves the original JSON and environment files; the SHA-256 values identify the files used for this report, rather than authenticating their external origin.

From the repository root, run `python scripts/verify_linux_replication.py` to validate the recorded evidence and check that this report reproduces. Use `--write` to regenerate the report deliberately.

| Workload | Raw JSON | Environment |
| --- | --- | --- |
| historical-models | [JSON](linux_replication/linux-historical-models-1/historical_models.json) | [Environment](linux_replication/linux-historical-models-1/environment.txt) |
| yearly-runtime-plans | [JSON](linux_replication/linux-yearly-runtime-plans-1/yearly_runtime_plans.json) | [Environment](linux_replication/linux-yearly-runtime-plans-1/environment.txt) |
| compression | [JSON](linux_replication/linux-compression-1/compression.json) | [Environment](linux_replication/linux-compression-1/environment.txt) |
| concurrent-integrity | [JSON](linux_replication/linux-concurrent-integrity-1/concurrent_integrity.json) | [Environment](linux_replication/linux-concurrent-integrity-1/environment.txt) |
| temporal-baseline | [JSON](linux_replication/linux-temporal-baseline-1/temporal_benchmark_20261206T183114Z_ba14a9.json) | [Environment](linux_replication/linux-temporal-baseline-1/environment.txt) |
| temporal-deep-history | [JSON](linux_replication/linux-temporal-deep-history-1/temporal_benchmark_20261206T183507Z_bd6f49.json) | [Environment](linux_replication/linux-temporal-deep-history-1/environment.txt) |
| temporal-large-population | [JSON](linux_replication/linux-temporal-large-population-1/temporal_benchmark_20261206T183407Z_79fee5.json) | [Environment](linux_replication/linux-temporal-large-population-1/environment.txt) |
| audit-history | [JSON](linux_replication/linux-audit-history-1/audit_history.json) | [Environment](linux_replication/linux-audit-history-1/environment.txt) |

### Evidence SHA-256

```text
ee54f931da547d6243a5b3fa8cac5fb323439d697e7c67b52b53c595b305171a  linux_replication/linux-historical-models-1/historical_models.json
6bec3920814d3f58bdc5292a353ff1b2d7ad9c77cd108e9df7b8dc3f3e97e707  linux_replication/linux-historical-models-1/environment.txt
9f2f647b3aeb5407158593c2cbeb0295c6ae6cd329bb35b274a5ca16f402a82a  linux_replication/linux-yearly-runtime-plans-1/yearly_runtime_plans.json
ea5f48a5b02c11a163a5636547bf6ff8c12c0c2858749fec331bc60da8bfe0a7  linux_replication/linux-yearly-runtime-plans-1/environment.txt
849f9dbcfdf64dded7ac10e9ef49677c958dd5e1c4d42e7d17d9a3e3f9615083  linux_replication/linux-compression-1/compression.json
884f1274ceec262c411148660574b9577d5ba69410f9de24879f02f2a04c622f  linux_replication/linux-compression-1/environment.txt
319a75358cc89ca93ff0dd4fe24c37244787421b6cc9e3000850531b23648fc4  linux_replication/linux-concurrent-integrity-1/concurrent_integrity.json
f517d207111de9c11d89585bc5e2d24ddace821d8b298fb26c43c532b35fd625  linux_replication/linux-concurrent-integrity-1/environment.txt
3a049847f1c716b661822f6c9aefca5e2d2c9fcdf9af32b351bd1f53d3fc097e  linux_replication/linux-temporal-baseline-1/temporal_benchmark_20261206T183114Z_ba14a9.json
62310c6cfb268a87340722a829c0d266b0c7d76a342b423abc2bb9af674ff153  linux_replication/linux-temporal-baseline-1/environment.txt
d49c381b607c3985241bc1f559a36358e26d8d5e353f1ef9375a56d4bab96bec  linux_replication/linux-temporal-deep-history-1/temporal_benchmark_20261206T183507Z_bd6f49.json
0d3633414c5648538c647852feee79b906aab4a59b1a2a490444be5956286865  linux_replication/linux-temporal-deep-history-1/environment.txt
0519dec33bbfbff21f01d52e0d01c865ae93bd97bb2daee98878bc0f215f03a7  linux_replication/linux-temporal-large-population-1/temporal_benchmark_20261206T183407Z_79fee5.json
8bb87ed6a66b7aafbd010593a30a8e09735cf58f5d884bf7e9942b0a03cfa79d  linux_replication/linux-temporal-large-population-1/environment.txt
38114948338bee26e50dbd5c32347c3b34d07599dfe3553d79f11082ee41cad7  linux_replication/linux-audit-history-1/audit_history.json
0ad409b872b1769cf9428c3adf52d6d406303f5baaf5fb012d47366acf6ca82b  linux_replication/linux-audit-history-1/environment.txt
```
