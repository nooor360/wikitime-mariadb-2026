# Native system versioning versus explicit audit history

## Scope and method

- Recorded UTC: `2026-12-06T01:04:35.779583+00:00` (full), `2026-12-06T01:04:20.355509+00:00` (smoke).
- MariaDB `11.8.10-MariaDB-ubu2404`; Python `3.13.7`; client `macOS-26.6.2-arm64-arm-64bit-Mach-O`; InnoDB buffer pool 128 MiB.
- Synthetic 256-byte ASCII payloads; a single writer; one committed transaction per full-table increment. The six articles and 72 full-content Wikipedia revisions are not part of this workload.
- Ordinary InnoDB retains only current rows. Manual history copies old rows with `INSERT ... SELECT` before each update or delete in the same transaction. The trigger model uses row-level BEFORE UPDATE and BEFORE DELETE triggers; its application supplies the new start timestamp on updates. Native system versioning retains prior rows automatically.
- Explicit history queries combine current and historical rows with `UNION ALL` and half-open time predicates; native queries use `FOR SYSTEM_TIME`. UTC checkpoints are sampled after commits, not transaction-precise or concurrent timestamp tests.
- Each full build inserts 10,000 rows, increments every row five times, and measures 20 samples per query after three warm-ups. Model and query order are shuffled with seed 20261206. Allocation is measured before the lifecycle test.
- Full: 12 builds, 1,020 timed reads, 60 committed update measurements. Smoke: 4 builds, 51 timed reads, 8 update measurements.
- The benchmark checks row identities, payloads, counts and value sums, historical scan/point results at every checkpoint, and all timed query results. The offline report generator verifies archived counts, flags, DDL, checkpoint order and sample statistics; it does not rerun MariaDB.

## Measured results

Timing entries are medians of three trial medians (milliseconds), except initial insertion, which is the median of three single-build measurements. Allocation is the median of estimated data plus index bytes converted to MiB.

| Metric | Ordinary | Manual | Trigger | Native |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial insertion (ms) | 108.921 | 130.592 | 138.600 | 111.005 |
| Committed full-table update (ms) | 6.731 | 24.471 | 35.098 | 29.079 |
| Current aggregate scan (ms) | 0.882 | 0.966 | 0.976 | 4.792 |
| Current point lookup (ms) | 0.261 | 0.339 | 0.337 | 0.347 |
| Full-history aggregate (ms) | N/A | 7.662 | 7.668 | 4.385 |
| Initial-state AS OF scan (ms) | N/A | 5.360 | 5.395 | 6.928 |
| Initial-state AS OF point (ms) | N/A | 0.391 | 0.381 | 0.370 |
| Allocation estimate (MiB) | 3.516 | 29.062 | 29.062 | 28.547 |

![Audit history latency comparison](../docs/figures/audit-history-latency.svg)

### Variability and pooled descriptive statistics

Each row pools raw samples across the three builds of one model. Sample standard deviation uses n−1; p95 is nearest-rank. Trial-median range describes between-build variation, not a confidence interval. Pooled means and percentiles are not medians of trial summaries and repeated samples are not independent builds.

