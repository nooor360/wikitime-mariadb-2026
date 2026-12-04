# Historical timestamp modelling comparison

## Experiment and reproduction

- Evidence timestamp (UTC): `2026-12-04 22:51:12.801637+00:00`.
- MariaDB: `11.8.10-MariaDB-ubu2404`; Python: `3.13.7`.
- Platform: `macOS-26.6.2-arm64-arm-64bit-Mach-O`.
- InnoDB buffer pool: 134217728 bytes; secure_timestamp: `NO`.
- Source: six articles, 72 pinned revisions; cutoff `2026-11-30 00:00:00`.
- Snapshot SHA-256: `7d4db713a8ac9bd201870558e75170493419710586d47978de1575cb0581d1a0`.
- Three builds per model; 6,480 measured lookups and 1,296 warm-up lookups across nine builds.
- Raw evidence: [historical_models_full.json](historical_models_full.json). Smoke run: [historical_models_smoke.json](historical_models_smoke.json).

Run from the repository root with the usual virtual environment and `.env`.
On the local primary MariaDB server, an administrator must first provision the isolated research schema:

```sql
CREATE DATABASE IF NOT EXISTS wikitimeportionresearch;
GRANT SELECT, INSERT, UPDATE, CREATE, DROP ON wikitimeportionresearch.* TO 'wikitime_loader'@'%';
```

The grant assumes the existing loader account has host `%`; check the account first.
No privileges on the original `wikitime` schema need to change. The research script drops only the scratch tables it creates.

```bash
WIKITIME_DB_PORT=3307 python scripts/benchmark_historical_models.py \
  --trials 3 --repeats 5 --output results/historical_models_repeat.json
```

To regenerate the published report and figure from the original evidence:

```bash
python scripts/report_historical_models.py
```

To report the repeat without overwriting published evidence, use a separate output root (macOS/Linux):

```bash
repeat_dir=$(mktemp -d)
mkdir -p "$repeat_dir/data" "$repeat_dir/results"
cp data/wiki_snapshot.json "$repeat_dir/data/"
cp results/historical_models_repeat.json results/historical_models_smoke.json "$repeat_dir/results/"
python scripts/report_historical_models.py --root "$repeat_dir" \
  --input "$repeat_dir/results/historical_models_repeat.json"
echo "Repeat report and chart: $repeat_dir"
```

## Model semantics

| Model | Wikipedia edit dates | System time | Current / history rows |
| --- | --- | --- | ---: |
| Automatic replay | Stored as source metadata; original-date AS OF requires translation | Actual replay times | 6 / 66 |
| Direct insertion | Backfilled into system-time periods | Historical edit dates, not actual import dates | 6 / 66 |
| Bitemporal | Separate application validity intervals | Actual database recording time | 72 / 0 |

Each model uses the same article identifiers, revision identifiers, metadata and content. The script validates content hashes, all row counts, source timestamps, temporal continuity where applicable and lookups at revision starts and midpoints. Replay lookups use a mapping from the source revision to its recorded system timestamp; the benchmark does not include mapping construction or lookup overhead. Direct insertion and bitemporal lookups use the original source dates within the pinned coverage.

## Measured results

All values below are medians of the three per-trial summaries. p95 is the median of the three within-trial p95 values, not the pooled p95.

| Model | Import (ms) | Lookup median (ms) | Lookup p95 (ms) | Data + index estimate (KiB) |
| --- | ---: | ---: | ---: | ---: |
| Automatic replay | 240.609 | 0.476 | 1.129 | 10448.000 |
| Direct insertion | 135.977 | 0.480 | 1.361 | 5648.000 |
| Bitemporal | 137.499 | 0.490 | 1.310 | 5648.000 |

![Historical model measurements and trial variation](../docs/figures/historical-models.svg)

### Individual trials

| Model | Trial | Import (ms) | Lookup median (ms) | Lookup p95 (ms) | Storage estimate (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Automatic replay | 1 | 185.496 | 0.476 | 1.195 | 10768.000 |
| Automatic replay | 2 | 306.811 | 0.479 | 1.129 | 7376.000 |
| Automatic replay | 3 | 240.609 | 0.471 | 1.097 | 10448.000 |
| Direct insertion | 1 | 135.977 | 0.480 | 1.384 | 5648.000 |
| Direct insertion | 2 | 136.439 | 0.502 | 1.361 | 5648.000 |
| Direct insertion | 3 | 134.582 | 0.453 | 1.135 | 5648.000 |
| Bitemporal | 1 | 135.003 | 0.506 | 1.357 | 5648.000 |
| Bitemporal | 2 | 137.499 | 0.490 | 1.310 | 5648.000 |
| Bitemporal | 3 | 157.992 | 0.484 | 1.200 | 5648.000 |

### Interpretation and design decision

In this workload, bitemporal import duration was 42.85% lower than replay and 1.12% higher than direct insertion at the median. Replay commits each revision separately, whereas the other strategies commit per article; this is a comparison of complete loading strategies, not isolated SQL execution speeds.

WikiTime retains bitemporal modelling because historical validity and the time of database recording answer different questions. Direct insertion is useful when edit dates are intentionally treated as system dates; replay preserves the import sequence but needs a translation to recover original calendar-time revisions. A bitemporal initial import has 72 current system rows, each describing a distinct historical application interval, not 72 simultaneously valid revisions. The native interval correction lab separately demonstrates how subsequent corrections create system history.

### Limitations

The experiment uses a small recent pinned dataset, three trial builds, one local server and warm queries. It is not a statistical significance test or a universal ranking. Storage values are InnoDB data/index metadata estimates rather than physical disk consumption. The direct model leaves its last revision system-current beyond the snapshot cutoff, whereas bitemporal validity is bounded by the cutoff. The benchmark does not establish a multi-year partition distribution or large-scale crossover. Those require separate experiments.

The comparison benchmark is independent of the existing 19-test regression suite. Fresh-install CI verification of the application does not by itself reproduce these timings.
