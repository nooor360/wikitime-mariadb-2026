#!/usr/bin/env python3
"""Validate archived compression evidence and generate Markdown and SVG."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
MODELS = ('plain', 'native', 'explicit')
LABELS = ('Uncompressed', 'Native compression', 'Explicit COMPRESS()')
COLORS = ('#64748b', '#0d7f85', '#ad520b')
REPORT = 'compression_2026-12-05.md'
FIGURE = 'compression-performance.svg'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(d, trials, repeats):
    require(len(d['trials']) == trials and d['repeats'] == repeats, 'Run dimensions')
    require(d['source']['articles'] == 6 and d['source']['revisions'] == 72, 'Source counts')
    require(d['source']['utf8_content_bytes'] == 4693391, 'Source size')
    count = 0
    for i, t in enumerate(d['trials'], 1):
        require(t['trial'] == i and sorted(t['order']) == sorted(MODELS), 'Trial order')
        require(set(t['models']) == set(MODELS), 'Model coverage')
        for model in MODELS:
            m = t['models'][model]
            require((m['current_rows'], m['all_rows'], m['historical_rows']) == (6,72,66), 'Row counts')
            require(m['logical_content_bytes'] == d['source']['utf8_content_bytes'], 'Logical bytes')
            require(m['all_content_sha256_and_periods_verified'] is True, 'Missing content verification')
            require(('COMPRESSED' in m['ddl'].upper()) == (model == 'native'), 'Compression DDL')
            require('WITH SYSTEM VERSIONING' in m['ddl'].upper(), 'Versioning DDL')
            n = m['sql_visible_payload_bytes']
            require(n == m['logical_content_bytes'] if model != 'explicit' else 0 < n < m['logical_content_bytes'], 'Payload length')
            require(m['warmup_reads'] == 72 and m['import_ms'] > 0, 'Timing setup')
            require(m['data_bytes_estimate'] > 0 and m['index_bytes_estimate'] >= 0, 'Allocation')
            q = m['historical_lookup']; samples = q['samples_ms']
            require(len(samples) == repeats*72 and all(math.isfinite(x) and x >= 0 for x in samples), 'Samples')
            expected = (median(samples), sorted(samples)[math.ceil(.95*len(samples))-1], min(samples), max(samples))
            for k, v in zip(('median_ms','p95_ms','min_ms','max_ms'), expected):
                require(math.isclose(q[k], v, rel_tol=1e-12, abs_tol=1e-12), 'Incorrect '+k)
            count += len(samples)
    return count


def metrics(m):
    return (m['import_ms'], m['historical_lookup']['median_ms'], m['historical_lookup']['p95_ms'],
            (m['data_bytes_estimate']+m['index_bytes_estimate'])/1024, m['sql_visible_payload_bytes'])


def chart(full):
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="770" viewBox="0 0 1100 770" role="img" aria-labelledby="title desc">',
           '<title id="title">Compression trade-offs for real Wikipedia revisions</title>',
           '<desc id="desc">Four bar panels compare import, median lookup, p95 lookup and allocated storage; dots show the three independent trial summaries.</desc>',
           '<rect width="1100" height="770" fill="#fff"/>', '<g font-family="Arial,sans-serif" fill="#243447">']
    def txt(x,y,s,size=15,weight='normal',anchor='start'):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{escape(str(s))}</text>')
    txt(24,36,'Real Wikipedia content compression',28,'bold')
    txt(24,61,'72 revisions | three builds per model | bars: medians; dots: individual trial summaries',15)
    for i, title in enumerate(('Import duration (ms)','Historical lookup median (ms)','Historical lookup p95 (ms)','Allocated data/index estimate (KiB)')):
        y = 90+i*158
        vals = [[metrics(t['models'][m])[i] for t in full['trials']] for m in MODELS]
        xmax = max(max(v) for v in vals)*1.04
        txt(24,y,title,19,'bold')
        for j,(label,color,v) in enumerate(zip(LABELS,COLORS,vals)):
            yy=y+19+j*31; w=620*median(v)/xmax
            txt(24,yy+17,label)
            out.append(f'<rect x="250" y="{yy}" width="{w:.2f}" height="23" rx="3" fill="{color}"/>')
            for x in v:
                out.append(f'<circle cx="{250+620*x/xmax:.2f}" cy="{yy+11.5}" r="4.5" fill="#203446" stroke="white" stroke-width="1"/>')
            txt(905,yy+17,f'{median(v):,.3f}' if i<3 else f'{median(v):,.0f}')
        out.append(f'<path d="M250 {y+116} H870" stroke="#cbd5e1"/>')
        txt(250,y+132,'0',12); txt(870,y+132,f'{xmax:,.3f}' if i<3 else f'{xmax:,.0f}',12,anchor='end')
    txt(24,752,'Warm reads include full payload transfer; allocation is engine metadata, not physical disk usage.',14)
    out.append('</g></svg>')
    return '\n'.join(out)+'\n'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--update-readme',action='store_true')
    args=p.parse_args()
    smoke=json.loads((ROOT/'results/compression_smoke.json').read_text())
    full=json.loads((ROOT/'results/compression_full.json').read_text())
    ns=validate(smoke,1,1); n=validate(full,3,10)
    require(smoke['source']==full['source'],'Source mismatch')
    digest=hashlib.sha256((ROOT/'data/wiki_snapshot.json').read_bytes()).hexdigest()
    require(digest==full['source']['sha256'],'Pinned snapshot checksum mismatch')
    v={m: [median([metrics(t['models'][m])[i] for t in full['trials']]) for i in range(5)] for m in MODELS}
    a,b,c=(v[m] for m in MODELS)
    reduction=lambda x,y: 100*(1-y/x)
    increase=lambda x,y: 100*(y/x-1)
    lines=['# Compression of real Wikipedia revision content','','## Scope and protocol','',
           f'- Recorded UTC: `{full["utc"]}`; MariaDB `{full["server_version"]}`; Python `{full["python"]}`.',
           f'- Client `{full["platform"]}`; isolated schema `{full["database"]}`, port {full["port"]}; buffer pool {full["buffer_pool_bytes"]//2**20} MiB; secure_timestamp `{full["secure_timestamp"]}`.',
           f'- Native column compression threshold {full["column_compression_threshold"]} bytes; zlib level {full["column_compression_zlib_level"]}.',
           f'- Six articles, 72 revisions, 4,693,391 UTF-8 bytes; snapshot SHA-256 `{digest}`.',
           f'- Three builds per model, {n:,} timed lookups and 648 warm-up lookups; smoke run: {ns} timed lookups and 216 warm-ups.',
           '- Each build uses the same direct historical timestamp mapping, 66 historical and six current records, InnoDB DYNAMIC row format and logical schema.',
           '- One INSERT per revision and one commit per article for all models. Import timing excludes DDL, validation and ANALYZE.',
           '- Lookup timing includes database execution and complete decoded payload transfer, not correctness assertions. All 72 revision start times are queried; six refer to current rows.',
           '- Build and lookup orders use the recorded seed. No controlled cold-cache or concurrent workload protocol.','',
           '## Models','','- Plain: `LONGBLOB NOT NULL`, insert and retrieve original bytes.',
           '- Native: `LONGBLOB COMPRESSED NOT NULL`, transparent column compression.',
           '- Explicit: `LONGBLOB NOT NULL`, `COMPRESS()` at insertion and `UNCOMPRESS()` at retrieval.','',
           '## Results','','Medians of three trial summaries; p95 is the median of per-trial nearest-rank p95s, not a pooled percentile. Allocation is `DATA_LENGTH + INDEX_LENGTH` after ANALYZE, not physical disk usage.','',
           '| Metric | '+' | '.join(LABELS)+' |','| --- | ---: | ---: | ---: |']
    for i,label in enumerate(('Import (ms)','Lookup median (ms)','Lookup p95 (ms)','Allocated KiB','SQL-visible payload bytes')):
        lines.append('| '+label+' | '+' | '.join(f'{v[m][i]:,.3f}' if i<3 else f'{v[m][i]:,.0f}' for m in MODELS)+' |')
    lines+=['',f'![Compression trade-offs](../docs/figures/{FIGURE})','','### Per-trial results','',
            '| Trial | Model | Import ms | Lookup median / p95 ms | Allocated KiB |','| ---: | --- | ---: | ---: | ---: |']
    for t in full['trials']:
        for model,label in zip(MODELS,LABELS):
            x=metrics(t['models'][model]); lines.append(f'| {t["trial"]} | {label} | {x[0]:.3f} | {x[1]:.3f} / {x[2]:.3f} | {x[3]:,.0f} |')
    lines+=['','## Interpretation and limitations','',
            f'- Both compressed models reduced the allocation estimate by {reduction(a[3],b[3]):.2f}% and {reduction(a[3],c[3]):.2f}% respectively.',
            f'- Explicit compression reduced SQL-visible payload bytes by {reduction(a[4],c[4]):.2f}%; its length includes the compression format overhead. Native compression exposes the original decoded length, so that number cannot quantify its physical compressed payload.',
            f'- Native and explicit compression increased median lookup latency by {increase(a[1],b[1]):.1f}% and {increase(a[1],c[1]):.1f}% and import duration by {increase(a[0],b[0]):.1f}% and {increase(a[0],c[0]):.1f}%.',
            '- The native model had the same allocation estimate and lower observed import and lookup medians than explicit compression. Three builds do not establish statistical significance.',
            '- The benchmark verified all content hashes, stored periods and every lookup. The offline generator checks recorded success flags, sample statistics and the pinned snapshot checksum; it does not rerun MariaDB.',
            '- The six-article corpus and single-machine warm-read measurements do not establish general compression ratios, throughput, or performance at larger scales.',
            '- WikiTime retains its existing bitemporal application schema; compression is an evaluated alternative, not a migration. The experimental tables are system-versioned, not the production bitemporal tables.','',
            '## Reproduction','','Use the normal virtual environment and provision the isolated research schema if needed, as described in the [historical modelling report](historical_models_2026-12-04.md). Do not grant extra privileges on the application schema.','',
            '```bash','WIKITIME_DB_PORT=3307 python scripts/benchmark_compression.py \\', '  --trials 1 --repeats 1 --output results/compression_repeat_smoke.json','WIKITIME_DB_PORT=3307 python scripts/benchmark_compression.py \\', '  --trials 3 --repeats 10 --output results/compression_repeat_full.json','python scripts/report_compression.py','```','',
            'The generator intentionally reads the archived original full and smoke files, not the newly named repeat files. Choose unused filenames for repeated benchmarks.','',
            '- [Full raw evidence](compression_full.json)','- [Smoke raw evidence](compression_smoke.json)','- [Benchmark](../scripts/benchmark_compression.py)','- [Report generator](../scripts/report_compression.py)','']
    section=f'''### Compression of real historical content

Three equivalent system-versioned storage models compare uncompressed
content, native MariaDB column compression and explicit SQL compression.
Nine builds and {n:,} timed lookups use the 72 pinned full-content revisions.
All content hashes and historical periods were verified.

Both compression approaches reduced estimated allocation by
{reduction(a[3],b[3]):.2f}%, with median lookup latency increases of
{increase(a[1],b[1]):.1f}% (native) and {increase(a[1],c[1]):.1f}% (explicit).
The application schema remains unchanged. These are single-machine
warm-read measurements, not universal performance guarantees.

![Real-content compression trade-offs](docs/figures/{FIGURE})

- [Full research report](results/{REPORT})
- [Raw measurements](results/compression_full.json)
- [Benchmark implementation](scripts/benchmark_compression.py)
- [Report generator](scripts/report_compression.py)

'''
    if args.update_readme:
        rp=ROOT/'README.md'; text=rp.read_text(); first=text.splitlines()[0]
        anchor='## 2. Quick start: reproduce from a fresh clone'
        require(text.count(anchor)==1,'README anchor mismatch; no files written')
        if section not in text:
            require('### Compression of real historical content' not in text,'Existing compression section differs')
            text=text.replace(anchor,section+anchor,1)
        require(text.splitlines()[0]==first,'Area declaration changed')
    (ROOT/'docs/figures').mkdir(parents=True,exist_ok=True)
    (ROOT/'results'/REPORT).write_text('\n'.join(lines),encoding='utf-8')
    (ROOT/'docs/figures'/FIGURE).write_text(chart(full),encoding='utf-8')
    if args.update_readme: rp.write_text(text,encoding='utf-8')
    print(f'PASS: Nine builds, {n:,} timed lookups; smoke {ns} timed lookups validated.')
    print('PASS: Snapshot checksum, row counts, recorded integrity checks and statistics validated.')
    print('PASS: Report and SVG generated.')
    if args.update_readme: print('PASS: README updated; Area 3 declaration preserved.')


if __name__=='__main__':
    main()
