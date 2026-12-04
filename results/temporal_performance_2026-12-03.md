# WikiTime: Temporal performance at scale

**Area 3 — System-versioned tables: history for free**
**Experiment:** December 3, 2026 · MariaDB 11.8.10-MariaDB-ubu2404
**Environment:** Docker on Apple Silicon macOS, Python 3.13.7, local isolated database port 3308; InnoDB buffer pool 128 MiB.

## Research question and main result

Can separating current and historical rows reduce the current-state scan cost of automatic history, and what trade-offs remain for updates and historical reads?

For this workload, the median of the three trial medians for the current aggregate scan fell from **12.078 ms to 1.563 ms** with system-time partitioning (7.73x speedup; 87.1% lower latency). The ordinary control measured 1.542 ms. All three trial builds showed a speedup for this scan, and the optimizer selected only `p_current`. This benefit did not extend consistently to historical reads or writes.

## Reproduction and method

From the repository root, with the virtual environment active and a bootstrapped isolated MariaDB instance running (adjust the port to match the instance):

```bash
WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py --rows 1000 --rounds 2 --trials 1 --repeats 5
WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py
```

See the [protocol](../docs/temporal_benchmark_protocol.md) and [implementation](../scripts/benchmark_temporal.py). The full run used 10,000 rows, ten committed updates of every row, three fresh trial builds, three warmups and 20 measured reads per query per trial. Each table used the same user columns (`id`, `score`, 256-byte ASCII `payload`) and primary key definition. Each update incremented `score`; the payload was retained unchanged. Configuration and query order were shuffled with seed 20261203. The ordinary InnoDB table provides a baseline without automatic history. The other tables use `WITH SYSTEM VERSIONING`, with the partitioned table additionally using `PARTITION BY SYSTEM_TIME (PARTITION p_history HISTORY, PARTITION p_current CURRENT)`.

The measured read queries use `SQL_NO_CACHE`. The aggregate scan returns `COUNT(*)`, `SUM(score)`, and `SUM(LENGTH(payload))`, not a client transfer of 10,000 article texts. The point query uses a fixed primary-key ID. Historical scans use `FOR SYSTEM_TIME ALL` or an initial-state `FOR SYSTEM_TIME AS OF TIMESTAMP` viewpoint captured after insertion. Updates include commit time. Read measurements include execution, result fetching and client round trip. There are 12 read cases, 720 measured reads and 90 committed update measurements in the full experiment. The ordinary control has no equivalent automatic historical query. Warmups are excluded from read statistics.

## Correctness

| Configuration | Current rows per trial | All retained versions per trial | Historical versions per trial |
| --- | ---: | ---: | ---: |
| Ordinary | 10,000 | 10,000 (current only) | 0 |
| Versioned | 10,000 | 110,000 | 100,000 |
| Partitioned | 10,000 | 110,000 | 100,000 |

All three full trials and the separate smoke trial reported `PASS`. The code checks exact current and history aggregates, the number of records in each score generation, the selected point history, initial-state aggregate and every measured read result. Both raw runs record source counts of 6 articles and 72 revisions before and after. Counts alone do not prove content integrity; the existing integration tests provide the separate source-content and correction-lab checks. The benchmark uses uniquely named scratch tables and normally drops only tables it created. It does not intentionally write to the source tables or correction lab.

## Latency results (milliseconds)

The primary summary is the median of three trial medians; the pooled p95 is calculated from all 30 update or 60 read measurements for each case using the nearest-rank rule. It describes these samples, not a population confidence bound. All raw samples and per-trial medians/minima/maxima/p95 values are preserved.

### Committed update of 10,000 rows

| Configuration / operation | Trial 1 median | Trial 2 median | Trial 3 median | Median of trial medians | Pooled p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `ordinary` | 8.490 | 7.511 | 7.547 | 7.547 | 12.884 |
| `versioned` | 58.161 | 35.289 | 48.545 | 48.545 | 103.580 |
| `partitioned` | 63.307 | 37.076 | 27.770 | 37.076 | 127.529 |

### Query latency

| Configuration / operation | Trial 1 median | Trial 2 median | Trial 3 median | Median of trial medians | Pooled p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `ordinary/current_scan` | 1.484 | 1.542 | 3.578 | 1.542 | 5.792 |
| `ordinary/current_point` | 0.380 | 0.460 | 0.476 | 0.460 | 0.606 |
| `versioned/current_scan` | 11.486 | 12.078 | 17.960 | 12.078 | 25.020 |
| `versioned/current_point` | 0.420 | 0.392 | 0.458 | 0.420 | 0.795 |
| `versioned/history_scan` | 13.445 | 13.703 | 16.879 | 13.703 | 25.833 |
| `versioned/history_point` | 0.495 | 0.414 | 0.535 | 0.495 | 0.954 |
| `versioned/initial_asof_scan` | 15.337 | 15.726 | 27.178 | 15.726 | 31.342 |
| `partitioned/current_scan` | 1.500 | 1.563 | 1.639 | 1.563 | 3.627 |
| `partitioned/current_point` | 0.481 | 0.439 | 0.383 | 0.439 | 0.678 |
| `partitioned/history_scan` | 13.316 | 14.114 | 24.199 | 14.114 | 29.231 |
| `partitioned/history_point` | 0.433 | 0.533 | 0.569 | 0.533 | 0.771 |
| `partitioned/initial_asof_scan` | 15.646 | 16.263 | 25.879 | 16.263 | 31.222 |

