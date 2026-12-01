# WikiTime: Historical Timestamp Trap and Temporal Boundary Results

- **Area:** 3 — System-versioned tables: history for free
- **Date:** 2026-12-01
- **Database:** MariaDB 11.8.10, isolated fresh-install Compose project `wikitime_freshcheck1`
- **Script:** `sql/09_temporal_limitations_readonly.sql`
- **Scope:** Read-only queries against the six-article, 72-revision pinned Wikipedia snapshot and the controlled correction lab

## Research question

When historical Wikipedia revisions are imported into MariaDB at a later date, can we safely use their original edit timestamps as MariaDB **system-time** timestamps? How do interval boundaries and system-time corrections affect historical answers?

**Short answer:** No: Wikipedia validity and MariaDB system history are different clocks. The experiment demonstrates the distinction with exact observed query results and boundary checks.

## Method and safety

The experiment was executed in the **separate fresh-install database**, not the original development database. The test container was previously initialized using `scripts/bootstrap_wikitime.py`; this inserted all 72 pinned revisions and constructed the simulated bitemporal correction history.

The SQL script executes only `USE`, session `SET` commands, and `SELECT` queries. It sets the session time zone to UTC but does **not** create, edit, or delete database records, partitions, or versions. The original source table `wiki_revisions` is never changed.

Commands used from the repository root:

```bash
WIKITIME_DB_PORT=3308 docker compose -p wikitime_freshcheck1 cp sql/09_temporal_limitations_readonly.sql db:/tmp/09_temporal_limitations_readonly.sql
WIKITIME_DB_PORT=3308 docker compose -p wikitime_freshcheck1 exec db mariadb -u root -p
```

Inside the MariaDB monitor:

```sql
SOURCE /tmp/09_temporal_limitations_readonly.sql;
```

The script completed without an SQL error. The results below are transcribed from the actual terminal output, rather than projected benchmark values.

## Result 1 — The two clocks are measurably different

| Observed measure | Value, UTC |
| --- | --- |
| Imported system versions | **72** |
| Earliest captured Wikipedia edit | `2025-09-17 08:03:39.000000` |
| Latest captured Wikipedia edit | `2026-11-29 00:38:07.000000` |
| First MariaDB system-time recording | `2026-12-01 15:44:26.432644` |
| Automated verification | **PASS** |

The Wikipedia edit timestamps describe the historical source events. The `ROW_START` timestamp describes when the **new MariaDB database** recorded imported rows. Every sampled edit occurred before the database imported it. This confirms that automatically generated system timestamps do not become historical Wikipedia timestamps merely because older source data was imported.

## Result 2 — The historical timestamp trap

The test asks about revision `1386178565` (the MariaDB article) at **2026-11-20 12:00:00 UTC**.

| Query interpretation | Observed matching rows |
| --- | ---: |
| Apply Wikipedia validity conditions: `valid_from <= time AND valid_to > time` | **1** |
| Use the same timestamp as `FOR SYSTEM_TIME AS OF TIMESTAMP` | **0** |

This is not a contradiction. The revision was historically valid on Wikipedia at noon on November 20, but the fresh MariaDB instance did not record it until December 1. Its historical **system-time** view on November 20 therefore contains no such imported row.

Practical implication: a historical article viewer must query the Wikipedia validity columns to answer *what was on Wikipedia at this time*. `FOR SYSTEM_TIME AS OF` instead answers *what was in this database at this time*. A genuine bitemporal question needs both dimensions.

## Result 3 — Validity-period boundaries

Revision `1386178565` has the following saved Wikipedia validity interval:

- Start: `2026-11-17 03:34:02.000000` UTC
- End (exclusive): `2026-11-22 15:52:33.000000` UTC

The script checked four exact moments against the revision:

| Checked instant | Matching rows |
| --- | ---: |
| One microsecond before `valid_from` | **0** |
| Exactly at `valid_from` | **1** |
| One microsecond before `valid_to` | **1** |
| Exactly at `valid_to` | **0** |

