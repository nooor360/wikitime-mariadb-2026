# Yearly system-time partitioning with real Wikipedia revision metadata

## Scope and protocol

- Recorded UTC: `2026-12-05 15:39:19.323080+00:00`; MariaDB `11.8.10-MariaDB-ubu2404`; Python `3.13.7`.
- Client `macOS-26.6.2-arm64-arm-64bit-Mach-O`; isolated schema `wikitimeportionresearch`, port 3307; buffer pool 128 MiB; secure_timestamp `NO`.
- Six pages, 19,507 accessible metadata records, cutoff exclusive `2026-11-30T00:00:00Z`. No full revision text in this dataset.
- Three builds per model, 2,790 timed reads and 279 warm-up queries; smoke run: 279 timed reads. Each full build times ten repetitions of one current query and 30 historical lookups.
- Replay commits per revision; direct insertion batches rows and commits per article. Import timings exclude DDL and subsequent validation/ANALYZE. Historical replay queries use measured import-time mappings, not original Wikipedia dates.
- Table creation order is seeded; the first and third trials share the same order. No concurrent workload or cold-cache protocol was controlled.

## Dataset provenance

SHA-256 of compressed dataset: `2f2fee465146e882e0553745139a971ca23cf4f13d5a3b3d52964f75a653ea16`. See [dataset notes](../data/extended_metadata.md).

| Article | Revisions | First edit (UTC) | Last edit (UTC) | Parent-chain discontinuities |
| --- | ---: | --- | --- | ---: |
| MariaDB | 1,019 | 2009-11-04 15:49:24 | 2026-11-29 00:38:07 | 0 |
| Herman Hollerith | 1,566 | 2001-10-18 08:41:23 | 2026-10-31 13:07:54 | 0 |
| Relational database | 1,754 | 2001-10-27 22:15:19 | 2026-09-18 06:12:01 | 1 |
| SQL | 4,842 | 2001-06-28 06:40:13 | 2026-11-27 17:44:50 | 7 |
| IBM | 8,234 | 2001-10-16 01:09:14 | 2026-11-24 20:51:54 | 7 |
| Bremen | 2,092 | 2001-05-17 16:32:25 | 2026-11-26 23:22:46 | 3 |

## Results

Values are medians of three trial summaries. Query p95s are medians of trial p95s, not pooled percentiles. Allocation is engine metadata, not disk usage.

| Metric | Replay yearly | Direct yearly | Direct unpartitioned |
| --- | ---: | ---: | ---: |
| Import (ms) | 6,872.976 | 187.431 | 164.080 |
| Current median (ms) | 0.248 | 0.271 | 2.387 |
| Current p95 (ms) | 0.280 | 0.321 | 2.741 |
| Historical median (ms) | 0.356 | 0.414 | 0.350 |
| Historical p95 (ms) | 1.065 | 1.176 | 0.941 |
| Allocated MiB | 1.938 | 2.531 | 1.516 |

![Measured performance and allocation](../docs/figures/yearly-partition-performance.svg)

### Per-trial results

| Trial | Model | Import ms | Current median / p95 ms | Historical median / p95 ms | Allocation MiB | EXPLAIN rows (estimate) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Replay yearly | 7113.086 | 0.257 / 0.280 | 0.356 / 1.065 | 1.938 | 6 |
| 1 | Direct yearly | 194.277 | 0.270 / 0.321 | 0.414 / 1.176 | 2.531 | 6 |
| 1 | Direct unpartitioned | 167.094 | 2.190 / 2.396 | 0.350 / 0.941 | 1.516 | 19304 |
| 2 | Replay yearly | 6872.976 | 0.248 / 0.267 | 0.364 / 1.063 | 1.938 | 6 |
| 2 | Direct yearly | 187.431 | 0.271 / 0.331 | 0.416 / 1.319 | 2.531 | 6 |
| 2 | Direct unpartitioned | 155.790 | 2.387 / 2.741 | 0.356 / 1.023 | 1.516 | 19304 |
| 3 | Replay yearly | 6539.036 | 0.246 / 0.286 | 0.353 / 1.098 | 1.938 | 6 |
| 3 | Direct yearly | 184.683 | 0.289 / 0.298 | 0.405 / 1.146 | 2.531 | 6 |
| 3 | Direct unpartitioned | 164.080 | 2.395 / 2.926 | 0.341 / 0.938 | 1.516 | 19802 |

