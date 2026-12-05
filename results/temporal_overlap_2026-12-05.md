# Temporal overlap detection and prevention

## Experimental environment

- MariaDB: `11.8.10-MariaDB-ubu2404`.
- Python: `3.13.7`.
- Isolated research schema: `wikitimeportionresearch` on port 3307.
- Synthetic records only; `secure_timestamp`: `NO`.
- Evidence timestamp (UTC): `2026-12-04 23:32:09.284865+00:00`.

## 1. Overlapping system-time history

Two historical revisions of the same article were inserted using
`system_versioning_insert_history`.

| Revision | System start (UTC) | System end (UTC) |
| --- | --- | --- |
| 101 | 2020-01-01 | 2020-04-01 |
| 102 | 2020-03-01 | 2020-06-01 |

MariaDB accepted both records despite the overlap.

| AS OF date (midnight UTC) | Returned revisions |
| --- | --- |
| 2020-02-01 | 101 |
| 2020-03-01 | 101, 102 |
| 2020-04-01 | 102 |
| 2020-06-01 | None |

Manually inserted system-time history can therefore return multiple
revisions for one logical article in the tested configuration.

## 2. SQL overlap detection

For half-open intervals A and B, an overlap exists when:

```sql
a.start_time < b.end_time
AND b.start_time < a.end_time
```

The experimental self-join detected exactly one overlapping pair:
revisions 101 and 102 belonging to article 1. The script uses distinct
revision identifiers to avoid comparing the same synthetic pair twice.

## 3. Import-batch preflight validation

The Python validator sorts periods by logical key and start time,
then checks positive duration and non-overlap. It accepted adjacent
intervals and intervals for different articles. It rejected overlapping,
nested, zero-length and reversed intervals.

The validator checks a supplied batch; it does not enforce gap-free
coverage, compare against previously stored rows or protect against
concurrent writers.

## 4. Native application-time protection

The separate application-time experiment used:

```sql
PERIOD FOR validity(valid_from, valid_to),
UNIQUE KEY no_overlap (article_id, validity WITHOUT OVERLAPS)
```

MariaDB accepted adjacent intervals and overlapping dates for different
article identifiers. An overlapping INSERT and an overlapping UPDATE
were both rejected with error 1062. The three accepted application-time
rows were unchanged after the rejected operations and rollback.

## 5. Architectural implications

Native application-time constraints and validation of manually inserted
system-time history address different integrity risks. Direct historical
insertion requires explicit validation of imported periods, including
existing records and concurrency considerations in a real importer.

The tested WITHOUT OVERLAPS constraint protects the separate synthetic
application-time table. It does not establish that manually inserted
system-time history is protected by the same mechanism. These experiments
support separating Wikipedia validity from database recording time.

## 6. Reproduction

Provision the isolated research schema as documented in the
[historical modelling report](historical_models_2026-12-04.md).
From the repository root, with the existing virtual environment active:

```bash
WIKITIME_DB_PORT=3307 python scripts/overlap_probe.py \
  --output results/temporal_overlap_repeat.json
```

Choose a new evidence filename for each repetition.

- [Raw experimental evidence](temporal_overlap_probe.json)
- [Experimental implementation](../scripts/overlap_probe.py)

The successful run reported that scratch tables were removed. The existing
19-test regression suite then passed on both local database instances
(38 successful executions).

## 7. Scope and attribution

This experiment independently investigates the overlapping-history
behaviour reported for the Area 3 team Lag in the interim evaluation,
and extends it to detection, batch validation and native application-time
constraints. Results are specific to the tested MariaDB configuration.
Concurrency guarantees and other server versions were not established.
The experimental safeguards are not installed on the original Wikipedia
tables by this probe.
