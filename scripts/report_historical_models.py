"""Generate a reproducible report and SVG from the historical-model benchmark."""
import argparse
import hashlib
import html
import json
import math
import statistics as st
from pathlib import Path

MODELS = ('replay', 'direct', 'bitemporal')
LABELS = {'replay': 'Automatic replay', 'direct': 'Direct insertion',
          'bitemporal': 'Bitemporal'}
COLORS = {'replay': '#b45309', 'direct': '#64748b', 'bitemporal': '#087e83'}
ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def summarize(data, snapshot_hash):
    require(data['snapshot_sha256'] == snapshot_hash, 'Snapshot SHA-256 mismatch')
    require((data['source_articles'], data['source_revisions']) == (6, 72),
            'Unexpected source counts')
    trials, repeats = data['trials'], data['repeats']
    require(len(trials) == 3 and repeats == 5, 'Expected full three-trial benchmark')
    require(sorted(t['trial'] for t in trials) == [1, 2, 3], 'Unexpected trial identifiers')
    results = {}
    for m in MODELS:
        rows = [t['models'][m] for t in trials]
        for r in rows:
            require(r['source_content_and_metadata_verified'] is True, 'Source check failed')
            require((r['current_rows'], r['all_rows'], r['historical_rows']) ==
                    ((72, 72, 0) if m == 'bitemporal' else (6, 72, 66)),
                    'Unexpected row counts')
            samples = r['query_ms']['samples_ms']
            require(len(samples) == 144 * repeats and all(math.isfinite(x) and x >= 0 for x in samples),
                    'Unexpected lookup samples')
            require(r['lookup_checks_including_warmup'] == 144 * (repeats + 1),
                    'Unexpected lookup check count')
            require(math.isclose(st.median(samples), r['query_ms']['median_ms']), 'Median mismatch')
            require(math.isclose(sorted(samples)[math.ceil(.95 * len(samples))-1],
                                 r['query_ms']['p95_ms']), 'p95 mismatch')
        results[m] = {
            'import': [r['import_ms'] for r in rows],
            'query': [r['query_ms']['median_ms'] for r in rows],
            'p95': [r['query_ms']['p95_ms'] for r in rows],
            'storage': [(r['data_bytes_estimate'] + r['index_bytes_estimate']) / 1024 for r in rows],
        }
        require(all(math.isfinite(x) and x >= 0 for v in results[m].values() for x in v),
                'Invalid metric')
    return results


def figure(metrics):
    esc = html.escape
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="760" viewBox="0 0 1000 760">',
             '<rect width="1000" height="760" fill="#fff"/>',
             '<g font-family="Arial,sans-serif" fill="#233448">',
             '<text x="28" y="36" font-size="25" font-weight="bold">Historical modelling comparison</text>',
             '<text x="28" y="60" font-size="15">72 real revisions; three trial builds per model</text>']
    for i, (key, title, unit) in enumerate((('import', 'Import duration', 'ms'),
                                           ('query', 'Median historical lookup', 'ms'),
                                           ('p95', 'p95 historical lookup', 'ms'),
                                           ('storage', 'Allocated data and index estimate', 'KiB'))):
        top = 88 + i * 158
        maximum = max(x for m in MODELS for x in metrics[m][key]) or 1
        scale = 580 / maximum
        parts.append(f'<text x="28" y="{top}" font-size="18" font-weight="bold">{esc(title)}</text>')
        for j, m in enumerate(MODELS):
            y = top + 16 + j * 32
            vals = metrics[m][key]
            med = st.median(vals)
            parts.append(f'<text x="28" y="{y+17}" font-size="14">{LABELS[m]}</text>')
            parts.append(f'<rect x="188" y="{y}" width="{med*scale:.2f}" height="23" rx="3" fill="{COLORS[m]}"/>')
            for k, val in enumerate(vals):
                parts.append(f'<circle cx="{188+val*scale:.2f}" cy="{y+7+k*4}" r="4" fill="#203040" stroke="white" stroke-width="1"/>')
            parts.append(f'<text x="795" y="{y+17}" font-size="14">{med:.3f} {unit}</text>')
        parts.append(f'<line x1="188" x2="768" y1="{top+116}" y2="{top+116}" stroke="#cbd5e1"/>')
        parts.append(f'<text x="188" y="{top+132}" font-size="11">0</text>')
        parts.append(f'<text x="768" y="{top+132}" text-anchor="end" font-size="11">{maximum:.3f} {unit}</text>')
    parts.append('<text x="28" y="742" font-size="13">Bars: median of trial summaries. Dots: individual trial summaries. Storage is an engine estimate.</text></g></svg>')
    return '\n'.join(parts) + '\n'


