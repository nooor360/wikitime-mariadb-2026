# WikiTime: Separating Current and Historical Records with System-Time Partitions

**Project area:** Area 3 — System-versioned tables: history for free  
**Research question:** Can MariaDB store current records separately from
superseded versions, and can its query optimizer avoid accessing history when
only the current state is requested?

**Environment:** MariaDB 11.8.10 in Docker on Apple Silicon macOS.  
**Experiment date:** December 1, 2026; the SQL session used UTC.  
**Script:** `sql/08_system_time_partition_lab.sql`.  
**Observed run ID:** `031bbd8c-ed00-11f1-aa2c-46aa9f6515da`.

## Method

1. Create a separate InnoDB table named `wiki_partition_lab` with `WITH
   SYSTEM VERSIONING` and `PARTITION BY SYSTEM_TIME`. Define two partitions:
   `p_history HISTORY` and `p_current CURRENT`.
2. Generate a unique run ID, insert one row containing `Original statement`,
   then update it to `First correction` and `Second correction`.
3. Query the table normally (current state), and again with `FOR SYSTEM_TIME
   ALL` (all versions). Examine the timestamp intervals recorded by MariaDB.
4. Inspect the partition definitions through `information_schema.PARTITIONS`.
5. Execute `EXPLAIN PARTITIONS` for the current-only query and the
   `FOR SYSTEM_TIME ALL` query, to observe partition selection.
6. Verify that the run has exactly one current row, three total versions,
   and both named partitions. The script prints `PASS` if these conditions
   hold.

The experiment changes **only** the independent synthetic-data table
`wiki_partition_lab`. It does not modify the real Wikipedia records, the
bitemporal correction experiment, or the earlier storage-growth tables.

## Observed results

MariaDB's `SHOW CREATE TABLE` confirmed that the table uses both
`WITH SYSTEM VERSIONING` and two `PARTITION BY SYSTEM_TIME` partitions.

### Current state versus full history

The normal current-state query returned **one** row: `Second correction`.

`FOR SYSTEM_TIME ALL` returned the complete change sequence:

| Recorded value | System start (UTC) | System end (UTC) |
| --- | --- | --- |
| `Original statement` | `2026-12-01 15:04:33.768377` | `2026-12-01 15:04:33.769248` |
| `First correction` | `2026-12-01 15:04:33.769248` | `2026-12-01 15:04:33.770114` |
| `Second correction` | `2026-12-01 15:04:33.770114` | `2106-02-07 06:28:15.999999` |

The far-future system end is the sentinel for the current version; it is not
a scheduled change or a Wikipedia revision timestamp.

### Partition metadata

`information_schema.PARTITIONS` reported:

| Partition | Method | Estimated rows | Reported data bytes |
| --- | --- | ---: | ---: |
| `p_history` | `SYSTEM_TIME` | 2 | 16,384 |
| `p_current` | `SYSTEM_TIME` | 1 | 16,384 |

These counts are consistent with two prior versions and one current version.
InnoDB's partition row counts and allocated bytes are estimates or
allocation-related metadata; **they are not exact measurements of physical
bytes occupied by the three short strings**.

### Optimizer evidence: partition pruning

| Query | `EXPLAIN PARTITIONS` result | Access type | Index used | Estimated rows |
| --- | --- | --- | --- | ---: |
| Current state (no system-time clause) | `p_current` | `ref` | `idx_partition_run` | 1 |
| `FOR SYSTEM_TIME ALL` | `p_history,p_current` | `ref` | `idx_partition_run` | 3 |

**Central finding:** In this run, the current-only query's execution plan
selected **only the current partition**. The all-versions query's execution
plan selected **both** the history and current partitions. Thus MariaDB
separated current and historical rows while preserving the ability to query
them together. `EXPLAIN` describes the optimizer's selected access plan;
this experiment does **not** establish a measured speedup.

### Automated verification

The final script output was:

| Current rows | All versions | Partition lab verification |
| ---: | ---: | --- |
| 1 | 3 | **PASS** |

## Interpretation and limitations

- System-time partitioning is a storage and query-management feature, not
  a different definition of historical time: system timestamps still record
  when the MariaDB row versions were created or superseded.
- The experiment shows automatic partition pruning for a **specific pair of
  queries**. It is not a controlled query-speed benchmark, nor does it
  establish speedups across all workloads.
- The two-partition layout does **not** limit accumulated history or
  automatically rotate old partitions. Retention and historical partition
  management are separate administrative decisions and may involve data loss.
- MariaDB documents an incompatibility between `PARTITION BY SYSTEM_TIME`
  and transaction-precise system versioning based on transaction IDs. This
  lab uses the regular timestamp-based versioning mechanism.
- The table intentionally uses a short synthetic record so the partition
  logic can be isolated. It does not substitute for the project's 72 genuine
  Wikipedia revisions and its separate bitemporal correction experiment.
- The script can be rerun with a new UUID without deleting prior runs.
  That is convenient for demonstrating functionality, but partition counts
  and allocated storage may then include earlier runs; a clean benchmark
  requires a fresh, controlled setup.

## Relationship to the earlier growth experiment

The preceding `sql/06_history_growth_lab.sql` experiment showed that 1,000
rows updated three times yielded **4,000 retained versions** and an observed
**8 MiB additional tablespace allocation** relative to an ordinary control
table at that checkpoint. This experiment investigates a documented way to
manage the placement and access of accumulated historical versions, rather
than claiming to eliminate their storage cost.

See `results/history_growth_2026-12-01.md` for the original measured
allocation, methodology, and caveats.

## How to reproduce

With the project's MariaDB Compose service running, from the repository root:

```bash
docker compose cp sql/08_system_time_partition_lab.sql db:/tmp/08_system_time_partition_lab.sql
docker compose exec db mariadb -u root -p
```

Inside the MariaDB client:

```sql
SOURCE /tmp/08_system_time_partition_lab.sql;
```

Check the three version rows, the two partition definitions, the two
`EXPLAIN PARTITIONS` results, and the final `PASS`. The UUID and generated
system timestamps will differ on subsequent runs.

## Primary references

- [MariaDB: System-Versioned Tables — Storing the History Separately](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables)
- [MariaDB: Partition Pruning and Selection](https://mariadb.com/docs/server/server-usage/partitioning-tables/partition-pruning-and-selection)
