# Contributing to WikiTime

WikiTime is an educational MariaDB temporal-table tutorial. Changes should be reproducible, preserve source data and distinguish measured results from proposals.

## Setup and verification

Clone the repository, start Docker and use Python 3.12 or 3.13 (both verified in CI). From the repository root:

```bash
python3 scripts/quickstart.py --check
```

This creates local credentials only when missing, installs pinned dependencies, starts MariaDB, bootstraps twice and runs the tests. See [README setup](README.md#2-quick-start-reproduce-from-a-fresh-clone) for manual setup and Windows instructions. With the environment activated, use `python -m unittest discover -s tests -v` to repeat the suite.

## Make changes safely

- Use a topic branch and keep changes focused. Review `git diff` and `git diff --check` before committing.
- Keep `.env`, passwords, tokens, virtual environments and database files out of Git. Do not publish private credentials in logs or screenshots.
- Preserve the pinned Wikipedia snapshot for normal tests. Do not run the optional snapshot downloader as part of ordinary setup; it can overwrite the fixture.
- Preserve source revision IDs, text, editor names and original timestamps. Use clearly labelled synthetic records for correction experiments.
- Keep application-time intervals half-open `[start, end)` and distinguish them from system-time intervals; use UTC.
- Run destructive research only in isolated, explicitly named scratch tables or a disposable database. Do not remove the main or freshcheck data volumes. Avoid `docker compose down --volumes` on existing workspaces.

## Research and review checklist

- Provide copyable commands, MariaDB version, parameters, expected output and actual observed results.
- Use repeated measurements where meaningful; retain raw samples, describe units and aggregation, and report variability and limitations. Do not treat optimizer estimates as measured row visits.
- Add or update tests for changed behaviour, including temporal boundaries and source-data invariants. Test relevant Streamlit navigation paths if the UI changes.
- Keep SQL examples and the README synchronized with implementation; regenerate the original benchmark figures with `python scripts/plot_temporal_benchmark.py` and the archived research reports with the `scripts/report_*.py` generators. See the [research guide](docs/research_guide.md#three-levels-of-verification).
- In a pull request, summarize the purpose, verification commands/results, data effects and any known limitations. Ensure the CI workflow passes before merging.
- Keep Wikipedia attribution and its applicable licenses intact (see [data attribution](data/README.md)). Only contribute material you have the right to share.