Current scan speedups by trial (unpartitioned / partitioned): 7.66x, 7.73x, 10.96x. The ratio of the summary update medians is 6.43x for unpartitioned versioning and 4.91x for partitioned versioning relative to ordinary InnoDB. Partitioning did not consistently improve update latency (slower in trials 1 and 2, faster in trial 3). The partitioned full-history scan summary was approximately 3.0% slower, and the initial-state AS OF scan summary approximately 3.4% slower. Current point reads remained sub-millisecond at the median in every configuration and trial. These results do not establish a general point-read improvement from partitioning.

## Figures from the raw measurements

![Current scan and committed update medians](../docs/figures/current-and-update.svg)

![Historical scans and storage estimates](../docs/figures/history-and-storage.svg)

Regenerate both charts from the full-run JSON with `python scripts/plot_temporal_benchmark.py`. Dots show individual trial summaries, not confidence intervals; panels have independent scales.

## Optimizer evidence

| Query | Partition selection in all three trials | Access | Estimated rows (trial 1 / 2 / 3) |
| --- | --- | --- | --- |
| Ordinary current scan | Not partitioned | ALL | 9,880 / 9,880 / 9,880 |
| Versioned current scan | Not partitioned | ALL, Using where | 107,408 / 103,017 / 105,056 |
| Partitioned current scan | `p_current` | ALL | 9,593 / 9,850 / 9,850 |
| Partitioned full-history scan | `p_history,p_current` | ALL | 106,172 / 107,899 / 109,957 |
| Partitioned initial AS OF scan | `p_history,p_current` | ALL, Using where | 106,172 / 107,899 / 109,957 |

The current point query uses `PRIMARY` in all three configurations; the history point query uses `PRIMARY` and accesses both partitions in the partitioned configuration. `EXPLAIN PARTITIONS` describes the selected plan, not actual measured row visits. The evidence supports the interpretation that partition pruning avoids scanning accumulated history in current-state aggregate reads. The historical scans cannot use the same current-only pruning.

## Storage estimates

`ANALYZE TABLE` preceded collection of `information_schema.PARTITIONS` metadata. The reported `DATA_LENGTH + INDEX_LENGTH` was identical across all three full trials:

| Configuration / partition | Reported bytes | MiB |
| --- | ---: | ---: |
| Ordinary | 3,686,400 | 3.516 |
| Versioned | 56,197,120 | 53.594 |
| Partitioned, current | 3,686,400 | 3.516 |
| Partitioned, history | 53,035,008 | 50.578 |
| Partitioned, total | 56,721,408 | 54.094 |

These are engine metadata estimates of allocated data/index space, not filesystem allocation or exact live payload size. In this experiment partitioning did not remove the storage cost of history. The earlier [physical allocation study](history_growth_2026-12-01.md) used different payloads and measured tablespace allocation; its numbers are not directly comparable.

## Limitations and practical recommendations

- Three fresh table builds on one machine are not independent hardware replications. No controlled cold-cache, concurrency or production workload study was conducted. The shared buffer pool, OS scheduling, background activity and page reuse can affect timings. Trial 3 exhibited substantial timing variability.
- The synthetic score-update workload does not reproduce large Wikipedia article edits. Only one payload size, history-to-current ratio and partition layout were used in the full run. The separate smoke test changes both row count and update depth; it is not a controlled scaling curve.
- Ordinary InnoDB does not provide equivalent history, so update overhead is the cost relative to a baseline with less functionality, not a comparison with an equally capable manual audit implementation.
- `SQL_NO_CACHE` does not flush InnoDB or OS caches. The p95 is descriptive; no statistical significance or production SLA is claimed. The benchmark includes neither retention policy nor history deletion.
- For a current-state-heavy workload with accumulated history, consider system-time partitioning and verify plans and latency against the actual workload. For predominantly historical scans, indexed point reads or write-heavy workloads, measure separately; do not assume the same benefit.

## Raw evidence

- [Smoke trial](temporal_benchmark_20261203T183240Z_701a61.json) — 1,000 records, two rounds; both versioned tables retained 3,000 versions.
- [Full three-trial run](temporal_benchmark_20261203T183350Z_a9c17d.json) — original unmodified JSON, including exact counts, DDL, raw samples, per-trial statistics and optimizer plans.

The raw summaries were recalculated from the recorded samples and the counts and selected partitions checked against the protocol. This report does not claim independent re-execution of the database benchmark. The raw JSON does not contain passwords or article content.
