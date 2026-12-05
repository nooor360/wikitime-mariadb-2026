# WikiTime: Fresh-Install and Repeatability Verification

**Project area:** Area 3 — System-versioned tables: history for free
**Experiment date:** 2026-12-01
**Environment:** MariaDB 11.8.10 in Docker Compose on an Apple Silicon Mac, Python virtual environment, Streamlit
**Repository:** <https://github.com/nooor360/wikitime-mariadb-2026>
**Configuration commit:** `5b334dd` (`Support isolated MariaDB fresh-install testing`)

## Research question

Can WikiTime initialize a **new, empty MariaDB data volume**, restore the pinned real-Wikipedia dataset, create its bitemporal correction history, pass the same automated tests, and launch the user interface without depending on the existing development database? Does a second setup run preserve the history without duplicating data?

## Isolation and method

The original development Compose project was left running and unchanged throughout this experiment. A second Compose project name and a different host port were used to avoid reusing its database volume or conflicting with its port.

| Environment | Docker Compose project | MariaDB host port | Streamlit port |
| --- | --- | ---: | ---: |
| Existing development setup | `wikitime` | `3307` | `8501` |
| Fresh-install test | `wikitime_freshcheck1` | `3308` | `8502` |

The following checks showed that the isolated test project did **not** already have a container or volume:

```bash
docker compose -p wikitime_freshcheck1 ps -a
docker volume ls --filter name=wikitime_freshcheck1
```

Both lists were empty. Then the experiment started the separate database:

```bash
WIKITIME_DB_PORT=3308 docker compose -p wikitime_freshcheck1 up -d --wait
WIKITIME_DB_PORT=3308 docker compose -p wikitime_freshcheck1 ps
docker compose ps
```

Docker reported creation of network `wikitime_freshcheck1_default`, volume `wikitime_freshcheck1_mariadb_data`, and container `wikitime_freshcheck1-db-1`. The fresh container was **healthy** and mapped `127.0.0.1:3308->3306/tcp`. A separate check found the original `wikitime-db-1` still **healthy**, mapped to `127.0.0.1:3307->3306/tcp`.

No database volume was deleted, recreated in place, or reset.

## First bootstrap: empty database

Run against the isolated database:

```bash
WIKITIME_DB_PORT=3308 python scripts/bootstrap_wikitime.py
```

Observed results (taken from the MariaDB/Python terminal output):

| Check | Observation |
| --- | --- |
| Schema | `Schema: creating missing Wikipedia tables...` |
| Articles imported | MariaDB, Herman Hollerith, Relational database, SQL, IBM, Bremen |
| New revisions | **72** |
| Already-present revisions | **0** |
| Zero-length periods skipped | **0** |
| Snapshot totals | **6 articles, 72 revisions** |
| Correction lab | Simulated mistake created and corrected |
| Preserved correction versions | **2**; original source unchanged |
| Final result | **`Bootstrap PASS`** |

The bootstrap used the committed, pinned `data/wiki_snapshot.json` file rather than depending on a live Wikipedia API request at setup time. It invoked the project's schema, importer, and correction scripts.

## Automated integration tests against the new database

```bash
WIKITIME_DB_PORT=3308 python -m unittest discover -s tests -v
```

**Observed:** `Ran 12 tests in 0.098s` followed by **`OK`**. Every test passed, including:

- Snapshot integrity: six distinct articles and 72 unique, complete, ordered revisions.
- Database integrity: exact counts and imported revisions matching the pinned snapshot.
- Temporal schema: existence of MariaDB system versioning and validity columns.
- Inclusive-start/exclusive-end validity boundaries and non-overlapping intervals.
- Two distinct system-time perspectives before and after the simulated correction.
- Preservation of the original Wikipedia source revision.
- No correction-lab match when the selected Wikipedia date is outside the revision's validity interval.

These are functional checks, not a benchmark; the reported duration is not a comparative performance result.

## Second bootstrap: repeatability

The **same** bootstrap was executed again against port `3308`, without deleting or resetting the fresh database:

```bash
WIKITIME_DB_PORT=3308 python scripts/bootstrap_wikitime.py
```

Observed:

```text
Schema: both Wikipedia tables already exist; keeping them.
New revisions: 0
Already present: 72
Zero-length periods skipped: 0
Snapshot: 6 articles, 72 revisions.
Correction lab: already corrected; preserving system history.
Correction lab: two versions; source untouched. PASS
Bootstrap PASS: WikiTime is ready for its 12 existing tests.
```

This verifies repeatability for this completed setup: a second invocation **did not create duplicate Wikipedia revisions or extra correction versions**. It does not establish safety for all possible partially completed or manually altered database states.

## Fresh-install user-interface checks

The second Streamlit app was launched in a separate Terminal tab with:

