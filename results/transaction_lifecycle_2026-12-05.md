# Transaction rollback, deletion and historical recovery

## Scope and reproduction

- MariaDB `11.8.10-MariaDB-ubu2404`, research schema `wikitimeportionresearch`, primary Docker instance (port 3307).
- Recorded server time: `2026-12-05 16:04:14.132500` UTC; session time zone UTC; `system_versioning_asof = DEFAULT`.
- One synthetic row in an InnoDB table declared `WITH SYSTEM VERSIONING`. This is a system-time experiment, not a modification to the bitemporal Wikipedia application tables.
- The values below are transcribed from the successful December 5 MariaDB console run. The SQL script contains executable assertions and is the reproduction mechanism.

From the repository root, with the primary container running and the isolated research schema already provisioned:

```bash
docker cp sql/12_transaction_lifecycle.sql wikitime-db-1:/tmp/12_transaction_lifecycle.sql
docker exec -it wikitime-db-1 mariadb -u root -p --abort-source-on-error \
  -e "SOURCE /tmp/12_transaction_lifecycle.sql"
```

The administrator account is used for the isolated experiment; no additional permissions on the application schema are required. The script refuses to reuse an existing scratch table, so a failed run may require inspection before retrying. It removes its own scratch table only on success. Use a disposable research environment for independent reproduction.

## Observed transaction states

| Stage | Current rows | All versions | Current label |
| --- | ---: | ---: | --- |
| Insert and commit | 1 | 1 | Original |
| Update and commit | 1 | 2 | Updated |
| Update and rollback | 1 | 2 | Updated |
| Delete and commit | 0 | 2 | None |
| Restore recovered value and commit | 1 | 3 | Updated |

The uncommitted value `RolledBack` was visible inside the updating transaction, but zero versions containing that value remained after rollback. Following deletion, a historical `AS OF` query returned exactly one row with the value `Updated`. Reinsertion restored that value as a new version, rather than altering the older history.

## Observed system-time history

All timestamps are UTC. The final row's end is MariaDB's active-version sentinel, not a predicted future event.

| Label | ROW_START | ROW_END |
| --- | --- | --- |
| Original | 2026-12-05 16:04:14.194879 | 2026-12-05 16:04:14.253570 |
| Updated | 2026-12-05 16:04:14.253570 | 2026-12-05 16:04:14.365114 |
| Updated | 2026-12-05 16:04:14.478680 | 2106-02-07 06:28:15.999999 |

The deletion gap is 113.566 ms in this run. It is an observed interval (including deliberate sleeps), not a latency or throughput benchmark. System timestamps are the recorded row boundaries, not independent measurements of commit completion times.

## Seven historical viewpoints

| Viewpoint | UTC time on 2026-12-05 | Matching rows | Label |
| --- | --- | ---: | --- |
| Before insert | 16:04:14.139293 | 0 | None |
| Insert boundary | 16:04:14.194879 | 1 | Original |
| Update boundary | 16:04:14.253570 | 1 | Updated |
| Rolled-back viewpoint | 16:04:14.310808 | 1 | Updated |
| Delete boundary | 16:04:14.365114 | 0 | None |
| Deleted gap | 16:04:14.424184 | 0 | None |
| Restore boundary | 16:04:14.478680 | 1 | Updated |

All seven checks passed, including inclusive starts and exclusive ends. The source counts were six articles and 72 revisions before and after the experiment. Counts alone do not prove content integrity; the separate snapshot integration tests provide broader checks.

Final server output:

```text
PASS: lifecycle, rollback, recovery and seven AS OF checks; scratch table removed
```

## Interpretation and limitations

System versioning preserved committed history and did not retain the aborted update in this isolated test. Ordinary deletion did not erase the earlier committed versions, and restoring a value created a new version while retaining the historical gap. This does not imply recovery after destructive DDL, history purging, disk loss or backup failure. Backup and retention behavior requires separate experiments. No concurrent transactions, crash recovery or performance comparisons were tested here.

[Reproducible SQL experiment](../sql/12_transaction_lifecycle.sql)
