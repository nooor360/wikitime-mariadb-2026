# WikiTime research guide

WikiTime investigates what MariaDB system versioning provides automatically, what still requires application design, and how temporal storage affects retrieval, integrity and recovery. The application preserves Wikipedia edit time separately from the time MariaDB recorded the data. The research experiments evaluate alternatives without migrating the application schema.

## Explore the application

Start with the [quickstart](../README.md#2-quick-start-reproduce-from-a-fresh-clone). After bootstrap, the following route demonstrates the core temporal behavior without running any write experiments:

| Workspace | Example | Expected result |
| --- | --- | --- |
| Article | MariaDB, 2026-11-20 at 12:00 UTC | Revision 1386178565, editor GreenC bot |
| Timeline | MariaDB | Twelve saved revisions, newest first |
| Compare revisions | MariaDB, revisions 1386178565 and 1388606098 | Two source revisions, metadata and line-level differences; original wikitext available |
| System History | Native interval correction, 2020-04-01 | Original before the correction, Corrected after; three current intervals and four stored versions |
| SQL Explained | MariaDB, 2026-11-20 at 12:00 UTC | Parameterized validity lookup and matching revision |
| Correction Lab | 2026-11-20 at 12:00 UTC | Simulated editor typo before correction, authentic editor after correction; same validity period |

For boundary behavior, choose MariaDB at midnight on November 16, 2026 (before its first saved edit) and July 1, 2020 in the native interval lab (exclusive end). Both should report no applicable revision or interval in their respective views. Comparing a revision with itself produces no line changes; reverse chronological selections are rejected.

The main application uses 72 full-content revisions from six articles. The separate 19,507-record dataset contains revision metadata only. Synthetic rows used for performance, integrity and recovery experiments are neither additional Wikipedia revisions nor application records.

## What the experiments tell us

### Preserve the meaning of time before optimizing storage

The three-model comparison held the 72 source revisions constant. Replay preserves actual recording times but requires translation from source dates. Direct insertion assigns source timestamps to system history and loses the distinction between source validity and actual recording time. Bitemporal storage retains both clocks; all 72 source revisions are current *system* records at initial import, but each has its own application-time interval.

| Model | Import median | Lookup median | Allocated data/index estimate |
| --- | ---: | ---: | ---: |
| Automatic replay | 240.609 ms | 0.476 ms | 10,448 KiB |
| Direct historical insertion | 135.977 ms | 0.480 ms | 5,648 KiB |
| Bitemporal | 137.499 ms | 0.490 ms | 5,648 KiB |

The [historical modelling experiment](../results/historical_models_2026-12-04.md) compares complete import strategies: replay commits per revision, while the other two commit per article. The lookup medians are close and three builds do not establish significance. The reason to retain bitemporal modelling is semantic correctness, not a claim that it wins every benchmark. The direct model also leaves its last revision current beyond the pinned cutoff, unlike the bounded bitemporal intervals.

Native `UPDATE ... FOR PORTION OF` demonstrates a further benefit: MariaDB splits an existing application period into three current intervals and preserves the earlier unsplit version. The [range-query experiment](../results/system_time_ranges_2026-12-05.md) demonstrates why a half-open system window returns one version while an inclusive upper boundary returns four at the same correction instant. A range query can legitimately return multiple historical versions; a single-point lookup answers a different question.

### Partitioning depends on the query and history distribution

Two complementary synthetic sweeps vary history depth at 10,000 current rows and current population at four update rounds. The zero-history baseline and the five depth levels show current-scan speedups from 1.12x to 15.36x. The five population levels show 1.95x to 5.40x speedups, reaching 500,000 total versions per versioned table. At 100,000 current rows, the current aggregate took 115.760 ms unpartitioned and 21.419 ms partitioned, close to ordinary InnoDB's 21.250 ms. Ordinary InnoDB does not retain historical versions. The partitioned full-table update at that size still took 423.395 ms versus 79.094 ms in ordinary InnoDB. There is no established workload-wide break-even point.

The real-metadata yearly experiment answers a different question. Replay concentrated historical records in one history-end year, while backdating distributed them across 26. In a separate instrumented run, direct yearly and direct unpartitioned models returned six current rows, but read 6 and 19,507 rows respectively. The historical median row count remained 1,032.5 in both; median page accesses were 79 versus 15.5. Yearly partitions are therefore useful for the tested current scan but do not consistently improve historical lookups. The counters are observed table-access rows and buffer-pool page accesses, not physical disk reads.

See the [history-depth sweep](../results/partition_crossover_2026-12-05.md), [zero-history baseline](../results/partition_zero_history_2026-12-05.md), [population sweep](../results/partition_population_scaling_2026-12-05.md), [yearly partitions](../results/yearly_partitions_2026-12-05.md) and [actual execution plans](../results/runtime_plans_2026-12-05.md). The two synthetic sweeps are not a full factorial design and should not be combined into a universal scaling law.

### Compression exchanges processing cost for storage

On 72 full-content revisions, both native column compression and explicit SQL compression reduced estimated data/index allocation from 5,648 to 2,576 KiB (54.39%). Median lookups increased from 0.457 ms to 0.574 and 0.607 ms, respectively. All content hashes matched. Native compression retained transparent SQL reads, whereas explicit compression required decoding at retrieval. Native compression is a candidate for storage-sensitive deployments, not an implemented migration. See [compression measurements](../results/compression_2026-12-05.md).

### Native versioning replaces explicit archival logic, not every design choice

Native system versioning, explicit application-managed auditing and trigger-maintained auditing all retained 60,000 versions per full build and preserved tested rollback and deletion-gap semantics. Native committed updates took 29.079 ms versus 24.471 ms for manual and 35.098 ms for trigger auditing. Native full-history scans were faster, but its current scans were slower than both explicit-history models. Ordinary InnoDB retained no history. These single-writer results do not establish a universal winner. See the [audit-history experiment](../results/audit_history_2026-12-06.md).

### History retention does not replace integrity controls or backups

Directly imported system-time history can overlap. The [overlap probe](../results/temporal_overlap_2026-12-05.md) observed two matches at one system instant. Native application-time `WITHOUT OVERLAPS` rejects conflicting periods in the separate application-time probe. The [two-session experiment](../results/concurrent_integrity_2026-12-05.md) reproduced the check-then-write race in all three unguarded trials; the native constraint and logical-key locking prevented overlaps in all twelve protected full-run cases. Key locking depends on every writer obeying the protocol. These safeguards are not installed on the main application table.

The [transaction lifecycle experiment](../results/transaction_lifecycle_2026-12-05.md) found that rollback retained no aborted version, committed deletion preserved earlier history, and reinsertion created a new version while retaining the deletion gap. The [backup and retention experiment](../results/retention_backup_2026-12-05.md) found that a default logical dump restored only the current row with a new start time, whereas `--dump-history` restored all three versions and their exact system timestamps. Purging history removes evidence; versioning alone cannot recover lost storage or replace tested backups.

## Evidence and reproduction

The following map connects each research question to its implementation and measurements. Follow the individual reports for full commands, permissions, parameters and limitations. The SQL files numbered 01–13 are also listed in the [README experiment index](../README.md#6-actual-experiments-and-findings).

| Topic | Implementation | Results and evidence |
| --- | --- | --- |
| Automatic history and timestamp trap | [SQL 01](../sql/01_system_time_demo.sql), [SQL 09](../sql/09_temporal_limitations_readonly.sql) | [Timestamp and boundary report](../results/temporal_limitations_2026-12-01.md) |
| Bitemporal corrections | [SQL 04](../sql/04_bitemporal_correction_lab.sql), [SQL 05](../sql/05_bitemporal_correction_results.sql) | [Guided correction demonstration](../README.md#try-the-correction-experiment) |
| Native interval splitting and range queries | [SQL 10](../sql/10_native_portion_lab.sql), [SQL 11](../sql/11_native_portion_queries.sql), [SQL 13](../sql/13_system_time_ranges.sql) | [Interval guide](native_portion_lab.md), [range report](../results/system_time_ranges_2026-12-05.md) |
| History growth and allocation | [SQL 06](../sql/06_history_growth_lab.sql), [SQL 07](../sql/07_storage_measurements.sql) | [Storage report](../results/history_growth_2026-12-01.md) |
| Current/history partition selection | [SQL 08](../sql/08_system_time_partition_lab.sql) | [Partitioning report](../results/system_time_partitioning_2026-12-01.md) |
| Historical import models | [Benchmark](../scripts/benchmark_historical_models.py) | [Report](../results/historical_models_2026-12-04.md) |
| Temporal scaling | [Benchmark](../scripts/benchmark_temporal.py) | [Original benchmark](../results/temporal_performance_2026-12-03.md), [history depth](../results/partition_crossover_2026-12-05.md), [zero history](../results/partition_zero_history_2026-12-05.md), [population](../results/partition_population_scaling_2026-12-05.md) |
| Yearly partitions and actual plans | [Benchmark](../scripts/benchmark_yearly_partitions.py) | [Yearly report](../results/yearly_partitions_2026-12-05.md), [runtime report](../results/runtime_plans_2026-12-05.md) |
| Compression | [Benchmark](../scripts/benchmark_compression.py) | [Report](../results/compression_2026-12-05.md) |
| Audit-history alternatives | [Benchmark](../scripts/benchmark_audit_history.py) | [Report](../results/audit_history_2026-12-06.md) |
| Overlap and concurrency | [Overlap probe](../scripts/overlap_probe.py), [concurrency probe](../scripts/concurrent_integrity.py) | [Overlap report](../results/temporal_overlap_2026-12-05.md), [concurrency report](../results/concurrent_integrity_2026-12-05.md) |
| Transaction recovery and retention | [SQL 12](../sql/12_transaction_lifecycle.sql), [backup script](../scripts/retention_backup.sh) | [Lifecycle report](../results/transaction_lifecycle_2026-12-05.md), [retention report](../results/retention_backup_2026-12-05.md), [raw transcript](../results/retention_backup_2026-12-05.txt) |

For a complete beginner walkthrough, see the [SQL tutorial](sql_tutorial.md). To run just the range-query example after bootstrap, use the repository root:

```bash
docker compose cp sql/13_system_time_ranges.sql db:/tmp/13_system_time_ranges.sql
docker compose exec db mariadb --protocol=TCP -h 127.0.0.1 \
  -u wikitime_loader -p --abort-source-on-error \
  -e "SOURCE /tmp/13_system_time_ranges.sql"
```

Enter the private loader password. Expected final counts: half-open 1, closed 4, current 3, all versions 4. This uses the local interval lab's actual checkpoints and does not change any rows. Use a disposable database for write experiments, and follow the linked report's specific prerequisites. The general performance benchmark creates uniquely named scratch tables in `wikitime`; the audit-history experiment uses `wikitimeauditresearch`, and the other live benchmark families use `wikitimeportionresearch`. The retention experiment creates three separate temporary schemas. Never purge the application history or delete its Docker volume to run these experiments.

## Three levels of verification

| Level | What it establishes | What it does not establish |
| --- | --- | --- |
| Application regression suite | 63 snapshot, database, Streamlit and setup/import checks (including 17 isolated UI edge-case tests and 24 isolated setup/import tests); fresh setup and repeat bootstrap | Production reliability or all possible UI behavior |
| Archived evidence regeneration | Nine report generators reproduce committed results; the original benchmark plot script also regenerates its figures from stored samples | A new execution of the full benchmark |
| Live research smoke runs | Six research families execute on independent Ubuntu CI jobs, with scratch cleanup and application regression checks | Reproduction of all full-scale timings, or production reliability |

In addition to these three levels, the [selected full-size replication workflow](../.github/workflows/research-replication.yml) repeats eight published workload configurations on independent Linux runners. [Run 1](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47685632205) passed all eight jobs. The [independent replication report](../results/linux_replication_2026-12-06.md) compares original and new observations, links the archived JSON and environment records, and explains the limits of cross-machine timing comparisons. The standard verification workflow includes a separate standalone-probe step for native interval splitting, overlap, transaction lifecycle and retention/backup restoration. Consult the corresponding run logs for results; a workflow definition alone does not establish a successful execution.

Offline regeneration from the repository root (no database required by the generators):

```bash
for script in scripts/report_*.py; do
  python "$script" || exit 1
done
python scripts/plot_temporal_benchmark.py
python scripts/verify_linux_replication.py
git diff --exit-code
```

Run the commands in a clean checkout with a supported Python version; the generators read the archived evidence, not newly named repeat files. Fresh Linux verification and live smoke execution are recorded in [workflow run 27](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47592067060) and implemented in [verify.yml](../.github/workflows/verify.yml). Full experiments retain their original environment, raw observations and measurement limitations in their reports.