```bash
WIKITIME_DB_PORT=3308 python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8502
```

Streamlit announced `http://127.0.0.1:8502`, and screenshots of this address confirmed the following behavior:

| UI check | Input | Observed behavior |
| --- | --- | --- |
| Historical Article | MariaDB; 2026-11-20 at 12:00 UTC | Revision **1386178565**, original editor `GreenC bot`, Wikipedia validity 2026-11-17 03:34:02 through 2026-11-22 15:52:33 UTC |
| Bitemporal Lab | Same Wikipedia date/time | Before: `GreenC bto (SIMULATED IMPORT ERROR)`; after: `GreenC bot` |
| SQL viewpoint selector | Before / after correction | Displayed `FOR SYSTEM_TIME AS OF TIMESTAMP` viewpoint changed to the selected system-time checkpoint |
| Validity boundary | **Lab's separate** Wikipedia validity date 2026-11-16, time 12:00 UTC | Both cards displayed: `No row was valid on Wikipedia at this selected time.` |
| Source preservation | Lab comparison | Original Wikipedia editor remained `GreenC bot` |

The new database's UI showed these **system-time query checkpoints** (UTC):

| Perspective | `AS OF` checkpoint |
| --- | --- |
| Before correction | `2026-12-01 15:44:26.631501` |
| After correction | `2026-12-01 15:44:26.632836` |

These are selected viewpoints, not necessarily the exact insertion/update event timestamps: the application deliberately chooses a time *inside* each system-version interval. They differ from the original development experiment's November 30 timestamps. The fresh lab's SQL therefore reconstructed its own history rather than relying on a timestamp copied from the original database.

For the November 16 boundary test, the lower **What MariaDB stored** table continued to list both system versions. That is expected: the full-history table and the date-filtered before/after cards answer different questions.

## Technical interpretation

The experiment exercised two independent time dimensions:

1. **Wikipedia validity time** identifies when revision 1386178565 represented the article in the imported Wikipedia timeline.
2. **MariaDB system time** records when the local database stored the intentionally incorrect metadata and later stored the correction.

For the same valid Wikipedia instant, a historical system-time lookup returned the typo while a later system-time lookup returned the corrected editor name. The new MariaDB environment preserved both versions automatically. MariaDB documents `FOR SYSTEM_TIME AS OF` for historical viewpoints and `FOR SYSTEM_TIME ALL` for all versions; application-time and system-time describe distinct concepts.

## Limitations and follow-up

- **Not an independent-machine clone test.** This was a fresh database volume on the *same* developer Mac, using the existing working tree, Python environment, and cached Docker image. Another computer or clean clone would provide stronger portability evidence.
- **Dependencies and credentials were preconfigured.** The private `.env` values and Python packages were already available; This run did not independently verify credential creation or dependency installation; the current README documents those steps.
- **Pinned historical sample, not all Wikipedia history.** The dataset contains six articles and 72 selected revisions. Queries outside their captured coverage are not claims about Wikipedia's full historical record.
- **System time begins at local import/correction.** Loading a Wikipedia revision dated in November does not backdate MariaDB's automatically recorded system time to that Wikipedia edit date.
- **Very short correction intervals.** The fresh bootstrap applied the correction quickly. The system-time difference was microseconds; the interface's summary table rounds timestamps to seconds, while the SQL viewpoints retain microsecond precision.
- **Warnings, not failures.** Streamlit logged `use_container_width` deprecation notices while the app worked. These were warnings in the December 1 build, not test failures.
- **No cleanup was performed.** Both Docker volumes and both database instances were deliberately preserved after verification.
- **No formal cross-platform testing or failure-injection test** was performed in this run. Those remain possible future checks.

## Reproduction checklist for reviewers

From a clean checkout, configure the private `.env` from `.env.example`, install `requirements.txt` in a Python virtual environment, and start the MariaDB Compose service. On an **unused** host port and with a **new** Compose project name, the experiment can be repeated using the commands in the sections above. The `WIKITIME_DB_PORT=3308` prefix is necessary for Python, tests, and the fresh UI so they reach the isolated database. Do **not** run volume-deletion commands against the original project.

The root `README.md` is responsible for a complete first-time installation walkthrough, including secret setup and platform prerequisites. This report documents the *observed experiment* and does not replace that tutorial.

## References

- [MariaDB official documentation: System-Versioned Tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables)
- [MariaDB official documentation: Bitemporal Tables](https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/bitemporal-tables)
- Project code and tests: `scripts/bootstrap_wikitime.py`, `scripts/load_wikipedia.py`, `sql/02_bitemporal_schema.sql`, `sql/04_bitemporal_correction_lab.sql`, `sql/05_bitemporal_correction_results.sql`, `tests/test_snapshot.py`, and `tests/test_mariadb_integration.py`.
