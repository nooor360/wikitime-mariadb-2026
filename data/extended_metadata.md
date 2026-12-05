# Extended Wikipedia revision metadata

Optional research dataset only; the original `wiki_snapshot.json` and the quickstart remain unchanged.

- Source: [English Wikipedia MediaWiki API](https://en.wikipedia.org/w/api.php).
- Cutoff (exclusive): `2026-11-30T00:00:00Z`.
- Compressed file: `wiki_extended_metadata.json.gz`; SHA-256 `2f2fee465146e882e0553745139a971ca23cf4f13d5a3b3d52964f75a653ea16`.
- Contains public page identifiers, revision identifiers, parent identifiers, UTC timestamps and reported content sizes; no revision text or editor identities.
- Six API collections completed without reaching the 20,000-per-page cap; accessible revision history only. 18 parent-chain discontinuities are retained.
- Wikipedia source material is not relicensed under the project MIT software licence. See [Wikipedia copyright information](https://en.wikipedia.org/wiki/Wikipedia:Copyrights).

| Article | Page ID | Revisions |
| --- | ---: | ---: |
| [MariaDB](https://en.wikipedia.org/?curid=24960699) | 24960699 | 1,019 |
| [Herman Hollerith](https://en.wikipedia.org/?curid=13969) | 13969 | 1,566 |
| [Relational database](https://en.wikipedia.org/?curid=25873) | 25873 | 1,754 |
| [SQL](https://en.wikipedia.org/?curid=29004) | 29004 | 4,842 |
| [IBM](https://en.wikipedia.org/?curid=40379651) | 40379651 | 8,234 |
| [Bremen](https://en.wikipedia.org/?curid=9420388) | 9420388 | 2,092 |

For reproducibility use the pinned file. A fresh API retrieval can change due to source availability; it is not guaranteed to match the pinned checksum. To retrieve a new optional copy:

```bash
python scripts/fetch_extended_history.py --max-per-article 20000 \
  --output ~/Downloads/WikiTime-extended-repeat.json.gz
```

[Research report](../results/yearly_partitions_2026-12-05.md)