def report(data, metrics, filename):
    med = lambda m, k: st.median(metrics[m][k])
    imp = lambda m: med(m, 'import')
    diff = (1 - imp('bitemporal') / imp('replay')) * 100
    direct_diff = (imp('bitemporal') / imp('direct') - 1) * 100
    measured = sum(len(t['models'][m]['query_ms']['samples_ms']) for t in data['trials'] for m in MODELS)
    checked = sum(t['models'][m]['lookup_checks_including_warmup'] for t in data['trials'] for m in MODELS)
    out = [
        '# Historical timestamp modelling comparison', '',
        '## Experiment and reproduction', '',
        f'- Evidence timestamp (UTC): `{data["utc"]}`.',
        f'- MariaDB: `{data["server_version"]}`; Python: `{data["python"]}`.',
        f'- Platform: `{data["platform"]}`.',
        f'- InnoDB buffer pool: {data["buffer_pool_bytes"]} bytes; secure_timestamp: `{data["secure_timestamp"]}`.',
        f'- Source: six articles, 72 pinned revisions; cutoff `{data["source_cutoff_utc"]}`.',
        f'- Snapshot SHA-256: `{data["snapshot_sha256"]}`.',
        f'- Three builds per model; {measured:,} measured lookups and {checked-measured:,} warm-up lookups across nine builds.',
        f'- Raw evidence: [{filename}]({filename}). Smoke run: [historical_models_smoke.json](historical_models_smoke.json).', '',
        'Run from the repository root with the usual virtual environment and `.env`.',
        'On the local primary MariaDB server, an administrator must first provision the isolated research schema:', '',
        '```sql', 'CREATE DATABASE IF NOT EXISTS wikitimeportionresearch;',
        "GRANT SELECT, INSERT, UPDATE, CREATE, DROP ON wikitimeportionresearch.* TO 'wikitime_loader'@'%';", '```', '',
        'The grant assumes the existing loader account has host `%`; check the account first.',
        'No privileges on the original `wikitime` schema need to change. The research script drops only the scratch tables it creates.', '',
        '```bash', 'WIKITIME_DB_PORT=3307 python scripts/benchmark_historical_models.py \\',
        '  --trials 3 --repeats 5 --output results/historical_models_repeat.json',
        '```', '',
        'To regenerate the published report and figure from the original evidence:', '',
        '```bash', 'python scripts/report_historical_models.py', '```', '',
        'To report the repeat without overwriting published evidence, use a separate output root (macOS/Linux):', '',
        '```bash', 'repeat_dir=$(mktemp -d)',
        'mkdir -p "$repeat_dir/data" "$repeat_dir/results"',
        'cp data/wiki_snapshot.json "$repeat_dir/data/"',
        'cp results/historical_models_repeat.json results/historical_models_smoke.json "$repeat_dir/results/"',
        'python scripts/report_historical_models.py --root "$repeat_dir" \\',
        '  --input "$repeat_dir/results/historical_models_repeat.json"',
        'echo "Repeat report and chart: $repeat_dir"', '```', '',
        '## Model semantics', '',
        '| Model | Wikipedia edit dates | System time | Current / history rows |', '| --- | --- | --- | ---: |',
        '| Automatic replay | Stored as source metadata; original-date AS OF requires translation | Actual replay times | 6 / 66 |',
        '| Direct insertion | Backfilled into system-time periods | Historical edit dates, not actual import dates | 6 / 66 |',
        '| Bitemporal | Separate application validity intervals | Actual database recording time | 72 / 0 |', '',
        'Each model uses the same article identifiers, revision identifiers, metadata and content. The script validates content hashes, all row counts, source timestamps, temporal continuity where applicable and lookups at revision starts and midpoints. Replay lookups use a mapping from the source revision to its recorded system timestamp; the benchmark does not include mapping construction or lookup overhead. Direct insertion and bitemporal lookups use the original source dates within the pinned coverage.', '',
        '## Measured results', '',
        'All values below are medians of the three per-trial summaries. p95 is the median of the three within-trial p95 values, not the pooled p95.', '',
        '| Model | Import (ms) | Lookup median (ms) | Lookup p95 (ms) | Data + index estimate (KiB) |', '| --- | ---: | ---: | ---: | ---: |',
    ]
    for m in MODELS:
        out.append(f'| {LABELS[m]} | {med(m,"import"):.3f} | {med(m,"query"):.3f} | {med(m,"p95"):.3f} | {med(m,"storage"):.3f} |')
    out += ['', '![Historical model measurements and trial variation](../docs/figures/historical-models.svg)', '',
            '### Individual trials', '', '| Model | Trial | Import (ms) | Lookup median (ms) | Lookup p95 (ms) | Storage estimate (KiB) |', '| --- | ---: | ---: | ---: | ---: | ---: |']
    for m in MODELS:
        for i in range(3):
            out.append(f'| {LABELS[m]} | {i+1} | '+ ' | '.join(f'{metrics[m][k][i]:.3f}' for k in ('import','query','p95','storage'))+' |')
    out += ['', '### Interpretation and design decision', '',
            f'In this workload, bitemporal import duration was {diff:.2f}% lower than replay and {abs(direct_diff):.2f}% {"higher" if direct_diff >= 0 else "lower"} than direct insertion at the median. Replay commits each revision separately, whereas the other strategies commit per article; this is a comparison of complete loading strategies, not isolated SQL execution speeds.', '',
            'WikiTime retains bitemporal modelling because historical validity and the time of database recording answer different questions. Direct insertion is useful when edit dates are intentionally treated as system dates; replay preserves the import sequence but needs a translation to recover original calendar-time revisions. A bitemporal initial import has 72 current system rows, each describing a distinct historical application interval, not 72 simultaneously valid revisions. The native interval correction lab separately demonstrates how subsequent corrections create system history.', '',
            '### Limitations', '',
            'The experiment uses a small recent pinned dataset, three trial builds, one local server and warm queries. It is not a statistical significance test or a universal ranking. Storage values are InnoDB data/index metadata estimates rather than physical disk consumption. The direct model leaves its last revision system-current beyond the snapshot cutoff, whereas bitemporal validity is bounded by the cutoff. The benchmark does not establish a multi-year partition distribution or large-scale crossover. Those require separate experiments.', '',
            'The comparison benchmark is independent of the existing 19-test regression suite. Fresh-install CI verification of the application does not by itself reproduce these timings.', '']
    return '\n'.join(out)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, default=ROOT/'results/historical_models_full.json')
    p.add_argument('--root', type=Path, default=ROOT)
    args = p.parse_args()
    root = args.root
    data = json.loads(args.input.read_text())
    h = hashlib.sha256((root/'data/wiki_snapshot.json').read_bytes()).hexdigest()
    metrics = summarize(data, h)
    output = root/'results/historical_models_2026-12-04.md'
    svg = root/'docs/figures/historical-models.svg'
    svg.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report(data, metrics, args.input.name), encoding='utf-8')
    svg.write_text(figure(metrics), encoding='utf-8')
    print('PASS: Full benchmark evidence validated; report and SVG generated.')
    for m in MODELS:
        print(LABELS[m], *(f'{st.median(metrics[m][k]):.3f}' for k in ('import','query','p95','storage')))


if __name__ == '__main__':
    main()
