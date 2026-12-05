# Actual query execution statistics for yearly system-time partitions

## Scope and protocol

- Recorded UTC: `2026-12-05 17:24:55.313949+00:00`; MariaDB `11.8.10-MariaDB-ubu2404`; Python `3.13.7`.
- Client `macOS-26.6.2-arm64-arm-64bit-Mach-O`; isolated schema `wikitimeportionresearch`, port 3307; buffer pool 128 MiB.
- Pinned compressed dataset SHA-256: `2f2fee465146e882e0553745139a971ca23cf4f13d5a3b3d52964f75a653ea16`; 19,507 accessible metadata records, not full revision text.
- Three builds per model; 279 full runtime plans and 93 smoke plans. Each build captures one current scan and 30 historical lookups.
- Each query is checked against its expected result before SELECT-only `ANALYZE FORMAT=JSON` and `EXPLAIN PARTITIONS`. Runtime plans are captured after timed reads; the timing samples exclude plan instrumentation.
- Same logical revision targets for all models. Replay uses recorded import-time mappings, while both direct models use identical source timestamps. See the [original yearly experiment](yearly_partitions_2026-12-05.md).

## Runtime results

| Metric | Replay yearly | Direct yearly | Direct unpartitioned |
| --- | ---: | ---: | ---: |
| Current rows read | 6 | 6 | 19,507 |
| Current pages accessed | 1 | 1 | 96 |
| Historical median rows read | 1,032.5 | 1,032.5 | 1,032.5 |
| Historical min rows read | 1 | 1 | 1 |
| Historical max rows read | 8,234 | 8,234 | 19,507 |
| Historical median pages accessed | 19.5 | 79 | 15.5 |
| Historical median selected partitions | 3 | 18 | N/A |
| Historical full-scan plans | 0 | 0 | 3 |
| Current query median (ms) | 0.245 | 0.272 | 2.239 |
| Historical query median (ms) | 0.355 | 0.403 | 0.347 |

![Actual execution work](../docs/figures/runtime-plan-access.svg)

Historical row and page medians pool 90 plan observations per model. Timing medians are medians of the three build-level medians. Current counts are identical across all three builds.

## Interpretation

- The current scan returns six records in every model. Direct yearly partitioning reads six rows instead of 19,507: 3,251.17 times as many rows are read without partitioning, or a 99.969% reduction with partitioning. The current partition `pn` is selected alone.
- Current scans access one buffer-pool page with partitioning versus 96 without it. These counts do not measure disk reads.
- Across 90 matched direct historical plans, yearly partitioning reads fewer rows in 3, the same in 87, and more in 0.
- The exceptional logical lookup is the earliest sampled IBM revision; the unpartitioned plan chooses a full table scan instead of a primary-key range. Observed differences:

| Revision | Source UTC | Direct yearly rows | Direct plain rows | Plain access |
| --- | --- | ---: | ---: | --- |
| 356148219 | 2001-10-16 01:09:14 | 8,234 | 19,507 | ALL |
| 356148219 | 2001-10-16 01:09:14 | 8,234 | 19,507 | ALL |
| 356148219 | 2001-10-16 01:09:14 | 8,234 | 19,507 | ALL |

- Direct yearly historical lookups have higher median page accesses than direct unpartitioned lookups. The historical scan can span many selected partitions, so pruning current queries does not imply a historical speedup.
- `rows` is an estimate; `r_rows` is the observed table-access row counter per loop (after index checks where applicable). All captured table nodes ran once. No plan exposes `r_index_rows`; index entries enumerated are therefore unavailable, not zero.
- `pages_accessed` counts buffer-pool page accesses, not distinct pages or physical reads. Partition lists are optimizer selections, not measurements of physical I/O.
- This instrumented run is not an independent-machine replication, a cold-cache experiment, a concurrent workload, or a universal ranking. The primary bitemporal application schema is unchanged.

## Reproduction

Provision the isolated schema as in the original yearly experiment. Use fresh output filenames:

```bash
WIKITIME_DB_PORT=3307 python scripts/benchmark_yearly_partitions.py \
  --input data/wiki_extended_metadata.json.gz --trials 3 \
  --repeats 10 --runtime-plans --output results/runtime_plans_repeat.json
python scripts/report_runtime_plans.py
```

The offline generator validates the archived smoke and full plans, counts and paired identities, not the new repeat file. It does not execute MariaDB or independently verify the recorded query results.

- [Full raw evidence](runtime_plans_full.json)
- [Smoke raw evidence](runtime_plans_smoke.json)
- [Benchmark](../scripts/benchmark_yearly_partitions.py)
- [Report generator](../scripts/report_runtime_plans.py)
- [MariaDB ANALYZE FORMAT=JSON documentation](https://mariadb.com/docs/server/reference/sql-statements/administrative-sql-statements/analyze-and-explain-statements/analyze-format-json)
- [MariaDB row-counter interpretation](https://mariadb.com/docs/server/reference/sql-statements/administrative-sql-statements/analyze-and-explain-statements/analyze-interpreting-rows-and-filtered-members)