## Exact yearly partition distribution

All builds contained six current and 19,501 historical rows. Both yearly models used 28 partitions, including one current partition and one empty future history partition. Direct insertion filled 26 history partitions; replay filled only the 2026 history partition. Counts refer to ROW_END (next revision time for direct insertion), not revision start year.

![Exact historical row distribution](../docs/figures/yearly-partition-distribution.svg)

| End year | Replay history | Direct history |
| --- | ---: | ---: |
| 2001 | 0 | 21 |
| 2002 | 0 | 72 |
| 2003 | 0 | 127 |
| 2004 | 0 | 441 |
| 2005 | 0 | 934 |
| 2006 | 0 | 1,898 |
| 2007 | 0 | 2,060 |
| 2008 | 0 | 1,520 |
| 2009 | 0 | 1,345 |
| 2010 | 0 | 1,259 |
| 2011 | 0 | 1,126 |
| 2012 | 0 | 907 |
| 2013 | 0 | 904 |
| 2014 | 0 | 679 |
| 2015 | 0 | 870 |
| 2016 | 0 | 598 |
| 2017 | 0 | 643 |
| 2018 | 0 | 595 |
| 2019 | 0 | 580 |
| 2020 | 0 | 480 |
| 2021 | 0 | 422 |
| 2022 | 0 | 456 |
| 2023 | 0 | 441 |
| 2024 | 0 | 455 |
| 2025 | 0 | 351 |
| 2026 | 19,501 | 317 |

## Interpretation and limitations

- Direct yearly insertion was 36.67x faster than replay in this import protocol; batching and commit frequency confound the comparison. It is not a pure engine feature speedup.
- Holding the direct timestamp model constant, yearly partitioning yielded a 8.82x current-read speedup (88.7% lower median latency). EXPLAIN estimates were six rows versus 19,304–19,802 rows. These are estimates, not actual examined-row measurements.
- Yearly partitioning increased estimated allocation by 67.0% and historical lookup median latency by 18.3% relative to unpartitioned direct insertion.
- Replay preserves recording time but not original dates in its system period; original dates remain in source_time. Direct insertion backdates system time. The primary bitemporal application preserves both axes instead of conflating them.
- Source history has 18 parent-chain discontinuities; the benchmark chains accessible adjacent revision timestamps rather than inventing missing records. The API collection is not proof of all edits ever made.
- This is a small, metadata-only, single-machine experiment with three builds per model. The six selected pages do not represent all Wikipedia. No universal crossover or throughput claim follows.

### MariaDB restriction observed during smoke testing

Combining `PARTITION (name)` and `FOR SYSTEM_TIME ALL` in this experiment failed with error 4142. The corrected per-partition query is:

```sql
SELECT ROW_END, COUNT(*) FROM scratch_table PARTITION (p0)
GROUP BY ROW_END;
```

The corrected query exposes the partition rows; the sum of exact per-partition counts was reconciled with the whole-table system history. `scratch_table` is an illustrative name.

## Reproduction

Use the normal virtual environment and provision the isolated research schema as an administrator if it does not already exist. Check the loader account host before granting; do not broaden permissions on the application schema.

```sql
CREATE DATABASE IF NOT EXISTS wikitimeportionresearch;
GRANT SELECT, INSERT, UPDATE, CREATE, DROP
ON wikitimeportionresearch.* TO 'wikitime_loader'@'%';
```

Use the pinned compressed metadata file, rather than a live redownload, to reproduce the same dataset. The benchmark requires fresh output filenames.

```bash
WIKITIME_DB_PORT=3307 python scripts/benchmark_yearly_partitions.py \
  --input data/wiki_extended_metadata.json.gz --trials 3 --repeats 10 \
  --output results/yearly_partitions_repeat.json
python scripts/report_yearly_partitions.py
```

The report generator intentionally reads the preserved smoke and full evidence, not the new repeat file. The benchmark verifies stored metadata, interval chains and query results against the selected source data and removes its scratch tables. The report generator revalidates the recorded counts, samples, statistics and plan coverage offline; it does not rerun MariaDB.

- [Raw full evidence](yearly_partitions_full.json)
- [Raw smoke evidence](yearly_partitions_smoke.json)
- [Benchmark](../scripts/benchmark_yearly_partitions.py)
- [Report generator](../scripts/report_yearly_partitions.py)
