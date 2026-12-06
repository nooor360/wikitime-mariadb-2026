# Temporal SQL with WikiTime

This tutorial uses the pinned six-article Wikipedia snapshot and the two
synthetic correction labs. You can follow it without Streamlit. The examples
read existing rows and set session variables; they do not change source data.

## 1. Start MariaDB and load the example data

From the repository root, with Docker running and Python 3.12 or 3.13:

```bash
python3 scripts/quickstart.py --check
```

Expected: six articles, 72 revisions, two typo-correction versions, three
current interval-lab rows and four interval-lab versions. The second bootstrap
imports zero new revisions; the 39 automated tests pass. See the
[setup guide](../README.md#2-quick-start-reproduce-from-a-fresh-clone) for
Windows and manual setup.

Connect from the same directory:

```bash
docker compose exec db mariadb --protocol=TCP -h 127.0.0.1 -u wikitime_loader -p wikitime
```

Enter your private loader password. In the MariaDB prompt, run:

```sql
SET time_zone = '+00:00';
SELECT VERSION(), @@SESSION.system_versioning_asof;
SHOW CREATE TABLE wiki_revisions;
```

Expected: MariaDB 11.8.10 (distribution suffix may vary), session system
viewpoint `DEFAULT`, and a table with `PERIOD FOR wikipedia_validity` and
`WITH SYSTEM VERSIONING`. The former defines application validity; the latter
preserves database history automatically. The complete definition is in
[SQL 02](../sql/02_bitemporal_schema.sql).

## 2. Ask when a Wikipedia revision was valid

```sql
SELECT r.revision_id, r.editor_name, r.valid_from, r.valid_to
FROM wiki_revisions AS r
JOIN wiki_articles AS a ON a.article_id = r.article_id
WHERE a.title = 'MariaDB'
  AND r.valid_from <= '2026-11-20 12:00:00'
  AND r.valid_to > '2026-11-20 12:00:00';
```

| revision_id | editor_name | valid_from (UTC) | valid_to (UTC, exclusive) |
| --- | --- | --- | --- |
| 1386178565 | GreenC bot | 2026-11-17 03:34:02 | 2026-11-22 15:52:33 |

This is a half-open interval: the start belongs to the revision but its end
belongs to the next revision, if one is present. Change the date to
`2026-10-15 12:00:00`: no matching row is expected. This means the date is
outside the saved sample, not that Wikipedia had no article.

## 3. Ask when the database recorded that revision

```sql
SELECT revision_id, valid_from, valid_to, ROW_START, ROW_END
FROM wiki_revisions FOR SYSTEM_TIME ALL
WHERE revision_id = 1386178565;
```

Expected: one system version in the unchanged source snapshot. `ROW_START`
is generated at import; the open-ended `ROW_END` is MariaDB's current-version
sentinel, not the Wikipedia revision's expiry date.

```sql
SELECT COUNT(*) AS matching_rows
FROM wiki_revisions
FOR SYSTEM_TIME AS OF TIMESTAMP '2026-11-20 12:00:00'
WHERE revision_id = 1386178565;
```

Expected: zero, because the pinned data was imported after the historical edit.
Using the original Wikipedia date as system time would answer the wrong
question. See the [timestamp-trap evidence](../results/temporal_limitations_2026-12-01.md).

## 4. Combine both clocks in one query

The correction lab stores a simulated import typo separately from the real
Wikipedia source. Find its recorded viewpoints rather than copying timestamps
from another installation:

```sql
SELECT MIN(ROW_START), MAX(ROW_START) INTO @old, @new
FROM wiki_correction_lab FOR SYSTEM_TIME ALL WHERE lab_id = 1;

SELECT imported_editor, valid_from, valid_to
FROM wiki_correction_lab FOR SYSTEM_TIME AS OF TIMESTAMP @old
WHERE lab_id = 1 AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';

SELECT imported_editor, valid_from, valid_to
FROM wiki_correction_lab FOR SYSTEM_TIME AS OF TIMESTAMP @new
WHERE lab_id = 1 AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';
```

| System viewpoint | imported_editor | Wikipedia validity |
| --- | --- | --- |
| Before correction | GreenC bto (SIMULATED IMPORT ERROR) | Same interval as step 2 |
| After correction | GreenC bot | Same interval as step 2 |

The original Wikipedia editor remains GreenC bot. System versioning preserves
the corrected record's earlier database state without creating a manual audit
table. Application time does not change just because our knowledge changed.

## 5. Inspect a native interval correction

The separate synthetic lab uses `UPDATE ... FOR PORTION OF` (see
[SQL 10](../sql/10_native_portion_lab.sql)). The database itself splits a
January–July interval when the March–May portion is corrected. Bootstrap has
already performed this write; do not repeat it for this walkthrough.

```sql
SELECT label, valid_from, valid_to FROM wiki_portion_lab
WHERE case_id = 1 ORDER BY valid_from;

SELECT label, valid_from, valid_to, ROW_START, ROW_END
FROM wiki_portion_lab FOR SYSTEM_TIME ALL
WHERE case_id = 1 ORDER BY ROW_START, valid_from;
```

| Current label | valid_from | valid_to (exclusive) |
| --- | --- | --- |
| Original | 2020-01-01 | 2020-03-01 |
| Corrected | 2020-03-01 | 2020-05-01 |
| Original | 2020-05-01 | 2020-07-01 |

The second query returns four records, including the original unsplit interval.
[SQL 11](../sql/11_native_portion_queries.sql) also checks April 1 from both
system viewpoints (Original before, Corrected after).

## 6. Compare system-time ranges

```sql
SELECT MIN(ROW_START) INTO @before_correction
FROM wiki_portion_lab FOR SYSTEM_TIME ALL WHERE case_id = 1;
SELECT MAX(ROW_START) INTO @after_correction
FROM wiki_portion_lab WHERE case_id = 1;

SELECT COUNT(*) FROM wiki_portion_lab
FOR SYSTEM_TIME FROM @before_correction TO @after_correction
WHERE case_id = 1;

SELECT COUNT(*) FROM wiki_portion_lab
FOR SYSTEM_TIME BETWEEN @before_correction AND @after_correction
WHERE case_id = 1;
```

Expected: 1 and 4 respectively. `FROM ... TO` excludes the upper boundary;
`BETWEEN ... AND` includes it, so it also selects the three split records
that start at that instant. An interval query can return multiple historical
versions without indicating a data error.

## 7. Run the supplied examples as scripts

Exit the SQL client with `exit;`. From the repository root on macOS/Linux:

```bash
python scripts/verify_sql_examples.py
```

The verifier reads the existing loader credential from local configuration,
passes it privately over standard input, and connects to the container's TCP
listener. It does not print the password or change any database settings.
The equivalent interactive method is to copy a file into the container with
`docker compose cp` and use `SOURCE` from the MariaDB prompt. See the
[SQL experiment instructions](../README.md#run-a-sql-experiment).

| Script | Expected observations |
| --- | --- |
| 03 | Twelve MariaDB revisions; selected revision 1386178565; out-of-coverage count 0; one source system version |
| 09 | Valid time 1, mistaken system time 0; boundary counts 0, 1, 1, 0; two correction versions |
| 11 | Three current intervals, four total system versions; Original then Corrected |
| 13 | Half-open range 1, closed range 4; current 3, total 4; PASS |

## 8. Choose a history strategy and explore the trade-offs

For source dates that must retain their original meaning, keep application time
separate from database recording time. Backfilling system timestamps can make
original-date system queries convenient, but does not preserve actual import
time in those periods. See the [three-model experiment](../results/historical_models_2026-12-04.md).

For operational questions, the [research guide](research_guide.md) leads to
history growth, partitioning and execution plans, compression, concurrency,
rollback and retention. Run write experiments only with the isolation and
privileges specified in their individual reports. Native versioning removes
much of the application audit-write logic, not the need for integrity rules,
retention policy or backups.
