# Compression of real Wikipedia revision content

## Scope and protocol

- Recorded UTC: `2026-12-05 15:54:01.117442+00:00`; MariaDB `11.8.10-MariaDB-ubu2404`; Python `3.13.7`.
- Client `macOS-26.6.2-arm64-arm-64bit-Mach-O`; isolated schema `wikitimeportionresearch`, port 3307; buffer pool 128 MiB; secure_timestamp `NO`.
- Native column compression threshold 100 bytes; zlib level 6.
- Six articles, 72 revisions, 4,693,391 UTF-8 bytes; snapshot SHA-256 `7d4db713a8ac9bd201870558e75170493419710586d47978de1575cb0581d1a0`.
- Three builds per model, 6,480 timed lookups and 648 warm-up lookups; smoke run: 216 timed lookups and 216 warm-ups.
- Each build uses the same direct historical timestamp mapping, 66 historical and six current records, InnoDB DYNAMIC row format and logical schema.
- One INSERT per revision and one commit per article for all models. Import timing excludes DDL, validation and ANALYZE.
- Lookup timing includes database execution and complete decoded payload transfer, not correctness assertions. All 72 revision start times are queried; six refer to current rows.
- Build and lookup orders use the recorded seed. No controlled cold-cache or concurrent workload protocol.

## Models

- Plain: `LONGBLOB NOT NULL`, insert and retrieve original bytes.
- Native: `LONGBLOB COMPRESSED NOT NULL`, transparent column compression.
- Explicit: `LONGBLOB NOT NULL`, `COMPRESS()` at insertion and `UNCOMPRESS()` at retrieval.

## Results

Medians of three trial summaries; p95 is the median of per-trial nearest-rank p95s, not a pooled percentile. Allocation is `DATA_LENGTH + INDEX_LENGTH` after ANALYZE, not physical disk usage.

| Metric | Uncompressed | Native compression | Explicit COMPRESS() |
| --- | ---: | ---: | ---: |
| Import (ms) | 91.336 | 183.973 | 194.373 |
| Lookup median (ms) | 0.457 | 0.574 | 0.607 |
| Lookup p95 (ms) | 1.046 | 1.144 | 1.296 |
| Allocated KiB | 5,648 | 2,576 | 2,576 |
| SQL-visible payload bytes | 4,693,391 | 4,693,391 | 1,589,963 |

![Compression trade-offs](../docs/figures/compression-performance.svg)

### Per-trial results

| Trial | Model | Import ms | Lookup median / p95 ms | Allocated KiB |
| ---: | --- | ---: | ---: | ---: |
| 1 | Uncompressed | 84.181 | 0.426 / 0.979 | 5,648 |
| 1 | Native compression | 171.631 | 0.572 / 1.144 | 2,576 |
| 1 | Explicit COMPRESS() | 188.886 | 0.622 / 1.385 | 2,576 |
| 2 | Uncompressed | 91.581 | 0.457 / 1.046 | 5,648 |
| 2 | Native compression | 196.178 | 0.592 / 1.229 | 2,576 |
| 2 | Explicit COMPRESS() | 196.265 | 0.598 / 1.296 | 2,576 |
| 3 | Uncompressed | 91.336 | 0.475 / 1.316 | 5,648 |
| 3 | Native compression | 183.973 | 0.574 / 1.141 | 2,576 |
| 3 | Explicit COMPRESS() | 194.373 | 0.607 / 1.289 | 2,576 |

## Interpretation and limitations

- Both compressed models reduced the allocation estimate by 54.39% and 54.39% respectively.
- Explicit compression reduced SQL-visible payload bytes by 66.12%; its length includes the compression format overhead. Native compression exposes the original decoded length, so that number cannot quantify its physical compressed payload.
- Native and explicit compression increased median lookup latency by 25.6% and 32.7% and import duration by 101.4% and 112.8%.
- The native model had the same allocation estimate and lower observed import and lookup medians than explicit compression. Three builds do not establish statistical significance.
- The benchmark verified all content hashes, stored periods and every lookup. The offline generator checks recorded success flags, sample statistics and the pinned snapshot checksum; it does not rerun MariaDB.
- The six-article corpus and single-machine warm-read measurements do not establish general compression ratios, throughput, or performance at larger scales.
- WikiTime retains its existing bitemporal application schema; compression is an evaluated alternative, not a migration. The experimental tables are system-versioned, not the production bitemporal tables.

## Reproduction

Use the normal virtual environment and provision the isolated research schema if needed, as described in the [historical modelling report](historical_models_2026-12-04.md). Do not grant extra privileges on the application schema.

```bash
WIKITIME_DB_PORT=3307 python scripts/benchmark_compression.py \
  --trials 1 --repeats 1 --output results/compression_repeat_smoke.json
WIKITIME_DB_PORT=3307 python scripts/benchmark_compression.py \
  --trials 3 --repeats 10 --output results/compression_repeat_full.json
python scripts/report_compression.py
```

The generator intentionally reads the archived original full and smoke files, not the newly named repeat files. Choose unused filenames for repeated benchmarks.

- [Full raw evidence](compression_full.json)
- [Smoke raw evidence](compression_smoke.json)
- [Benchmark](../scripts/benchmark_compression.py)
- [Report generator](../scripts/report_compression.py)
