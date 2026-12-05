# Wikipedia Dataset: Source and Attribution

## Dataset

This directory contains `wiki_snapshot.json`, a historical
Wikipedia revision dataset used by the WikiTime project.

The separate optional metadata-only dataset is described in [extended_metadata.md](extended_metadata.md). It is not loaded by the normal application setup.

The full-content dataset was downloaded from the English Wikipedia
MediaWiki Action API:

https://en.wikipedia.org/w/api.php

Retrieval script: `scripts/fetch_wikipedia.py`

Snapshot cutoff: 2026-11-30 00:00:00 UTC

The dataset contains:

- 6 Wikipedia articles
- 12 historical revisions per article
- 72 revisions in total

Each revision includes its original Wikipedia revision ID,
timestamp, editor name, edit summary, and article wikitext.

## Original articles and contributors

The article content was created by Wikipedia contributors.

The following links provide the articles and their
contributor histories:

1. [MariaDB](https://en.wikipedia.org/w/index.php?title=MariaDB&action=history)
2. [Herman Hollerith](https://en.wikipedia.org/w/index.php?title=Herman_Hollerith&action=history)
3. [Relational database](https://en.wikipedia.org/w/index.php?title=Relational_database&action=history)
4. [SQL](https://en.wikipedia.org/w/index.php?title=SQL&action=history)
5. [IBM](https://en.wikipedia.org/w/index.php?title=IBM&action=history)
6. [Bremen](https://en.wikipedia.org/w/index.php?title=Bremen&action=history)

## License

Wikipedia article text is available under the
Creative Commons Attribution-ShareAlike 4.0
International license:

https://creativecommons.org/licenses/by-sa/4.0/

The original article wikitext has not been rewritten
or modified for this dataset.

The API response metadata was reorganized into a JSON
structure suitable for importing into MariaDB.

The original Wikipedia content remains subject to its
applicable licenses.

## Reproducibility

Normal reproduction uses the committed file. The optional downloader below can overwrite the pinned snapshot; run it only in a separate research checkout if a new API sample is needed.

To retrieve a new sample, run:

    python3 scripts/fetch_wikipedia.py

The downloader uses a fixed historical cutoff.

This is a selected sample of Wikipedia history,
not a complete historical dump.

The application must not claim to show revisions
outside each article's downloaded coverage period.

Wikipedia may occasionally suppress or remove
historical revisions, which can affect later downloads.
