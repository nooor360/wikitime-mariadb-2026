# Retention and historical logical backup restoration

## Scope

- MariaDB server and dump utility 11.8.10; Apple Silicon Docker instance, port 3307. Session time zone UTC, `system_versioning_asof = DEFAULT`, `secure_timestamp = NO`.
- Recorded on December 5, 2026 at 16:13:49 UTC. One synthetic system-versioned row, two committed updates, three separate research schemas.
- The experiment tests ordinary logical backup versus `mariadb-dump --dump-history`, selective `DELETE HISTORY`, complete history purging and restoration. It does not test the application's full database backup or crash recovery.
- [Raw console evidence](retention_backup_2026-12-05.txt) and [executable experiment](../scripts/retention_backup.sh).

## Observed results

| Stage | Current rows | Total versions | Historical lookup result |
| --- | ---: | ---: | --- |
| Original source | 1 | 3 | Original, Intermediate and Current at their respective starts |
| Default dump restored | 1 | 1 | Original viewpoint has no match |
| Selective purge | 1 | 2 | Original absent; Intermediate and Current retained |
| Full history purge | 1 | 1 | Intermediate absent; Current remains |
| History-aware dump restored | 1 | 3 | All three original viewpoints match |

| Dump mode | Bytes |
| --- | ---: |
| Default | 1,987 |
| `--dump-history` | 2,474 |

The second dump was 487 bytes (24.5%) larger in this tiny example. The SQL dump sizes include schema and dump-format overhead and are not estimates of general storage or backup costs.

## Timestamp preservation

| Label | Original ROW_START (UTC) | Original ROW_END (UTC) |
| --- | --- | --- |
| Original | 2026-12-05 16:13:49.705795 | 2026-12-05 16:13:49.808748 |
| Intermediate | 2026-12-05 16:13:49.808748 | 2026-12-05 16:13:49.914790 |
| Current | 2026-12-05 16:13:49.914790 | 2106-02-07 06:28:15.999999 |

The default restoration generated a new current-row start of `2026-12-05 16:13:50.146762` UTC. The history-aware restoration reproduced all three original row versions and exact microsecond timestamps. The selective cutoff was `2026-12-05 16:13:49.808749` UTC, strictly between the two historical ends. No historical backup is needed for routine WikiTime setup.

## Reproduction

Use a bootstrapped disposable WikiTime Docker installation. Run from the repository root with its Compose environment configured. The script prompts privately for the database administrator password inside the container. It creates uniquely named schemas and removes only those it successfully created; temporary dump files are also removed on exit. Do not substitute any application table or schema into the purge commands.

```bash
docker compose cp scripts/retention_backup.sh db:/tmp/wikitime_retention_backup.sh
docker compose exec db bash /tmp/wikitime_retention_backup.sh
```

The script verifies the initial state, version counts, exact historical values, restored system timestamps and source counts. The recorded run ended with both final PASS messages and cleanup of the three research schemas. The source counts were six articles and 72 revisions before and after; separate integration tests verify the pinned contents.

## Interpretation

System versioning is not a substitute for backups. History can be purged deliberately; a current-only dump is insufficient to reconstruct past database states. The history-aware logical dump recovered the tested history, but production backup policies require broader restoration and failure testing. These are isolated functional checks, not a backup performance benchmark.

Reference: [MariaDB system-versioned tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables).
