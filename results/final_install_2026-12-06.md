# Final independent installation verification

## Environment

- Date: December 6, 2026
- Verified source commit: `6724369`
- Platform: Apple Silicon macOS
- Python: 3.13.7
- MariaDB: 11.8.10
- Docker Engine: 29.10.1
- Docker Compose: 5.8.1
- Database port: 3309
- Streamlit port: 8503

## Installation isolation

A new clone was obtained directly from the public GitHub
repository. No existing virtual environment or credentials
were present in the clone.

Fresh private credentials were generated manually to allow
a separate database port and Compose project. The quickstart
created a new virtual environment, installed dependencies,
and initialized an independent database volume.

The original database instances on ports 3307 and 3308
remained running.

## Verification results

| Check | Result |
| --- | --- |
| Fresh dependency installation | PASS |
| Independent database initialization | PASS |
| Initial snapshot import | 72 new revisions |
| Repeat snapshot import | 0 new revisions |
| Existing revisions preserved | 72 |
| Article count | 6 |
| Correction lab system versions | 2 |
| Native portion lab current intervals | 3 |
| Native portion lab total versions | 4 |
| Automated tests | 63/63 passed |
| Test execution time | 16.260 seconds |
| Git working directory | Clean |
| Streamlit browser launch | PASS |

## Manual browser acceptance

The application was launched from the fresh clone on
port 8503 using its newly installed Python environment.

The project author confirmed successful manual operation
of the workspace functionality, including Article,
Timeline, Compare revisions, System History, SQL Explained,
and Correction Lab.

## Independent automated verification

The same source commit also passed the Linux verification
workflow on Python 3.12 and Python 3.13.

[GitHub Actions verification run 33](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/47699138140)

## Scope and limitations

This verification demonstrates reproducible installation
and functional operation in the tested environment.
It does not establish universal platform compatibility
or production-scale reliability.

The default automatic credential-generation path was not
exercised during this particular fresh installation because
an isolated database port was configured manually.
