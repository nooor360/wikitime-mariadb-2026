# Temporal performance benchmark protocol

This experiment extends `sql/08_system_time_partition_lab.sql` without changing the historical Wikipedia dataset, correction lab, schema, UI or earlier experiments. It uses synthetic records, not additional Wikipedia revisions. No performance results are claimed by this protocol.

## Run

With the existing WikiTime virtual environment active and a bootstrapped local MariaDB instance running:

```bash
WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py --rows 1000 --rounds 2 --trials 1 --repeats 5
WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py
```

The first command is a smoke test. The second uses 10,000 logical records, ten committed update rounds, three independent trial builds, three warmups and 20 measured reads per query per trial. Each versioned configuration should contain 110,000 logical versions per trial; the ordinary baseline retains 10,000 current rows. The benchmark requires the loader account's existing table-creation privileges. It creates uniquely named `wt_bench_*` scratch tables and drops only tables it created on normal exit or a handled exception. A forced termination may leave scratch tables behind. Do not delete other project tables.

## Method

Compare ordinary InnoDB, system-versioned InnoDB, and system-versioned InnoDB with separate current and history partitions. All use the same integer identifier, score, 256-byte ASCII payload and update workload. Each update changes every record and commits. The measurement order is shuffled using a fixed seed. Fresh trial tables are used rather than mixing earlier runs with the new results.

Measure committed update latency, current aggregate scans, current point reads, and (where supported) full-history scans, point history reads and initial-state `AS OF` scans. The ordinary baseline has no historical query equivalent. Every timed result is checked against its expected value. Inspect exact version counts, generation counts and `EXPLAIN PARTITIONS`, and record allocated data/index sizes from `information_schema.PARTITIONS` after `ANALYZE TABLE`. These sizes and row estimates are not exact on-disk measurements.

The raw JSON includes all measured read and update durations, medians, nearest-rank p95, min/max, server version, buffer pool size, parameters, execution plans, table definitions and source counts. Read durations are client-observed warm-cache-style timings (including query execution and round trip), not isolated server CPU timings. The experiment does not flush caches or control concurrent workloads. Avoid running other database-intensive jobs during measurement. Compare per-trial results and report variability rather than generalizing from a single ratio. An unchanged or slower partitioned result is a valid finding.

Reference: [MariaDB system-versioned tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables).