These observations support the half-open interval rule **`[valid_from, valid_to)`**: the beginning belongs to the revision; the end belongs to the following period (or to no captured revision when coverage ends). This is why the WikiTime viewer does not show two adjacent revisions as simultaneously valid at their shared boundary.

## Result 4 — A correction changes system-time knowledge, not Wikipedia validity

The script calculated system-time **query checkpoints** from the fresh database's actual stored version timestamps:

| System-time viewpoint | AS OF checkpoint, UTC | Returned editor |
| --- | --- | --- |
| Before correction | `2026-12-01 15:44:26.631501` | `GreenC bto (SIMULATED IMPORT ERROR)` |
| After correction | `2026-12-01 15:44:26.632836` | `GreenC bot` |

The two records retained the **same Wikipedia validity interval** (November 17 to November 22), even though the MariaDB system-time viewpoint changed the editor value. The checkpoint values are selected instants inside the system-time intervals, not a claim that the corrections happened at precisely these query instants.

The typo is deliberately created in the separate `wiki_correction_lab` table. It was never a real Wikipedia edit and was never written into the original `wiki_revisions` table.

## Result 5 — Historical integrity is preserved

| Verification | Observed |
| --- | --- |
| System-time versions in correction lab | **2** |
| Distinct recorded editor values | **2** |
| Identical `valid_from` across versions | **1 (true)** |
| Identical `valid_to` across versions | **1 (true)** |
| Automated correction-history verification | **PASS** |
| Original source revision's `editor_name` | `GreenC bot` |

The final SQL results show the intentional error remains queryable historically, the later correction is current, and the original source metadata remains unchanged.

## Findings and limitations

1. **The import-time trap is real.** MariaDB versioning preserves the history of the *local database's* knowledge; importing 2025–2026 Wikipedia data in December 2026 does not create corresponding 2025 system-time history.
2. **Half-open validity intervals matter.** The observed `0, 1, 1, 0` boundary result prevents double matches at revision transitions.
3. **Correction history is retained.** The database automatically kept the previous typo without the application manually writing an audit entry for the update.
4. **System history and source history have separate purposes.** `wiki_revisions` stores a pinned selection of actual Wikipedia revision content and validity dates. `wiki_correction_lab` is a synthetic educational correction example.
5. **This is a fixed sample.** Six Wikipedia articles and 72 revisions are not a complete Wikipedia archive, so a missing revision outside dataset coverage cannot be interpreted as proof that no Wikipedia revision existed.
6. **Results depend on the database instance.** The December 1 system timestamps are specific to this freshly initialized database. Reproducers should derive checkpoints dynamically, as the script does.
7. **No destructive edge cases were run.** The experiment does not test deletion of versioned tables, schema migration, restoration, system-time purging, replication, or changing the server's clock/time-zone configuration.
8. **No performance claims are made.** Client query durations were not collected or controlled as benchmark measurements. The separate history-growth experiment addresses logical retention and physical allocation.

## Connection to the rest of WikiTime

- `sql/02_bitemporal_schema.sql` defines the actual Wikipedia application-time validity period and adds MariaDB system versioning.
- `sql/04_bitemporal_correction_lab.sql` and `sql/05_bitemporal_correction_results.sql` create and inspect the controlled correction.
- `sql/09_temporal_limitations_readonly.sql` proves the timestamp trap and exact interval behavior **without modifying data**.
- `results/fresh_install_2026-12-01.md` records how the isolated database was created and tested.
- `results/history_growth_2026-12-01.md` and `results/system_time_partitioning_2026-12-01.md` cover historical storage growth and partitioning.

## Official documentation

- [MariaDB — System-Versioned Tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables)
- [MariaDB — Application-Time Periods](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/application-time-periods)
- [MariaDB — Bitemporal Tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/bitemporal-tables)