| Model | Measurement | Samples | Mean ms | Sample SD ms | P95 ms | Trial-median range ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary InnoDB | Committed full-table update | 15 | 6.749 | 0.187 | 7.289 | 6.694–6.773 |
| Ordinary InnoDB | Current aggregate scan | 60 | 0.892 | 0.058 | 0.985 | 0.862–0.901 |
| Ordinary InnoDB | Current point lookup | 60 | 0.272 | 0.037 | 0.328 | 0.257–0.292 |
| Manual audit | Committed full-table update | 15 | 25.685 | 4.854 | 37.286 | 23.028–24.504 |
| Manual audit | Current aggregate scan | 60 | 1.049 | 0.162 | 1.363 | 0.964–1.118 |
| Manual audit | Current point lookup | 60 | 0.341 | 0.074 | 0.439 | 0.334–0.343 |
| Manual audit | Full-history aggregate | 60 | 8.230 | 1.659 | 9.472 | 7.523–8.413 |
| Manual audit | Initial-state AS OF scan | 60 | 5.747 | 0.635 | 6.856 | 5.269–6.232 |
| Manual audit | Initial-state AS OF point | 60 | 0.404 | 0.091 | 0.563 | 0.386–0.431 |
| Trigger audit | Committed full-table update | 15 | 38.495 | 7.096 | 58.879 | 34.114–41.099 |
| Trigger audit | Current aggregate scan | 60 | 1.084 | 0.212 | 1.527 | 0.962–1.240 |
| Trigger audit | Current point lookup | 60 | 0.343 | 0.078 | 0.497 | 0.329–0.390 |
| Trigger audit | Full-history aggregate | 60 | 8.250 | 0.781 | 9.330 | 7.555–9.258 |
| Trigger audit | Initial-state AS OF scan | 60 | 5.962 | 0.816 | 7.140 | 5.225–6.859 |
| Trigger audit | Initial-state AS OF point | 60 | 0.409 | 0.082 | 0.555 | 0.380–0.482 |
| Native versioning | Committed full-table update | 15 | 29.794 | 4.513 | 36.675 | 28.098–33.032 |
| Native versioning | Current aggregate scan | 60 | 5.239 | 1.221 | 7.128 | 4.716–4.850 |
| Native versioning | Current point lookup | 60 | 0.350 | 0.071 | 0.513 | 0.333–0.353 |
| Native versioning | Full-history aggregate | 60 | 4.629 | 0.629 | 6.062 | 4.355–4.401 |
| Native versioning | Initial-state AS OF scan | 60 | 7.236 | 0.796 | 9.415 | 6.891–6.955 |
| Native versioning | Initial-state AS OF point | 60 | 0.392 | 0.125 | 0.570 | 0.353–0.380 |

## Correctness and trade-offs

- Before lifecycle checks each history-retaining full build stores 60,000 versions, including 10,000 current rows. Ordinary InnoDB stores 10,000 current rows only. All 16 builds passed the recorded rollback and deletion/restoration assertions; all 12 history-retaining builds also preserved the historical deletion gap.
- Native committed updates took 29.079 ms versus 35.098 ms for triggers and 24.471 ms for explicit manual auditing. The set-based manual history copy was faster than native in this workload; triggers were slower.
- Native full-history aggregate scans took 4.385 ms versus 7.662 ms for manual history. Current aggregate scans were slower with native history (4.792 versus 0.966 ms). Initial-state scans also favored the two explicit history models. Point lookup medians were close.
- Native versioning removes explicit archival DML, separate history-table maintenance, and hand-written union queries for these operations. The manual approach depends on every writer obeying the archival protocol. The trigger model automates the copy but still requires timestamp handling and trigger definitions. Native versioning does not replace application validity, backups or integrity policy.
- This is a single-machine, single-writer, warm-up-based synthetic workload. Query plans, index layouts and statement counts differ by model. Allocation figures are estimates, not physical file sizes; the identical payload is not representative of Wikipedia text. No significance, universal performance advantage, production throughput or concurrent safety follows from these three builds.

## Reproduction

After normal WikiTime bootstrap, an administrator provisions the separate research schema (check that the existing loader account uses host `%`):

```sql
CREATE DATABASE IF NOT EXISTS wikitimeauditresearch;
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, TRIGGER
ON wikitimeauditresearch.* TO 'wikitime_loader'@'%';
```

No application-schema privileges or global settings need changing. The benchmark requires the normal local environment, port 3307 and a new output filename. It creates and removes uniquely named scratch tables in this dedicated schema.

```bash
WIKITIME_DB_PORT=3307 python scripts/benchmark_audit_history.py \
  --rows 10000 --rounds 5 --trials 3 --repeats 20 --warmups 3 \
  --output results/audit_history_repeat.json

python scripts/report_audit_history.py
```

The report command regenerates the published report and figure from the original evidence, not the repeat. Raw files: [full](audit_history_full.json), [smoke](audit_history_smoke.json). Implementation: [benchmark](../scripts/benchmark_audit_history.py).
