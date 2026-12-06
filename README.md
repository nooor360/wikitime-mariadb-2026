A project for area 3, "System-versioned tables: history for free" for the [MariaDB student database projects, 2026-09](https://mariadb.org/bachelor_hackathon_2026-09/).

# WikiTime: A Bitemporal Wikipedia Time Machine

[![WikiTime verification](https://github.com/nooor360/wikitime-mariadb-2026/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/nooor360/wikitime-mariadb-2026/actions/workflows/verify.yml)

**An interactive, reproducible MariaDB 11.8 tutorial using real Wikipedia revisions.**

WikiTime lets a user choose a Wikipedia article and UTC date to view a saved historical revision. It then goes further: a controlled correction shows how the *same* Wikipedia-valid revision can have two different answers depending on **when MariaDB knew about the data**.

The project demonstrates `WITH SYSTEM VERSIONING`, `FOR SYSTEM_TIME ALL`, `FOR SYSTEM_TIME AS OF`, `FOR SYSTEM_TIME FROM ... TO`, `FOR SYSTEM_TIME BETWEEN ... AND`, `PERIOD FOR`, `UPDATE FOR PORTION OF`, and `PARTITION BY SYSTEM_TIME`. It includes pinned source data, thirteen SQL files, a six-page Streamlit workspace, 63 automated tests covering database behavior, snapshot integrity, application behavior, setup and importing, and reports based on actual observed results.

## Start here

| Goal | Where to start |
| --- | --- |
| Install and run WikiTime | [Quick start](#2-quick-start-reproduce-from-a-fresh-clone) |
| Explore the two clocks in the app | [Guided demonstration](#3-guided-demonstration-six-workspace-pages) |
| Learn temporal SQL step by step | [SQL tutorial](docs/sql_tutorial.md) and [copyable SQL](#5-copyable-sql-the-two-clocks) |
| Understand the research results and design decisions | [Research guide and synthesis](docs/research_guide.md) |
| Reproduce experiments | [SQL experiment index](#6-actual-experiments-and-findings) and [research evidence map](docs/research_guide.md#evidence-and-reproduction) |
| Verify the application and research | [Automated verification](#7-automated-test-coverage) |

### Try one historical question

After the [one-command setup](#one-command-setup), open the Article page,
choose **MariaDB**, and set **November 20, 2026 at 12:00 UTC**.
The saved revision is **1386178565**, edited by **GreenC bot**.
Open Correction Lab to see how the same validity date can have different
answers at two database recording times. The [SQL tutorial](docs/sql_tutorial.md)
reproduces these questions directly in MariaDB, with expected results.

## 1. Research questions and the two clocks

| Question | Clock | How it is answered |
| --- | --- | --- |
| Which saved Wikipedia revision applied on November 20, 2026? | **Wikipedia application/valid time** | `valid_from <= selected_time AND valid_to > selected_time` |
| What editor did our database believe before a correction? | **MariaDB system time** | `FOR SYSTEM_TIME AS OF TIMESTAMP ...` |
| What previous values did MariaDB keep after an update? | **Full system history** | `FOR SYSTEM_TIME ALL` and `ROW_START` / `ROW_END` |
| Can historical rows be separated from current ones? | **System-time partitioning** | `PARTITION BY SYSTEM_TIME` and `EXPLAIN PARTITIONS` |
| What storage cost accompanies retained history? | **Storage allocation** | Controlled versioned-versus-ordinary InnoDB experiment |

**Critical timestamp distinction:** importing a Wikipedia edit from November into MariaDB in December does **not** make MariaDB's generated `ROW_START` a November timestamp. The original source edit time belongs in the **application-time period**. MariaDB system time represents when the *local database* recorded and later changed its knowledge. [Experiment 09 proves this trap](results/temporal_limitations_2026-12-01.md).

## Key findings at a glance

| Question | Measured answer (MariaDB 11.8.10) |
| --- | --- |
| Can import timestamps substitute for Wikipedia edit dates? | No: the same historical question returned **1 valid-time row versus 0 system-time rows**. [Evidence](results/temporal_limitations_2026-12-01.md) |
| Does versioning retain changes automatically? | Three update rounds on 1,000 records retained **4,000 total versions**, including 3,000 superseded ones. [Evidence](results/history_growth_2026-12-01.md) |
| What did retention cost in the initial run? | **8 MiB** additional InnoDB disk allocation; this is one workload, not a general overhead ratio. [Evidence](results/history_growth_2026-12-01.md) |
| Can current queries avoid history partitions? | Yes, for the tested query: the optimizer selected only `p_current`; an all-history query selected both partitions. No latency gain was measured in this experiment. [Evidence](results/system_time_partitioning_2026-12-01.md) |

### Performance at scale

A controlled benchmark on MariaDB 11.8.10 compared
ordinary, system-versioned and partitioned InnoDB tables.

Each versioned table retained 110,000 versions, including
100,000 historical versions, across three fresh trial builds.

| Operation | Ordinary | Versioned | Partitioned |
| --- | ---: | ---: | ---: |
| Current aggregate scan | 1.542 ms | 12.078 ms | 1.563 ms |
| Committed update of 10,000 rows | 7.547 ms | 48.545 ms | 37.076 ms |

Values are medians of the three trial medians.

System-time partitioning reduced current aggregate scan
latency by approximately 87.1% (7.73x speedup) relative
to the unpartitioned versioned table in this workload.

EXPLAIN PARTITIONS confirmed that current scans selected
only `p_current`. Full-history aggregate scans accessed both partitions.

Partitioning did not consistently accelerate historical
queries or updates, and it did not remove the storage cost
of retaining history.

The experiment includes 720 measured reads, 90 committed
update measurements, exact correctness assertions and
preserved raw results. These are workload-specific
measurements, not universal performance guarantees.

[Full experimental report](results/temporal_performance_2026-12-03.md)
· [Reproduction protocol](docs/temporal_benchmark_protocol.md)
· [Benchmark implementation](scripts/benchmark_temporal.py)


![Current aggregate and committed update latency, with three trial medians](docs/figures/current-and-update.svg)

![Historical read latency and storage metadata estimates](docs/figures/history-and-storage.svg)

The bars summarize the three trial builds; the dots show individual trial values, not confidence intervals. Figures are generated directly from the preserved full-run JSON with `python scripts/plot_temporal_benchmark.py` (no additional dependencies or database access). Different panels have separate scales.

### Real historical metadata and yearly system-time partitioning

An optional pinned dataset contains 19,507 accessible Wikipedia revision
metadata records across six articles (2001–2026), separate from the
72 full-content quickstart revisions. Nine experimental builds and
2,790 timed queries compare automatic replay, direct yearly insertion
and direct unpartitioned insertion. All builds retained six current and
19,501 historical records.

Direct backdating populated 26 history-end years; replay populated one.
For the direct model, yearly partitioning yielded an 8.82x current-read
speedup, but increased allocated storage estimates by 67.0% and
historical lookup median latency by 18.3%. Import timings also
reflect different commit batching. These are single-machine measurements,
not universal performance guarantees.

![Exact yearly history distribution](docs/figures/yearly-partition-distribution.svg)

![Yearly partition performance](docs/figures/yearly-partition-performance.svg)

- [Full research report](results/yearly_partitions_2026-12-05.md)
- [Extended dataset provenance](data/extended_metadata.md)
- [Raw full evidence](results/yearly_partitions_full.json)
- [Reproducible benchmark](scripts/benchmark_yearly_partitions.py)

### Actual query execution statistics

A supplementary run captured 279 `ANALYZE FORMAT=JSON` plans
across nine builds on the 19,507-record metadata dataset.
Current scans read six rows with yearly partitioning versus
19,507 without it (99.969% fewer), with one versus 96
buffer-pool page accesses. Across 90 matched direct historical
lookups, row reads decreased in 3 and remained equal in 87;
median page accesses increased from 15.5 to 79. These are
observed access counters, not physical disk reads or a universal
performance guarantee.

![Actual execution work](docs/figures/runtime-plan-access.svg)

[Runtime execution report](results/runtime_plans_2026-12-05.md) ·
[Raw plans](results/runtime_plans_full.json) ·
[Report generator](scripts/report_runtime_plans.py)

### Current population scaling

A complementary synthetic experiment held the update depth at four
rounds while varying current population from 1,000 to 100,000 rows
(up to 500,000 versions per versioned table). Across 15 trials and
3,600 measured reads, CURRENT/HISTORY partitioning reduced current
aggregate scan latency at every tested scale. At the largest scale,
the median fell from 115.760 to 21.419 ms (5.40x); ordinary InnoDB
was 21.250 ms. Historical reads, updates and allocation show
workload-dependent trade-offs; no universal crossover is established.

![Current population scan and update scaling](docs/figures/partition-population-current.svg)

[Population scaling report](results/partition_population_scaling_2026-12-05.md) ·
[Historical and storage figure](docs/figures/partition-population-history.svg) ·
[Benchmark](scripts/benchmark_temporal.py) ·
[Report generator](scripts/report_population_scaling.py)

### Concurrent application-time integrity

Two independent InnoDB sessions under `READ COMMITTED` reproduced a
check-then-write race: preflight-only validation allowed overlapping
periods in all three full trials. Native `WITHOUT OVERLAPS` and explicit
logical-key locking prevented overlaps in all 12 protected scenarios.
Retries after rollback succeeded; all 24 sequential positive-control
writes succeeded. This is a controlled synthetic integrity experiment,
not a concurrent throughput benchmark or application schema migration.

[Concurrency report](results/concurrent_integrity_2026-12-05.md) ·
[Experiment](scripts/concurrent_integrity.py) ·
[Raw evidence](results/concurrent_integrity_full.json) ·
[Report generator](scripts/report_concurrent_integrity.py)

### Compression of real historical content

Three equivalent system-versioned storage models compare uncompressed
content, native MariaDB column compression and explicit SQL compression.
Nine builds and 6,480 timed lookups use the 72 pinned full-content revisions.
All content hashes and historical periods were verified.

Both compression approaches reduced estimated allocation by
54.39%, with median lookup latency increases of
25.6% (native) and 32.7% (explicit).
The application schema remains unchanged. These are single-machine
warm-read measurements, not universal performance guarantees.

![Real-content compression trade-offs](docs/figures/compression-performance.svg)

- [Full research report](results/compression_2026-12-05.md)
- [Raw measurements](results/compression_full.json)
- [Benchmark implementation](scripts/benchmark_compression.py)
- [Report generator](scripts/report_compression.py)

## 2. Quick start: reproduce from a fresh clone

Prerequisites: **Git, Docker Desktop (or Docker Engine with Compose), and Python 3.12 or 3.13**. The project was tested with **MariaDB 11.8.10** on Apple Silicon macOS. A local Docker database is sufficient; no hosted server is required.

### One-command setup

After cloning the repository, open Docker Desktop (or start Docker Engine), then run from the repository root:

```bash
python3 scripts/quickstart.py
```

This creates a virtual environment and a private `.env` with randomly generated passwords if absent, installs the pinned dependencies, starts the MariaDB container, loads the snapshot, runs all automated tests and launches Streamlit locally. It preserves any existing `.env` and database volume. Open http://127.0.0.1:8501 once the app starts. Use Python 3.12 or 3.13 (on Windows, `py -3.12 scripts/quickstart.py` or `py -3.13 scripts/quickstart.py`); Docker Compose must support `up --wait`.

For a non-interactive verification without starting Streamlit, use:

```bash
python3 scripts/quickstart.py --check
```

**Final independent installation:** [63/63 tests passed from a fresh GitHub clone](results/final_install_2026-12-06.md), including manual browser verification.

This mode also runs the bootstrap twice to check repeatability. If port 3307 is occupied, use a different local port in `.env` and a separate Compose project where appropriate; do not change an existing volume's credentials. To use a different Streamlit port, pass `--app-port 8502`.

The manual steps below explain the same setup for readers who want to understand each component.

### A. Clone and prepare Python

Open Terminal and run the commands below, pressing Return after each:

```bash
git clone https://github.com/nooor360/wikitime-mariadb-2026.git
cd wikitime-mariadb-2026
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

For Windows PowerShell, use `py -3.12 -m venv .venv` (or `py -3.13`) and `.venv\Scripts\Activate.ps1` instead of the corresponding POSIX commands. Dependencies are pinned in [`requirements.txt`](requirements.txt).

### B. Set private passwords

```bash
[ -f .env ] || cp .env.example .env
```

On PowerShell, use `if (-not (Test-Path .env)) { Copy-Item .env.example .env }` instead of the POSIX copy command.

For a new installation, open `.env` in a text editor and replace the example values with **two private passwords you choose**. On an existing installation, keep the current credentials. For the standard setup, keep the port `3307`:

```dotenv
MARIADB_ROOT_PASSWORD=choose_a_private_root_password
WIKITIME_DB_PASSWORD=choose_a_private_loader_password
WIKITIME_DB_PORT=3307
```

Do **not** commit `.env` or reveal passwords in screenshots; `.gitignore` excludes it. The MariaDB container creates the `wikitime` database and `wikitime_loader` account when initializing a *new* data volume. Python and the app use this database-specific account; the root account is only needed for administration and optional manual SQL experiments.

### C. Start MariaDB and bootstrap all data

Open Docker Desktop, wait until the engine is running, then:

```bash
docker compose config --quiet
docker compose up -d --wait
docker compose ps
python scripts/bootstrap_wikitime.py
```

Expected after the **first** successful import into an empty database:

```text
New revisions: 72
Already present: 0
Snapshot: 6 articles, 72 revisions.
Correction lab: two versions; source untouched. PASS
Portion lab: three current intervals, four versions. PASS
Bootstrap PASS: WikiTime is ready for automated verification.
```

The bootstrap creates missing schema, loads the committed Wikipedia JSON snapshot, prepares both synthetic correction labs and verifies their stored versions. It **does not delete tables or existing history** and refuses to overwrite a revision if its saved contents differ. Run it a second time to check repeatability: expected `New revisions: 0`, `Already present: 72`, and the same two typo-correction versions and four interval-lab versions.

### D. Run automated tests

```bash
python -m unittest discover -s tests -v
```

Expected with the expanded suite: **`Ran 63 tests`** followed by **`OK`**. The integration and application tests require a healthy running MariaDB container and configured `.env`.

### E. Launch the interactive time machine

```bash
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

Open **http://127.0.0.1:8501**. Leave this Terminal process running while exploring the app. Press **Control+C** in that Terminal to stop Streamlit later. The database container can remain running.

## 3. Guided demonstration: six workspace pages

Use the left-hand **Workspace** navigation. Open **Article**, choose **MariaDB** in the main panel, and set the date and time to **2026-11-20 at 12:00 UTC**. The article, date and time selections are shared across the relevant pages; Timeline and Compare revisions need only the article; comparison has its own revision selectors. Correction Lab is independent.

![Historical article lookup with revision metadata](docs/screenshots/01-historical-article.png)

| Workspace page | What to see |
| --- | --- |
| **Article** | Revision **1386178565**, original editor **GreenC bot**, validity dates, text preview, full saved content, downloads and Wikipedia source link |
| **Timeline** | Twelve imported revisions for the selected article, with editors, edit comments and validity intervals |
| **Compare revisions** | Two saved revision dates, metadata, readable-text or wikitext differences and complete downloads |
| **System History** | MariaDB's system-time versions for the selected revision, plus an independent synthetic four-version interval lab |
| **SQL Explained** | The parameterized historical lookup, its current parameters and whether a revision matches |
| **Correction Lab** | Before-and-after views of the *same* Wikipedia-valid revision, using live `FOR SYSTEM_TIME AS OF` queries |

### Compare historical article revisions

Open **Compare revisions**, select MariaDB, then choose the saved revision
**1386178565** (November 17 UTC) and **1388606098** (November 29 UTC).
Switch between readable text and original wikitext to inspect line-level
changes. Each revision has its own validity interval, original source link
and complete wikitext download. The full diff can be downloaded when the
preview is truncated. Selecting the same revision produces no line changes;
a reversed selection prompts you to correct the order.

The application retrieves each revision through the same parameterized
validity-time query used by Article. The comparison uses Python's line-based
`difflib` after retrieval; it is not a MariaDB-native diff function. Readable
text is a simplified rendering, not the original Wikipedia page layout.

![Historical revision selection](docs/screenshots/10-compare-revisions.png)

![Readable historical differences](docs/screenshots/11-compare-readable-diff.png)

[View the original wikitext comparison](docs/screenshots/12-compare-wikitext-diff.png).

The comparison provides wrapped, scrollable differences,
added and removed line counts, simplified edit summaries
and complete downloads. Original source content remains unchanged.

### Try the correction experiment

Open **Correction Lab**. It always demonstrates MariaDB revision **1386178565**, independently of the article workspace.

1. Select **2026-11-20 at 12:00 UTC**. The before-correction card shows **`GreenC bto`** (simulated import error); the after-correction card shows **`GreenC bot`** (corrected record). Both share the *same* Wikipedia validity interval.
2. Open **Exact system-time intervals (UTC)** to inspect full microsecond timestamps. Open **Inspect the SQL for each viewpoint** and switch **Before correction / After correction**. The `FOR SYSTEM_TIME AS OF` checkpoint changes. The checkpoints are derived from **your local MariaDB history**, not hardcoded from another machine.
3. Change the Lab date to **2026-11-16 at 12:00 UTC**. Both cards report that the lab revision was not valid at the selected Wikipedia time. The stored history table still lists both system versions; it answers a different, unfiltered question. Restore November 20 at noon.

![Bitemporal correction comparison](docs/screenshots/05-correction-lab.png)

The typo is **entirely simulated in a separate lab table**; it was **never** an actual Wikipedia edit. The authentic `wiki_revisions` record stays `GreenC bot`.

### Try native application-time interval correction

Open **System History** and scroll to **Native interval correction**.
The synthetic lab displays three current validity intervals and four stored
system versions. Select April 1, 2020: the earlier system viewpoint returns
Original and the later viewpoint returns Corrected. Select July 1, 2020:
both return no match. The database, not Python, splits the interval using
`UPDATE ... FOR PORTION OF`. See the [experiment and SQL tutorial](docs/native_portion_lab.md).
Existing restricted installations require a one-time administrator migration;
fresh installations create the lab during bootstrap.

### Try a missing historical revision

Return to **Article**, select MariaDB and choose **2026-11-16 at 00:00 UTC**. This is before the first captured MariaDB revision (08:52:56 UTC). A no-match warning appears. Timeline and Correction Lab remain accessible, System History explains why it cannot show a selected revision, and SQL Explained shows the lookup and its no-match result. Restore November 20 at noon to continue.

### More interface evidence

Screenshots 01–07 were captured on December 3, 2026; screenshots 08–09 on December 4; screenshots 10–12 on December 5. Earlier screenshots show the interface as it existed at the time. Database system timestamps will differ when reproduced on a new database.

| Screenshot | What it demonstrates |
| --- | --- |
| [Historical article](docs/screenshots/01-historical-article.png) | Historical article: MariaDB, 20 Nov 2026 at 12:00 UTC; revision 1386178565. |
| [Revision timeline](docs/screenshots/02-revision-timeline.png) | Bremen: 12 imported revisions, newest first. |
| [System history](docs/screenshots/03-system-history.png) | Bremen: Wikipedia validity and MariaDB recording time for revision 1387288108. |
| [SQL explained](docs/screenshots/04-sql-explained.png) | Parameterized historical lookup with the same Bremen selection. |
| [Correction lab](docs/screenshots/05-correction-lab.png) | Same Wikipedia validity instant, two database system-time viewpoints. |
| [No matching revision](docs/screenshots/06-no-matching-revision.png) | MariaDB lookup before the snapshot starts; navigation remains available. |
| [Correction lab no match](docs/screenshots/07-correction-lab-no-match.png) | Lab validity miss: neither viewpoint matches, while stored system versions remain visible. |
| [Native interval history](docs/screenshots/08-native-portion-history.png) | Three current intervals, four stored versions and before/after system viewpoints. |
| [Exclusive validity end](docs/screenshots/09-native-portion-exclusive-end.png) | Both system viewpoints return no interval at the exclusive end. |
| [Compare revisions](docs/screenshots/10-compare-revisions.png) | Two source revisions and their metadata. |
| [Readable differences](docs/screenshots/11-compare-readable-diff.png) | Wrapped line differences and change counts. |
| [Wikitext differences](docs/screenshots/12-compare-wikitext-diff.png) | Original markup differences and complete comparison download. |

## 4. Architecture, schema and provenance

```mermaid
flowchart TD
    A["Pinned MediaWiki JSON: 6 articles, 72 revisions"] --> B["Python importer and bootstrap"]
    B --> C["wiki_articles and wiki_revisions"]
    B --> D["wiki_correction_lab: simulated typo"]
    B --> P["wiki_portion_lab: native interval split"]
    C --> E["Streamlit: historical article and SQL"]
    D --> E
    C --> F["Tests and temporal experiments"]
    D --> F
    P --> E
    P --> F
```

[`sql/02_bitemporal_schema.sql`](sql/02_bitemporal_schema.sql) defines:

- `wiki_articles`: Wikipedia article ID, title and original URL.
- `wiki_revisions`: real revision ID and article ID, editor, edit comment, article wikitext (`MEDIUMTEXT`), and Wikipedia `valid_from` / `valid_to` columns.

The main table is created by the following SQL (also saved in the schema script):

```sql
CREATE TABLE IF NOT EXISTS wiki_revisions (
    revision_id BIGINT NOT NULL PRIMARY KEY,
    article_id BIGINT NOT NULL,
    editor_name VARCHAR(255),
    edit_comment TEXT,
    content MEDIUMTEXT NOT NULL,
    valid_from DATETIME(6) NOT NULL,
    valid_to DATETIME(6) NOT NULL,
    PERIOD FOR wikipedia_validity (valid_from, valid_to),
    INDEX idx_article_validity (article_id, valid_from, valid_to)
) ENGINE=InnoDB WITH SYSTEM VERSIONING;
```

The importer gives each revision a **half-open** Wikipedia interval **`[valid_from, valid_to)`**: from the real edit timestamp up to the next edit timestamp or the fixed snapshot cutoff, whichever is earlier. Revisions at or after the exclusive cutoff are not imported. Thus adjacent captured periods do not overlap at the boundary. All historical dates in WikiTime are treated as **UTC**.

For versioned rows, MariaDB additionally maintains `ROW_START` (when the local database began storing that version) and `ROW_END` (when it was superseded). The far-future value `2106-02-07 ...` marks an **active** version, **not** a future Wikipedia edit.

[`sql/04_bitemporal_correction_lab.sql`](sql/04_bitemporal_correction_lab.sql) defines the independent `wiki_correction_lab` with both `PERIOD FOR` and `WITH SYSTEM VERSIONING`. This combines the two clocks without changing authentic Wikipedia metadata.

### Source data and attribution

The committed [`data/wiki_snapshot.json`](data/wiki_snapshot.json) contains **twelve revisions each** for **MariaDB, Herman Hollerith, Relational database, SQL, IBM and Bremen**: 72 total. Each saved entry includes a real Wikipedia revision ID, UTC edit timestamp, editor, edit summary and wikitext. The sampling cutoff is **2026-11-30 00:00:00 UTC**.

Data originates from the [English Wikipedia MediaWiki Action API](https://en.wikipedia.org/w/api.php). Source histories, contributor attribution and the Wikipedia **CC BY-SA 4.0** terms are explained in [`data/README.md`](data/README.md). Wikipedia text belongs to its original contributors.

**Why pin data?** Normal setup loads the committed snapshot rather than asking a changing online API for history. The optional [`scripts/fetch_wikipedia.py`](scripts/fetch_wikipedia.py) can regenerate a sample for research, but it can **overwrite** that JSON snapshot and may return different results if Wikipedia edits have since been hidden or removed. Do not run it during a standard reproduction. Twelve selected revisions per article are **not** a complete archive.

## 5. Copyable SQL: the two clocks

Run these queries in a MariaDB session connected to the bootstrapped database, using `USE wikitime;` and `SET SESSION time_zone = '+00:00';` first.

### A. Which revision was valid on Wikipedia at noon on November 20?

```sql
SELECT revision_id, editor_name, valid_from, valid_to
FROM wiki_revisions
WHERE article_id = (SELECT article_id FROM wiki_articles WHERE title = 'MariaDB')
  AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';
```

Expected: revision **1386178565**, editor **GreenC bot**, valid from `2026-11-17 03:34:02` until (excluding) `2026-11-22 15:52:33` UTC.

### B. What versions did MariaDB retain after the correction?

```sql
SELECT imported_editor, valid_from, valid_to,
       ROW_START AS system_from, ROW_END AS system_to
FROM wiki_correction_lab FOR SYSTEM_TIME ALL
WHERE lab_id = 1
ORDER BY ROW_START;
```

Expected: **two** versions (simulated typo, then correction) and **identical Wikipedia validity dates**.

### C. What did MariaDB believe *before* the correction?

```sql
SET @before_correction = (
    SELECT DATE_ADD(ROW_START, INTERVAL 1 MICROSECOND)
    FROM wiki_correction_lab FOR SYSTEM_TIME ALL
    WHERE lab_id = 1
      AND imported_editor = 'GreenC bto (SIMULATED IMPORT ERROR)'
    LIMIT 1
);

SELECT imported_editor, valid_from, valid_to
FROM wiki_correction_lab
FOR SYSTEM_TIME AS OF TIMESTAMP @before_correction
WHERE lab_id = 1
  AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';

SELECT imported_editor, valid_from, valid_to
FROM wiki_correction_lab
WHERE lab_id = 1
  AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';
```

The historical system-time query returns the **old typo**, while the current query returns **GreenC bot**. The Wikipedia-valid instant is identical in both. See the saved [`sql/05_bitemporal_correction_results.sql`](sql/05_bitemporal_correction_results.sql) for a scripted verification.

## 6. Actual experiments and findings

The first five observations below were recorded **December 1, 2026**. Later experiments are described in the following subsections and the [research guide](docs/research_guide.md). System timestamps and UUIDs are database-specific; none of these numbers is presented as a general performance guarantee.

| Experiment and report | Observed result | Finding |
| --- | --- | --- |
| [Fresh-volume setup](results/fresh_install_2026-12-01.md) | Separate new database: **72 new / 0 existing** revisions; **12/12 tests PASS**; repeat bootstrap **0 new / 72 existing**; five-tab app worked | Repeatability on a fresh Docker volume **on the same Mac** (not a different-computer validation) |
| [Logical history growth](results/history_growth_2026-12-01.md) | **1,000 current rows** after three updates; versioned table contains **4,000 total versions**; ordinary control still **1,000 current rows** | MariaDB automatically retained **3,000 superseded versions** |
| [Physical storage](results/history_growth_2026-12-01.md) | **17.004 MiB** versioned vs **9.004 MiB** ordinary allocated tablespaces = **8.000 MiB more** (roughly **88.85%** in this run) | Measured tablespace allocation difference, **not** a universal storage ratio or exactly 8 MiB of historical text |
| [History partitioning](results/system_time_partitioning_2026-12-01.md) | One current + two historical versions; `EXPLAIN PARTITIONS` selects **`p_current`** for current-only and **`p_history,p_current`** for `FOR SYSTEM_TIME ALL`; **PASS** | Separation and optimizer partition selection, **not** a timed speedup |
| [Timestamp trap / boundaries](results/temporal_limitations_2026-12-01.md) | Wikipedia-valid lookup on Nov 20: **1**; using Nov 20 as database `AS OF`: **0**; half-open boundaries **0,1,1,0**; correction history **PASS** | Wikipedia edit time differs from MariaDB import time; boundaries are inclusive-start/exclusive-end |

The storage study uses **separate synthetic tables** with 1,000-character payloads to isolate versioning; it does not change the 72 Wikipedia records. The InnoDB tablespace measurement includes allocated pages, metadata, possible free space, and indexes. Initial `information_schema.TABLES` byte estimates were stale and were not treated as physical usage. **No controlled latency benchmark was conducted in the December 1 storage study.** The separate [December 3 benchmark](results/temporal_performance_2026-12-03.md) provides measured latency comparisons.

### Run a SQL experiment

For example, to run the **read-only** timestamp-trap and boundary experiment on the standard database:

```bash
docker compose cp sql/09_temporal_limitations_readonly.sql db:/tmp/09_temporal_limitations_readonly.sql
docker compose exec db mariadb -u root -p
```

Enter your private `MARIADB_ROOT_PASSWORD`. At the MariaDB prompt, enter:

```sql
SOURCE /tmp/09_temporal_limitations_readonly.sql;
exit;
```

For another experiment, follow the script-specific prerequisites in the table and linked reports. Scripts that write data require the relevant privileges; use `--abort-source-on-error` for the lifecycle script. Bootstrap already prepares the two correction labs, so the interactive demo does not require repeating their setup scripts.

| Script | Purpose | Database effect |
| --- | --- | --- |
| [`01_system_time_demo.sql`](sql/01_system_time_demo.sql) | Small introductory system-time example | Creates/updates demo rows |
| [`02_bitemporal_schema.sql`](sql/02_bitemporal_schema.sql) | Wikipedia main schema | Creates missing schema and tables |
| [`03_historical_queries.sql`](sql/03_historical_queries.sql) | Time-oriented query examples | Read-only |
| [`04_bitemporal_correction_lab.sql`](sql/04_bitemporal_correction_lab.sql) | Seed separate simulated import mistake | Creates/seeds lab if missing |
| [`05_bitemporal_correction_results.sql`](sql/05_bitemporal_correction_results.sql) | Correct mistake and verify two versions | Updates lab only if typo is current |
| [`06_history_growth_lab.sql`](sql/06_history_growth_lab.sql) | Versioned versus ordinary synthetic history | Adds and updates synthetic lab rows |
| [`07_storage_measurements.sql`](sql/07_storage_measurements.sql) | Physical metadata and exact logical counts | Read-only |
| [`08_system_time_partition_lab.sql`](sql/08_system_time_partition_lab.sql) | Partitioned current/history demonstration | Adds and updates separate lab rows |
| [`09_temporal_limitations_readonly.sql`](sql/09_temporal_limitations_readonly.sql) | Timestamp trap, boundaries, corrections | Read-only |
| [`10_native_portion_lab.sql`](sql/10_native_portion_lab.sql) | Native application-time interval splitting | Creates/seeds a separate synthetic lab; bootstrap runs it if missing |
| [`11_native_portion_queries.sql`](sql/11_native_portion_queries.sql) | Native interval and system-time inspection | Read-only after bootstrap |
| [`12_transaction_lifecycle.sql`](sql/12_transaction_lifecycle.sql) | Rollback, deletion and recovery | Isolated research schema; [specific prerequisites and commands](results/transaction_lifecycle_2026-12-05.md) |
| [`13_system_time_ranges.sql`](sql/13_system_time_ranges.sql) | Inclusive and exclusive system-time range boundaries | Read-only after bootstrap |

Script `01` is a one-time introductory demo: it creates `article_demo` and does not overwrite an existing table. Use a disposable installation to repeat it.

Scripts `06` and `08` generate a **new UUID each run** rather than removing prior experiments. Repeated runs therefore accumulate rows and may alter disk allocation/partition counts. For a strict new-run storage comparison, start with a truly fresh database and record the initial state.

### Optional: test a separate fresh database volume

The December 1 verification used another Compose project and port **3308**, without touching the original container on **3307**. First check whether that name is unused:

```bash
docker compose -p wikitime_freshcheck1 ps -a
docker volume ls --filter name=wikitime_freshcheck1
```

Proceed with the following **only if both lists are empty**. Otherwise choose a fresh project name **and** unused port and adapt every command:

```bash
WIKITIME_DB_PORT=3308 docker compose -p wikitime_freshcheck1 up -d --wait
WIKITIME_DB_PORT=3308 python scripts/bootstrap_wikitime.py
WIKITIME_DB_PORT=3308 python -m unittest discover -s tests -v
WIKITIME_DB_PORT=3308 python scripts/bootstrap_wikitime.py
```

The first bootstrap should report **72 new revisions**, the second **0**. Optionally run a second Streamlit app:

```bash
WIKITIME_DB_PORT=3308 python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8502
```

Open **http://127.0.0.1:8502**. The database experiments documented in [`results/fresh_install_2026-12-01.md`](results/fresh_install_2026-12-01.md) intentionally **preserved both data volumes**.

### Three historical timestamp modelling approaches

WikiTime implements and experimentally compares three strategies
for importing Wikipedia revision history:

| Strategy | Median import | Historical lookup median |
| --- | ---: | ---: |
| Automatic replay | 240.609 ms | 0.476 ms |
| Direct historical insertion | 135.977 ms | 0.480 ms |
| Bitemporal modelling | 137.499 ms | 0.490 ms |

The full experiment used the same 72 genuine Wikipedia revisions
for every model, with three independent builds per strategy,
6,480 measured historical lookups and 1,296 warm-up lookups.

All source-content and historical-query assertions passed.

Bitemporal modelling preserves Wikipedia validity separately from
database recording time. In this workload, its median import
duration was approximately 42.9% lower than automatic replay
and 1.12% higher than direct historical insertion.

Replay commits each revision separately, while the other
strategies commit per article. The measurements compare complete
loading strategies rather than isolated SQL statement speed.

![Historical modelling benchmark](docs/figures/historical-models.svg)

- [Full research report](results/historical_models_2026-12-04.md)
- [Raw measurements](results/historical_models_full.json)
- [Benchmark implementation](scripts/benchmark_historical_models.py)
- [Reproducible report generator](scripts/report_historical_models.py)

These results describe a small, single-machine workload and do
not establish a universal performance ranking.

### Temporal integrity: overlap detection and prevention

An isolated experiment demonstrated that MariaDB 11.8.10 accepts
overlapping manually inserted system-time history. An AS OF query
returned two revisions for the same logical article.

The experiment also verified SQL-based overlap detection, import-batch
validation and native application-time WITHOUT OVERLAPS constraints.
The constraint rejected overlapping INSERT and UPDATE operations with
error 1062 while accepting adjacent periods and distinct article IDs.
These safeguards were tested on separate synthetic tables, not installed
on the original Wikipedia tables.

- [Research findings](results/temporal_overlap_2026-12-05.md)
- [Raw experimental evidence](results/temporal_overlap_probe.json)
- [Reproducible experiment](scripts/overlap_probe.py)

### Partitioning crossover and history-depth scaling

A controlled five-scale experiment kept 10,000 current
records and 256-byte payloads constant while increasing
history to 300,000 records per versioned table.

Three trials per scale produced 3,600 timed reads and
576 committed update measurements.

| Total versions | Unpartitioned current scan | Partitioned current scan | Speedup |
| ---: | ---: | ---: | ---: |
| 20,000 | 2.233 ms | 1.252 ms | 1.78x |
| 50,000 | 5.296 ms | 1.349 ms | 3.93x |
| 110,000 | 11.354 ms | 1.439 ms | 7.89x |
| 200,000 | 43.954 ms | 4.679 ms | 9.39x |
| 310,000 | 79.697 ms | 5.188 ms | 15.36x |

Partitioning benefited current aggregate scans at every
tested scale in the original five-scale experiment. A later
zero-history baseline also showed a small benefit (1.12x).
No current-scan latency crossover was observed across the six
sampled depths; a workload-wide break-even is not established.

- [Supplementary zero-history baseline](results/partition_zero_history_2026-12-05.md)

Historical reads, committed updates and allocated storage
showed workload-dependent trade-offs. These are synthetic
single-machine results, not universal performance guarantees.

![Current query and update scaling](docs/figures/partition-crossover-current.svg)

![Historical query and storage scaling](docs/figures/partition-crossover-history.svg)

- [Full scaling report](results/partition_crossover_2026-12-05.md)
- [Benchmark implementation](scripts/benchmark_temporal.py)
- [Reproducible report generator](scripts/report_partition_crossover.py)

### Native system-time range boundaries

The [range-query experiment](results/system_time_ranges_2026-12-05.md)
uses the existing synthetic native interval lab. On MariaDB 11.8.10,
`FOR SYSTEM_TIME FROM ... TO` returned one version before the correction,
whereas `BETWEEN ... AND` included the correction boundary and returned
four. Filtering both windows by April 1, 2020 application time returned
one and two versions respectively. These are range queries over recorded
versions, not single-point snapshots.

### Transaction lifecycle, retention and backup restoration

The [transaction lifecycle experiment](results/transaction_lifecycle_2026-12-05.md) verifies that a rolled-back update leaves no recorded version, committed deletion preserves prior history, and reinsertion restores a value without erasing the deletion gap. All seven system-time viewpoint checks passed.

The [retention and backup experiment](results/retention_backup_2026-12-05.md) compares ordinary and history-aware logical backups of three synthetic versions. The ordinary restore retained one current version with a new system start; the history-aware restore retained all three exact versions and timestamps. Selective and full history deletion left two and one versions respectively. These experiments never target the application history.

### Native versioning versus manual audit history

Native system versioning, explicit application-managed auditing and trigger-maintained auditing all retained 60,000 versions per full build and preserved tested rollback and deletion-gap semantics. Native committed updates took 29.079 ms versus 24.471 ms for manual and 35.098 ms for trigger auditing. Native full-history scans were faster, but its current scans were slower than both explicit-history models. Ordinary InnoDB retained no history. These single-writer results do not establish a universal winner. See the [audit-history report](results/audit_history_2026-12-06.md) for the workload, raw samples, storage and variability.

## 7. Automated test coverage

### First independent Linux verification (historical baseline)

On December 3, 2026, GitHub Actions successfully
verified commit `acf7452` in a clean Ubuntu
environment using Python 3.13 and Docker Compose.

| Verification | Observed result |
| --- | --- |
| First bootstrap | 72 new revisions, 0 existing |
| Second bootstrap | 0 new revisions, 72 existing |
| Correction history | Two versions preserved |
| Original Wikipedia metadata | Unchanged |
| Snapshot tests | 4/4 passed |
| MariaDB integration tests | 8/8 passed |
| Streamlit application tests | 4/4 passed |
| Total tests | 16/16 passed |
| Test execution time | 2.754 seconds |
| Complete workflow duration | 68 seconds |

The second bootstrap confirms that initialization
is repeatable without duplicating source revisions
or overwriting recorded correction history.

These timings describe functional verification,
not database performance benchmarks.

The non-fatal Streamlit ScriptRunContext warnings
occurred during application test initialization;
all tests completed successfully.

[Inspect the original successful CI run](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47171833647).

### Current test suite

The suite contains **63 automated checks**: 4 snapshot tests, 11 MariaDB integration tests, 7 database-backed Streamlit tests, 17 isolated Streamlit edge-case tests and 24 isolated setup/import tests.

- [`tests/test_snapshot.py`](tests/test_snapshot.py): exactly six articles and 72 unique, complete, ordered revisions, with positive-duration validity periods.
- [`tests/test_mariadb_integration.py`](tests/test_mariadb_integration.py): MariaDB versioning and schema exist; database rows match the pinned JSON; validity intervals are contiguous/nonoverlapping; start/end boundaries; two correction viewpoints; source metadata preserved; no lab match outside the revision interval; native interval splitting, four system versions, validity boundaries and inclusive/exclusive system-time ranges.

- [`tests/test_workspace.py`](tests/test_workspace.py): historical revision changes, shared selection across workspace pages, independent navigation when a lookup has no match, correction-lab boundaries plus SQL viewpoint switching, native interval history/date selection, revision differences, identical/reversed selections and article switching. These are Streamlit `AppTest` checks against the real database, not browser pixel or responsive-layout tests.

- [`tests/test_workspace_edge_cases.py`](tests/test_workspace_edge_cases.py): mocked database responses exercise missing credentials, connection/query failures, empty results, date clamping, incomplete correction history and large-content fallbacks. These complement the real-database checks.

- [`tests/test_setup_and_loader.py`](tests/test_setup_and_loader.py): UTC normalization and rejection of timezone-free timestamps, ordered validity intervals, duplicate imports, rollback and connection cleanup, bootstrap safeguards, private credential-file creation and setup failure handling. These use mocked database and subprocess calls; actual transaction behavior is covered separately by live database experiments.

The [GitHub Actions workflow](.github/workflows/verify.yml) runs the same one-command setup in check mode on a clean Ubuntu runner, bootstraps twice and executes the suite. The first independent CI run succeeded on December 3, 2026. See the [successful verification run](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47171833647) for the complete execution logs.

### Application coverage (December 6, 2026)

On macOS with Python 3.13.7 and coverage.py 7.18.0, all 39 tests passed on both local MariaDB instances (ports 3307 and 3308). A branch-instrumented run against port 3307 also passed all 39 tests and measured the following for `app.py` alone:

| Metric | Covered / total | Coverage |
| --- | ---: | ---: |
| Executable statements | 379 / 379 | 100% |
| Branch outcomes | 104 / 106 | 98.11% |
| Combined | 483 / 485 | 99.59% |

No statements were excluded. The two remaining branch outcomes are the final navigation conditional's false path (outside the six supported pages) and a defensive non-datetime display path. Coverage does not establish correctness for all inputs or measure the setup and research scripts.

To repeat the measurement from the repository root, with the virtual environment activated and MariaDB running (macOS/Linux):

```bash
python -m pip install coverage==7.18.0
coverage_dir=$(mktemp -d)
COVERAGE_FILE="$coverage_dir/.coverage" python -m coverage run \
  --branch --include=app.py -m unittest discover -s tests -v
COVERAGE_FILE="$coverage_dir/.coverage" python -m coverage report \
  --include=app.py --precision=2 --fail-under=95 -m
```

The CI workflow enforces a 95% combined application coverage floor after the live research checks. This is a regression guard, not an assignment grading threshold.

### Independent research verification (December 5–6)

[Workflow run 23](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47553279654), commit `ad96778`, passed on Ubuntu 24.04 with both Python 3.12 and 3.13. In each job the workflow:

1. Creates a fresh database, bootstraps twice and runs all 22 tests.
2. Regenerates the eight archived research reports and their figures and checks that no repository files change.
3. Provisions an isolated research schema and executes five live smoke workloads: historical timestamp models, yearly partitions with actual execution plans, compression, concurrent integrity and temporal performance.
4. Checks that the isolated research schema has no remaining tables, reruns the 22 tests and verifies the checkout is unchanged.
5. Removes the disposable CI database volume.

[Workflow run 27](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47592067060), commit `b5ec04d`, subsequently passed on both Python versions with nine report generators, the original plot generator, four executable SQL examples and six live research workloads, including native versus explicit audit history. This verifies that the research programs run independently on Linux and that their archived reports reproduce deterministically. The full-size timing results remain the recorded local experiments; smoke workloads are not a replication of their full-scale performance distributions. The [research guide](docs/research_guide.md#three-levels-of-verification) explains the distinction.

[Workflow run 28](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47657636056), commit `e0abc97`, added the application coverage gate and passed both Python jobs. The subsequent 61-test setup/import expansion passed locally on both database instances and in the standard verification workflow (run 29, commit `453f031`).

[Full-size replication run 1](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47685632205), commit `427dddd`, succeeded in all eight jobs. The [independent replication report](results/linux_replication_2026-12-06.md) compares the original Mac measurements against the Linux results and links the eight archived raw JSON files and environment records. Current-scan partitioning advantages, content integrity, compression allocation, and the tested concurrency outcomes were reproduced; absolute timings varied across environments. The [research replication workflow](.github/workflows/research-replication.yml) can be triggered manually to repeat the selected configurations. Run `python scripts/verify_linux_replication.py` to validate the archived evidence and reproduce the report offline.

The standard verification workflow also includes a separate step for the native portion and overlap probes, transaction lifecycle and history-aware backup/retention experiment, using isolated research tables and disposable CI schemas. Consult the current run logs for their outcomes.

### Earlier Python compatibility verification (19-test baseline)

The earlier compatibility run used a Python 3.12 and 3.13 test matrix
on Ubuntu 24.04. Both environments independently completed
dependency installation, fresh MariaDB setup, repeated
bootstrap and all 19 automated tests.

| Python version | Tests passed | Test duration |
| --- | ---: | ---: |
| 3.12 | 19/19 | 3.439 s |
| 3.13 | 19/19 | 3.314 s |

The compatibility verification completed successfully in
62 seconds overall on commit `ff8b44d`, with 38 successful
test executions across the two environments.

[View the complete compatibility CI run](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47444874631).

The local virtual environment must match the Python version
used to invoke quickstart. Historical benchmark reports retain
their original measured environment information.


### Earlier local verification

The original 12 tests passed on the development database and a newly initialized Docker volume on December 1, 2026. After the final workspace redesign, the same suite was rerun on December 3 against ports 3307 and 3308; both runs passed all 12 tests (0.107 s and 0.097 s respectively). These durations are functional test timings, not performance benchmarks. This demonstrates functional correctness in those environments, **not** production-scale throughput or universal portability.

On December 3, 2026, the expanded suite of 16 tests,
including four Streamlit application tests, passed
against both local MariaDB instances:

| Database port | Tests passed | Runtime |
|---|---:|---:|
| 3307 | 16/16 | 2.266 s |
| 3308 | 16/16 | 2.140 s |

No failures, errors or skipped tests occurred.
The application tests verify revision retrieval,
navigation, selection persistence, missing-revision
recovery and bitemporal correction behavior.


## 8. Trade-offs, limitations, and what this feature replaces

Without system versioning, a developer would typically use **application-written audit rows, custom history tables, or triggers** to retain prior values. MariaDB captures superseded versions on updates and exposes SQL for historical reconstruction. But the application must still distinguish source validity from database recording time.

1. **Import-time trap:** old Wikipedia edits imported today do not receive old MariaDB system timestamps. WikiTime correctly stores their edit dates in the application-time period.
2. **Limited historical coverage:** six selected articles, twelve sampled revisions each, fixed cutoff. Outside the sampled interval, a missing match does **not** prove Wikipedia lacked content.
3. **Storage overhead:** automatic history increases retained versions and tablespace allocation. The one-run 8 MiB result is workload-specific.
4. **Retention/partitioning:** current/history partitions can aid access and administration; they do not automatically cap storage. Purging history destroys evidence. Normal setup and the application never purge history; the isolated retention experiment deliberately purges synthetic research rows and tests restoration.
5. **Current-version sentinel:** MariaDB's far-future `ROW_END` marks an open-ended *system* version, not a future Wikipedia action.
6. **Versioning modes:** these labs use ordinary timestamp-based system versioning; transaction-precise versioning and its incompatibility with `PARTITION BY SYSTEM_TIME` are not implemented here.
7. **Scope of validation:** independent Linux CI verifies setup, application tests, deterministic report regeneration and six live research smoke workloads. The original full-scale performance measurements use one local machine; eight selected full-size workloads have also been independently executed on Linux. Not every original scaling point was repeated, and exact timings remain environment-dependent. No formal security audit or production concurrency test has been completed.
8. **Live Wikipedia may change:** future API fetches can differ if edits are suppressed or removed. The committed snapshot is the reproducible baseline; content requires contributor attribution.
9. **Write integrity:** the main application reads a fixed snapshot and its tests verify non-overlapping intervals. The main table does not enforce `WITHOUT OVERLAPS`; the overlap and concurrency safeguards are separate research experiments. An editable multi-writer version would need a deliberately enforced integrity policy.

For detailed evidence and caveats, read the [temporal limitations](results/temporal_limitations_2026-12-01.md), [storage growth](results/history_growth_2026-12-01.md), and [partitioning](results/system_time_partitioning_2026-12-01.md) reports.

## 9. Troubleshooting and data safety

| Problem | Safe next step |
| --- | --- |
| `docker: command not found` or engine unavailable | Install/open Docker Desktop (Apple Silicon edition for M-series Macs); check `docker compose ps` |
| Password variable missing | Check `.env` beside `compose.yaml`; replace both placeholders |
| New database is unhealthy | Allow it to initialize; inspect `docker compose ps` and `docker compose logs db` |
| Python `Access denied` | Verify private `.env`, port and account. Changing container password variables **does not recreate users in an already initialized volume** |
| Port `3307` already used | Choose an available host port in `WIKITIME_DB_PORT`; keep Compose, Python, tests and app consistent |
| Historical query shows no row | Check the article's sampled coverage; the Correction Lab has a **separate date selector** |
| `ModuleNotFoundError` | Activate `.venv` and rerun `python -m pip install -r requirements.txt` |

**Protect your work:** do **not** use `docker compose down -v`, delete named volumes, or reset the database as a routine fix. Those operations can permanently erase system history. Plain `docker compose stop` stops containers without deliberately deleting the named data volume.

## 10. Repository map

```text
WikiTime/
├── README.md, CONTRIBUTING.md, LICENSE
├── compose.yaml, .env.example, requirements.txt
├── .github/workflows/          # Python 3.12/3.13 CI and full-size replication
├── app.py, .streamlit/config.toml
├── data/                       # Two pinned datasets and attribution
├── docs/                       # Research synthesis, lab guides, figures and screenshots
├── scripts/                    # Setup, retrieval, benchmarks and reporting
├── sql/                        # Thirteen numbered SQL experiments and examples
├── tests/                      # Snapshot, MariaDB, Streamlit and setup/import checks
└── results/                    # Reports, raw samples and retention transcript
```

The [experiment index](#6-actual-experiments-and-findings) and the benchmark sections above link to the corresponding scripts, evidence and reproduction protocols.

## 11. Sources and documentation

- [MariaDB Foundation: 2026 student database projects, Area 3](https://mariadb.org/bachelor_hackathon_2026-09/)
- [MariaDB: System-Versioned Tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables)
- [MariaDB: Application-Time Periods](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/application-time-periods)
- [MariaDB: Bitemporal Tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/bitemporal-tables)
- [MariaDB: InnoDB tablespace metadata](https://mariadb.com/docs/server/reference/system-tables/information-schema/information-schema-tables/information-schema-innodb-tables/information-schema-innodb_sys_tablespaces-table)
- [MediaWiki Action API](https://www.mediawiki.org/wiki/API:Main_page)
- [Wikipedia source histories and contributor attribution](data/README.md)

## 12. Future work

These directions extend the completed experiments rather than repeat them.

| Direction | Question and success criterion |
| --- | --- |
| Full-scale independent replication | Extend selected independent Linux replications to the remaining workloads and compare trial distributions across additional environments. |
| Workload scaling | Extend the completed population and history-depth sweeps into a factorial design varying payload size, history and population; include mixed reads/writes and controlled cache conditions. |
| Concurrent integrity | Extend the completed two-session overlap experiments to additional isolation levels, multi-writer schedules, deadlocks and throughput; evaluate a safe enforcement policy for an editable application. |
| Recovery scope | Extend the synthetic retention and restore checks to larger backups, recovery time and failure scenarios in disposable environments. |
| Wider content coverage | Expand full-text coverage with explicit attribution and storage limits; distinguish metadata from complete revision content. |
| Usability | Extend comparison to richer word-level or structural differences and improve tutorial navigation based on user feedback. |

See [CONTRIBUTING.md](CONTRIBUTING.md) for reproduction, verification and data-safety guidelines.

## 13. Software licence

WikiTime's original software and project-owned documentation
are released under the [MIT License](LICENSE).

Wikipedia article content is not relicensed under MIT.
It remains subject to its applicable original licensing
terms, as documented in [data/README.md](data/README.md).

## 14. Project team

WikiTime is an interdisciplinary database project covering
temporal data modelling, software engineering, experimental
research and application usability.

| Team member | Technical focus | Areas of responsibility |
| --- | --- | --- |
| Nour Nail | Software Architecture & Temporal Database Engineering | Bitemporal modelling, MariaDB functionality, application development and experimental benchmarking |
| Jessica Nasser | Data Engineering & Historical Research | Wikipedia revision data, historical timestamp models, data integrity and source validation |
| Alda Mohammed | Database Performance & Quality Assurance | Query performance analysis, storage evaluation, automated testing and experimental verification |
| Aya Kedadria | Application Usability & Technical Documentation | User experience evaluation, reproducibility, technical documentation and installation verification |

The table summarizes the project's technical focus areas
and team responsibilities.

WikiTime is an educational MariaDB Area 3 demonstration, not a live or complete Wikipedia archival service.
