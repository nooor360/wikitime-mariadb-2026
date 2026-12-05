# Concurrent application-time integrity

## Scope and protocol

- Recorded UTC: `2026-12-05T17:38:53.848940+00:00` (full run); `2026-12-05T17:38:23.894984+00:00` (smoke run).
- MariaDB `11.8.10-MariaDB-ubu2404`; Python `3.13.7`; port 3307.
- Two independent InnoDB connections in the isolated research schema `wikitimeportionresearch`.
- `READ COMMITTED`; session lock wait timeout 2 seconds; session system-time viewpoint `DEFAULT`.
- Synthetic application-time intervals only: A = [2020-01-01, 2020-04-01), B = [2020-03-01, 2020-06-01).
- One smoke trial and three full trials, each with five transaction scenarios.
- In the unguarded case, both sessions check before either inserts; A commits, then B inserts using its stale check.
- In protected cases, A stays open during the entire first B attempt. B rolls back its failed transaction and retries after A commits or rolls back.
- The key-lock model locks a pre-existing logical-key row with `SELECT ... FOR UPDATE` before checking and inserting.

## Results

| Scenario | First B attempt | B retry after A ends | Cases with overlap |
| --- | --- | --- | ---: |
| Preflight only | Committed after A commits | Not applicable | 3/3 |
| Native constraint / A commits | Timeout 1205 | Duplicate key 1062 | 0/3 |
| Native constraint / A rolls back | Timeout 1205 | Committed | 0/3 |
| Key lock / A commits | Timeout 1205 | Application rejects overlap | 0/3 |
| Key lock / A rolls back | Timeout 1205 | Committed | 0/3 |

All 12 protected full-run cases preserved non-overlapping intervals. Both sequential positive controls succeeded in every protected case (24/24 control writes): an adjacent interval for the same key and overlapping dates for a distinct key. The smoke run reproduced all five outcomes and eight control writes.

## Observed timing

Medians of the three full-trial elapsed measurements, in milliseconds. First attempts intentionally time out; these are not throughput or normal latency comparisons.

| Protected scenario | First B attempt (ms) | Retry (ms) |
| --- | ---: | ---: |
| native / commit | 2009.121 | 2.490 |
| native / rollback | 2009.350 | 3.382 |
| key_lock / commit | 2008.027 | 2.775 |
| key_lock / rollback | 2009.574 | 4.942 |

## Interpretation and limitations

- An application preflight alone has a check-then-write race even under READ COMMITTED. The experiment explicitly schedules both checks before writes.
- The native `UNIQUE KEY (article_id, validity WITHOUT OVERLAPS)` constraint prevented conflicting inserts in this protocol. A timeout does not itself establish a permanent constraint violation: after A rolled back, B could commit on retry.
- Explicit locking serialized the logical-key validation protocol. It depends on all writers taking the same pre-existing key lock and retaining it until commit or rollback; bypassing the protocol is not prevented by the plain table.
- Positive controls were sequential, not a demonstration of parallel throughput across distinct keys. These schedules do not establish fairness, deadlock rates, behavior under other isolation levels, or production performance.
- The experiment uses scratch application-time tables, not the application bitemporal schema or manually imported system-time history. No application migration is implied. Scratch cleanup is recorded as successful.
- The offline generator validates recorded outcomes and session metadata, not a fresh database execution.

## Reproduction

Use the normal virtual environment and provision the isolated research schema as described in the [historical modelling report](historical_models_2026-12-04.md). Use unused output filenames.

```bash
WIKITIME_DB_PORT=3307 python scripts/concurrent_integrity.py \
  --trials 1 --output results/concurrent_integrity_repeat_smoke.json
WIKITIME_DB_PORT=3307 python scripts/concurrent_integrity.py \
  --trials 3 --output results/concurrent_integrity_repeat_full.json
python scripts/report_concurrent_integrity.py
```

The report generator reads the original archived evidence, not the newly named repeat files.

- [Full raw evidence](concurrent_integrity_full.json): SHA-256 `1dc4782ed405ea6e891929835bd7cd4a9665a04d064512d58a48b1e279a06540`.
- [Smoke raw evidence](concurrent_integrity_smoke.json): SHA-256 `b0c55297d881b5a29ad7fa7ab364d0a1f601df9d879596976a889c0c25a287fe`.
- [Experiment implementation](../scripts/concurrent_integrity.py).
- [Report generator](../scripts/report_concurrent_integrity.py).
