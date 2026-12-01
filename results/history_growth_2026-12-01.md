# WikiTime: System-Versioned History Growth Experiment

**Research question:** What historical versions does MariaDB retain after
repeated updates, and how does the storage allocation compare with an
otherwise identical ordinary InnoDB table?

**Environment:** MariaDB 11.8.10 in Docker on Apple Silicon macOS.
**Experiment date:** December 1, 2026 (MariaDB timestamps recorded in UTC).
**Run ID:** `7947b212-ecfc-11f1-aa2c-46aa9f6515da`.
**Scripts:** `sql/06_history_growth_lab.sql` and the read-only
`sql/07_storage_measurements.sql`.

## Procedure

1. Create a versioned InnoDB table and an ordinary InnoDB control table.
   Both have the same user-defined columns and primary key; the former adds
   `WITH SYSTEM VERSIONING`.
2. Insert 1,000 rows into each, each with a 1,000-character ASCII payload.
3. Perform three rounds of updates that change every payload in both tables.
4. Count current rows, and separately count all historical row versions
   with MariaDB's `FOR SYSTEM_TIME ALL`.
5. Inspect InnoDB tablespace file sizes and disk allocation.

Only dedicated synthetic-data lab tables were modified. The real Wikipedia
revision tables and the separate correction lab were untouched.

## Exact logical row-count results

| Checkpoint | Versioned current rows | Versioned all versions | Control current rows |
| --- | ---: | ---: | ---: |
| After insertion | 1,000 | 1,000 | 1,000 |
| After update 1 | 1,000 | 2,000 | 1,000 |
| After update 2 | 1,000 | 3,000 | 1,000 |
| After update 3 | 1,000 | 4,000 | 1,000 |

The experiment's automated logical verification returned **PASS**.
The versioned table retained 3,000 historical versions alongside 1,000
current versions. The ordinary table did not automatically expose historical
versions through `FOR SYSTEM_TIME`.

For `item_id = 1`, the versioned table returned four values in order:

| Value prefix | System time start (UTC) | System time end (UTC) |
| --- | --- | --- |
| `AAAAAAAAAAAAAAAA` | `2026-12-01 14:39:14.064041` | `2026-12-01 14:39:14.128971` |
| `revision 1: BBBB` | `2026-12-01 14:39:14.128971` | `2026-12-01 14:39:14.166950` |
| `revision 2: CCCC` | `2026-12-01 14:39:14.166950` | `2026-12-01 14:39:14.189714` |
| `revision 3: DDDD` | `2026-12-01 14:39:14.189714` | `2106-02-07 06:28:15.999999` |

The far-future end value is MariaDB's current-version sentinel, not an edit
dated in the future.

## Storage measurements

The initial `information_schema.TABLES` query reported 16,384 bytes for each
table. That reading was **not** a defensible estimate of actual physical
storage usage for this experiment: even the inserted text exceeded that size.

A subsequent read of the same Information Schema statistics returned
different, larger estimates without rerunning the growth experiment:

| TABLES statistic | Ordinary control | System-versioned |
| --- | ---: | ---: |
| Estimated rows | 936 | 3,942 |
| `DATA_LENGTH` (bytes) | 1,589,248 | 9,519,104 |
| `INDEX_LENGTH` (bytes) | 0 | 0 |

This illustrates that the table-statistics view can lag or estimate the
engine's row counts and allocated pages. These values should not be confused
with the exact logical `COUNT(*)` results or the tablespace-file allocation.

The follow-up check showed `innodb_file_per_table = ON`. Reading the
`information_schema.INNODB_SYS_TABLESPACES` metadata returned:

| Measure | Ordinary control | System-versioned |
| --- | ---: | ---: |
| Tablespace file size (bytes) | 9,437,184 | 17,825,792 |
| Allocated disk bytes | 9,441,280 | 17,829,888 |
| Allocated disk (MiB) | 9.004 | 17.004 |

**Observed difference:** 8,388,608 allocated bytes = **8.000 MiB** more
for the system-versioned table at the measurement checkpoint. This is
approximately **88.85% more disk allocation than the control table**, in
this one experimental run.

## Interpretation and limitations

- The exact `COUNT(*)` results demonstrate automatic preservation of the
  historical row versions. That is the central finding of the experiment.
- The 8 MiB difference describes total *tablespace allocation*, not exactly
  8 MiB of historical text. InnoDB allocates pages and includes indexes,
  metadata, and potentially free space.
- This single run is not a general storage-overhead benchmark. Larger or
  smaller payloads, other update patterns, page reuse, and repeated runs can
  produce different ratios.
- The same script can be rerun safely with a new UUID, but file allocation
  then includes all earlier runs. For a strict fresh-run comparison, use a
  fresh isolated database and document its initial state.
- The sub-second statement timings printed by the MariaDB client are not
  reliable performance comparisons by themselves; execution order and
  caching were not controlled.
- The experiment uses synthetic data specifically to isolate the system-
  versioning mechanism. The project's 72 genuine Wikipedia revisions remain
  a separate demonstration of application time and system time.

## Technical takeaway

MariaDB's `WITH SYSTEM VERSIONING` preserved past values without the
application implementing manual audit rows or history triggers. That
convenience has an observable storage cost. MariaDB offers system-time
partitioning to separate current data from accumulated history; that is a
natural next experiment.

## References

- [MariaDB: System-Versioned Tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables)
- [MariaDB: Information Schema INNODB_SYS_TABLESPACES](https://mariadb.com/docs/server/reference/system-tables/information-schema/information-schema-tables/information-schema-innodb-tables/information-schema-innodb_sys_tablespaces-table)
- [MariaDB: Information Schema TABLES](https://mariadb.com/docs/server/reference/system-tables/information-schema/information-schema-tables/information-schema-tables-table)
