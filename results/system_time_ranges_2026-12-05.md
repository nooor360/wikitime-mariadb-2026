# Native system-time range boundaries

## Scope

Executed December 5, 2026 on MariaDB 11.8.10-MariaDB-ubu2404,
local primary database (port 3307). The session reported
`system_versioning_asof = DEFAULT`. The read-only query script uses
`wiki_portion_lab`, the synthetic lab prepared by normal bootstrap.
It does not modify Wikipedia records or the lab.

The script derived these checkpoints from the recorded versions:

| Checkpoint | System time (UTC) |
| --- | --- |
| Initial recording | 2026-12-04 22:38:19.833327 |
| Interval correction | 2026-12-04 22:38:19.889583 |

## Observed results

| Query | Rows | Labels |
| --- | ---: | --- |
| AS OF initial recording | 1 | Original |
| FROM initial TO correction | 1 | Original |
| BETWEEN initial AND correction | 4 | Original, Original, Corrected, Original |
| FROM ... TO, validity at April 1, 2020 | 1 | Original |
| BETWEEN ... AND, validity at April 1, 2020 | 2 | Original, Corrected |
| Current intervals | 3 | Original, Corrected, Original |
| All system versions | 4 | Original, Original, Corrected, Original |

The final SQL verification returned
`PASS: system-time range boundary counts` (1, 4, 3, 4).

The original recorded interval covered January 1 to July 1, 2020.
After the correction, the three validity intervals covered January 1–March 1,
March 1–May 1, and May 1–July 1, with labels Original, Corrected and Original.
The application-time intervals are half-open. The correction's system start
is exactly the old row's system end.

## Interpretation

`AS OF` selects versions visible at one instant. `FROM ... TO` excludes
versions beginning exactly at the range end; `BETWEEN ... AND` includes
that boundary. Adding an application-time predicate narrows the records to
those valid at the chosen Wikipedia-style date, but a system-time range
can still return multiple recorded beliefs about that date. These rows
are not contradictory simultaneous current values.

This is a functional example on one server, not a latency benchmark.
The checkpoint values differ between installations; they are derived by SQL.

## Reproduction

After normal bootstrap, with the primary Compose project running:

```bash
docker compose cp sql/13_system_time_ranges.sql db:/tmp/13_system_time_ranges.sql
docker compose exec db mariadb -u root -p --abort-source-on-error \
  -e "SOURCE /tmp/13_system_time_ranges.sql"
```

Enter the private root password when prompted. Check the final counts and
inspect the intermediate labels against the table above. The SQL result
reports a PASS or CHECK RESULTS string; it is not itself a failing process
exit code if a count differs.

- [Executable SQL](../sql/13_system_time_ranges.sql)
- [Native interval lab](../docs/native_portion_lab.md)
- [MariaDB system-versioned tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables)
