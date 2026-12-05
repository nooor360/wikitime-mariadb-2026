#!/usr/bin/env python3
"""Validate the preserved yearly partition experiment and render its report."""
import argparse
from collections import Counter
from hashlib import sha256
from html import escape
import gzip
import json
import math
from pathlib import Path
from statistics import median

MODELS = ('replay_yearly', 'direct_yearly', 'direct_plain')
LABELS = ('Replay yearly', 'Direct yearly', 'Direct unpartitioned')
COLORS = ('#b45309', '#087e83', '#64748b')
REPORT = 'yearly_partitions_2026-12-05.md'
DATA = 'wiki_extended_metadata.json.gz'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def validate(run, n, trials, repeats, digest, source):
    require(run['dataset']['sha256'] == digest, 'Dataset checksum mismatch')
    require(run['dataset']['used_count'] == n and run['dataset']['source_count'] == 19507, 'Dataset count')
    require(run['repeats'] == repeats and len(run['trials']) == trials, 'Trial protocol')
    require([t['trial'] for t in run['trials']] == list(range(1, trials+1)), 'Trial numbering')
    selected = [a['revisions'][:run['dataset']['limit_per_article'] or None] for a in source['articles'].values()]
    source_years = Counter(r['timestamp'][:4] for g in selected for r in g)
    expected_years = Counter(r['timestamp'][:4] for g in selected for r in g[1:])
    require(dict(source_years) == run['dataset']['used_source_years'], 'Source years')
    for t in run['trials']:
        require(set(t['models']) == set(t['order']) == set(MODELS), 'Model coverage')
        expected_ids = {g[i]['revid']: g[i]['timestamp'] for g in selected for i in sorted({0,len(g)//4,len(g)//2,3*len(g)//4,len(g)-1})}
        for model, m in t['models'].items():
            require((m['current'],m['history'],m['all']) == (6,n-6,n), 'Row counts')
            require(m['import_ms'] > 0 and m['allocation_estimate_bytes'] > 0, 'Invalid metrics')
            years = Counter(m['history_end_years'])
            require(sum(years.values()) == n-6, 'History sum')
            require(years == (Counter({'2026':n-6}) if model == 'replay_yearly' else expected_years), 'History years')
            parts = m['partitions']
            if model == 'direct_plain':
                require(not parts, 'Unexpected partitions')
            else:
                require(len(parts) == 28 and len({p['name'] for p in parts}) == 28, 'Partition count')
                require(sum(p['exact_current'] for p in parts) == 6, 'Current partition count')
                require(sum(p['exact_history'] for p in parts) == n-6, 'History partition count')
                actual = Counter()
                for p in parts:
                    require(p['exact_history'] == sum(p['history_end_years'].values()), 'Per partition count')
                    actual.update(p['history_end_years'])
                    if p['description'] == 'CURRENT':
                        require(p['exact_current'] == 6 and p['exact_history'] == 0, 'Current partition')
                    else:
                        require(p['exact_current'] == 0, 'Current in history partition')
                        require(all(int(y)+1 == int(p['description'][:4]) for y in p['history_end_years']), 'Year boundary')
                require(actual == years, 'Partition year reconciliation')
                require(sum(p['data_bytes_estimate']+p['index_bytes_estimate'] for p in parts) == m['allocation_estimate_bytes'], 'Partition allocation reconciliation')
            for key, count in [('current_query',repeats),('historical_lookup',repeats*len(expected_ids))]:
                q = m[key]
                vals = q['samples_ms']
                require(len(vals)==count and all(math.isfinite(x) and x>0 for x in vals), 'Sample counts')
                require(math.isclose(median(vals),q['median_ms']) and math.isclose(sorted(vals)[math.ceil(.95*count)-1],q['p95_ms']), 'Summary mismatch')
            require(len(m['historical_explains'])==len(expected_ids) and {x['revision_id'] for x in m['historical_explains']}==set(expected_ids), 'Lookup coverage')
            if model.startswith('direct'):
                require(all(x['as_of']==expected_ids[x['revision_id']].replace('T',' ').rstrip('Z') for x in m['historical_explains']), 'Original timestamp lookup')
            require(len(m['current_explain'])==1 and all(x['plan'] for x in m['historical_explains']), 'Missing plan')
    return sum(len(m[k]['samples_ms']) for t in run['trials'] for m in t['models'].values() for k in ('current_query','historical_lookup'))


def vals(run, model, key, sub=None):
    a = [t['models'][model][key] for t in run['trials']]
    return [v[sub] for v in a] if sub else a


def med(run, model, key, sub=None):
    return median(vals(run,model,key,sub))


def svg_start(w,h):
    return [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">',f'<rect width="{w}" height="{h}" fill="#ffffff"/>','<g font-family="Arial, sans-serif" fill="#203247">']


def txt(x,y,s,size=15,weight=400,anchor='start'):
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{escape(str(s))}</text>'


def rect(x,y,w,h,c):
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{c}" rx="2"/>'


def distribution(run):
    lines=svg_start(1080,505)
    lines += [txt(32,42,'Historical row placement by system-time end year',25,700),txt(32,68,'Exact partition counts | 19,501 historical rows in each model; six current rows excluded',15)]
    for i,model in enumerate(MODELS[:2]):
        y=105+i*184
        counts=run['trials'][0]['models'][model]['history_end_years']
        maximum=max(counts.values())
        lines += [txt(32,y,LABELS[i]+f' — {len(counts)} populated history years',19,700),txt(1040,y,f'Panel maximum: {maximum:,} rows',13,400,'end')]
        for j,year in enumerate(range(2001,2027)):
            x=55+j*38
            v=counts.get(str(year),0)
            if v: lines.append(rect(x,y+128-108*v/maximum,26,108*v/maximum,COLORS[i]))
            if j%2==0 or year==2026: lines.append(txt(x+13,y+145,str(year)[2:],11,400,'middle'))
        lines.append(f'<path d="M50 {y+128}H1040" stroke="#cbd5e1"/>')
    lines += [txt(32,475,'Panels use independent vertical scales. Year labels are abbreviated (01 = 2001).',14),'</g></svg>']
    return '\n'.join(lines)+'\n'


def performance(run):
    lines=svg_start(1080,795)
    lines += [txt(32,42,'Yearly partitioning: measured trade-offs',25,700),txt(32,68,'Three trial builds per model | bars: medians; dots: individual trial summaries',15)]
    specs=[('Import duration (ms)','import_ms',None,1),('Current query median (ms)','current_query','median_ms',1),('Historical lookup median (ms)','historical_lookup','median_ms',1),('Allocated data/index estimate (MiB)','allocation_estimate_bytes',None,2**20)]
    for i,(label,key,sub,div) in enumerate(specs):
        y=110+i*165
        samples=[[v/div for v in vals(run,m,key,sub)] for m in MODELS]
        maximum=max(map(max,samples))
        lines.append(txt(32,y,label,19,700))
        for j,a in enumerate(samples):
            yy=y+19+j*36
            lines += [txt(32,yy+18,LABELS[j],15),rect(246,yy,610*median(a)/maximum,24,COLORS[j]),txt(910,yy+18,f'{median(a):,.3f}',15)]
            for v in a: lines.append(f'<circle cx="{246+610*v/maximum:.2f}" cy="{yy+12}" r="4.5" fill="#203247" stroke="white"/>')
        lines.append(txt(246,y+143,'0',12))
        lines.append(txt(856,y+143,f'{maximum:,.3f}',12,400,'end'))
    lines += [txt(32,779,'Replay commits per revision; direct insertion commits per article. Storage is an engine estimate.',14),'</g></svg>']
    return '\n'.join(lines)+'\n'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument('--update-readme',action='store_true')
    args=p.parse_args(); root=args.root
    raw=(root/'data'/DATA).read_bytes(); digest=sha256(raw).hexdigest(); source=json.loads(gzip.decompress(raw))
    full=read(root/'results/yearly_partitions_full.json'); smoke=read(root/'results/yearly_partitions_smoke.json')
    require(source['source']=='https://en.wikipedia.org/w/api.php' and source['cutoff_exclusive']==full['dataset']['cutoff_exclusive'], 'Source identity')
    require(all(a['status']=='complete' and not a['continuation'] for a in source['articles'].values()), 'Incomplete collection')
    require(len(source['articles'])==6 and len({r['revid'] for a in source['articles'].values() for r in a['revisions']})==19507, 'Source uniqueness')
    for title,a in source['articles'].items():
        rev=a['revisions']; meta=full['dataset']['articles'][title]
        require(len(rev)==meta['count'] and a['pageid']==meta['pageid'], 'Article metadata')
        require(all(x['timestamp']<y['timestamp'] for x,y in zip(rev,rev[1:])), 'Chronology')
        require(sum(y['parentid']!=x['revid'] for x,y in zip(rev,rev[1:]))==meta['parent_chain_discontinuities'], 'Parent chain count')
    n=validate(full,19507,3,10,digest,source); ns=validate(smoke,30,1,3,digest,source)
    a,b,c=MODELS
    speed=med(full,c,'current_query','median_ms')/med(full,b,'current_query','median_ms')
    imp=med(full,a,'import_ms')/med(full,b,'import_ms')
    hist=med(full,b,'historical_lookup','median_ms')/med(full,c,'historical_lookup','median_ms')
    storage=med(full,b,'allocation_estimate_bytes')/med(full,c,'allocation_estimate_bytes')
    lines=['# Yearly system-time partitioning with real Wikipedia revision metadata','', '## Scope and protocol','',f'- Recorded UTC: `{full["utc"]}`; MariaDB `{full["server_version"]}`; Python `{full["python"]}`.',f'- Client `{full["platform"]}`; isolated schema `{full["database"]}`, port {full["port"]}; buffer pool {full["buffer_pool_bytes"]//2**20} MiB; secure_timestamp `{full["secure_timestamp"]}`.',f'- Six pages, 19,507 accessible metadata records, cutoff exclusive `{full["dataset"]["cutoff_exclusive"]}`. No full revision text in this dataset.',f'- Three builds per model, {n:,} timed reads and 279 warm-up queries; smoke run: {ns} timed reads. Each full build times ten repetitions of one current query and 30 historical lookups.', '- Replay commits per revision; direct insertion batches rows and commits per article. Import timings exclude DDL and subsequent validation/ANALYZE. Historical replay queries use measured import-time mappings, not original Wikipedia dates.', '- Table creation order is seeded; the first and third trials share the same order. No concurrent workload or cold-cache protocol was controlled.','', '## Dataset provenance','',f'SHA-256 of compressed dataset: `{digest}`. See [dataset notes](../data/extended_metadata.md).','', '| Article | Revisions | First edit (UTC) | Last edit (UTC) | Parent-chain discontinuities |','| --- | ---: | --- | --- | ---: |']
    for title,m in full['dataset']['articles'].items():
        lines.append(f'| {title} | {m["count"]:,} | {m["first"]} | {m["last"]} | {m["parent_chain_discontinuities"]} |')
    lines+=['','## Results','', 'Values are medians of three trial summaries. Query p95s are medians of trial p95s, not pooled percentiles. Allocation is engine metadata, not disk usage.','', '| Metric | '+' | '.join(LABELS)+' |','| --- | ---: | ---: | ---: |']
    for label,key,sub,div in [('Import (ms)','import_ms',None,1),('Current median (ms)','current_query','median_ms',1),('Current p95 (ms)','current_query','p95_ms',1),('Historical median (ms)','historical_lookup','median_ms',1),('Historical p95 (ms)','historical_lookup','p95_ms',1),('Allocated MiB','allocation_estimate_bytes',None,2**20)]:
        lines.append('| '+label+' | '+' | '.join(f'{med(full,m,key,sub)/div:,.3f}' for m in MODELS)+' |')
    lines+=['','![Measured performance and allocation](../docs/figures/yearly-partition-performance.svg)','','### Per-trial results','', '| Trial | Model | Import ms | Current median / p95 ms | Historical median / p95 ms | Allocation MiB | EXPLAIN rows (estimate) |','| ---: | --- | ---: | ---: | ---: | ---: | ---: |']
    for t in full['trials']:
        for model,label in zip(MODELS,LABELS):
            m=t['models'][model]; q=m['current_query']; h=m['historical_lookup']
            lines.append(f'| {t["trial"]} | {label} | {m["import_ms"]:.3f} | {q["median_ms"]:.3f} / {q["p95_ms"]:.3f} | {h["median_ms"]:.3f} / {h["p95_ms"]:.3f} | {m["allocation_estimate_bytes"]/2**20:.3f} | {m["current_explain"][0]["rows"]} |')
    lines+=['','## Exact yearly partition distribution','', 'All builds contained six current and 19,501 historical rows. Both yearly models used 28 partitions, including one current partition and one empty future history partition. Direct insertion filled 26 history partitions; replay filled only the 2026 history partition. Counts refer to ROW_END (next revision time for direct insertion), not revision start year.','', '![Exact historical row distribution](../docs/figures/yearly-partition-distribution.svg)','','| End year | Replay history | Direct history |','| --- | ---: | ---: |']
    for y in range(2001,2027):
        lines.append(f'| {y} | {full["trials"][0]["models"][a]["history_end_years"].get(str(y),0):,} | {full["trials"][0]["models"][b]["history_end_years"].get(str(y),0):,} |')
    lines+=['','## Interpretation and limitations','',f'- Direct yearly insertion was {imp:.2f}x faster than replay in this import protocol; batching and commit frequency confound the comparison. It is not a pure engine feature speedup.',f'- Holding the direct timestamp model constant, yearly partitioning yielded a {speed:.2f}x current-read speedup ({100*(1-1/speed):.1f}% lower median latency). EXPLAIN estimates were six rows versus 19,304–19,802 rows. These are estimates, not actual examined-row measurements.',f'- Yearly partitioning increased estimated allocation by {(storage-1)*100:.1f}% and historical lookup median latency by {(hist-1)*100:.1f}% relative to unpartitioned direct insertion.', '- Replay preserves recording time but not original dates in its system period; original dates remain in source_time. Direct insertion backdates system time. The primary bitemporal application preserves both axes instead of conflating them.', '- Source history has 18 parent-chain discontinuities; the benchmark chains accessible adjacent revision timestamps rather than inventing missing records. The API collection is not proof of all edits ever made.', '- This is a small, metadata-only, single-machine experiment with three builds per model. The six selected pages do not represent all Wikipedia. No universal crossover or throughput claim follows.', '', '### MariaDB restriction observed during smoke testing','', 'Combining `PARTITION (name)` and `FOR SYSTEM_TIME ALL` in this experiment failed with error 4142. The corrected per-partition query is:','', '```sql','SELECT ROW_END, COUNT(*) FROM scratch_table PARTITION (p0)','GROUP BY ROW_END;','```','', 'The corrected query exposes the partition rows; the sum of exact per-partition counts was reconciled with the whole-table system history. `scratch_table` is an illustrative name.','', '## Reproduction','', 'Use the normal virtual environment and provision the isolated research schema as an administrator if it does not already exist. Check the loader account host before granting; do not broaden permissions on the application schema.','', '```sql','CREATE DATABASE IF NOT EXISTS wikitimeportionresearch;',"GRANT SELECT, INSERT, UPDATE, CREATE, DROP", "ON wikitimeportionresearch.* TO 'wikitime_loader'@'%';",'```','', 'Use the pinned compressed metadata file, rather than a live redownload, to reproduce the same dataset. The benchmark requires fresh output filenames.','', '```bash','WIKITIME_DB_PORT=3307 python scripts/benchmark_yearly_partitions.py \\',f'  --input data/{DATA} --trials 3 --repeats 10 \\', '  --output results/yearly_partitions_repeat.json','python scripts/report_yearly_partitions.py','```','', 'The report generator intentionally reads the preserved smoke and full evidence, not the new repeat file. The benchmark verifies stored metadata, interval chains and query results against the selected source data and removes its scratch tables. The report generator revalidates the recorded counts, samples, statistics and plan coverage offline; it does not rerun MariaDB.','', '- [Raw full evidence](yearly_partitions_full.json)','- [Raw smoke evidence](yearly_partitions_smoke.json)','- [Benchmark](../scripts/benchmark_yearly_partitions.py)','- [Report generator](../scripts/report_yearly_partitions.py)','']
    notes=['# Extended Wikipedia revision metadata','','Optional research dataset only; the original `wiki_snapshot.json` and the quickstart remain unchanged.','','- Source: [English Wikipedia MediaWiki API](https://en.wikipedia.org/w/api.php).',f'- Cutoff (exclusive): `{source["cutoff_exclusive"]}`.',f'- Compressed file: `{DATA}`; SHA-256 `{digest}`.','- Contains public page identifiers, revision identifiers, parent identifiers, UTC timestamps and reported content sizes; no revision text or editor identities.','- Six API collections completed without reaching the 20,000-per-page cap; accessible revision history only. 18 parent-chain discontinuities are retained.','- Wikipedia source material is not relicensed under the project MIT software licence. See [Wikipedia copyright information](https://en.wikipedia.org/wiki/Wikipedia:Copyrights).','', '| Article | Page ID | Revisions |','| --- | ---: | ---: |']
    for title,m in full['dataset']['articles'].items(): notes.append(f'| [{title}](https://en.wikipedia.org/?curid={m["pageid"]}) | {m["pageid"]} | {m["count"]:,} |')
    notes+=['','For reproducibility use the pinned file. A fresh API retrieval can change due to source availability; it is not guaranteed to match the pinned checksum. To retrieve a new optional copy:', '', '```bash','python scripts/fetch_extended_history.py --max-per-article 20000 \\', '  --output ~/Downloads/WikiTime-extended-repeat.json.gz','```','','[Research report](../results/'+REPORT+')','']
    section=f'''### Real historical metadata and yearly system-time partitioning

An optional pinned dataset contains 19,507 accessible Wikipedia revision
metadata records across six articles (2001–2026), separate from the
72 full-content quickstart revisions. Nine experimental builds and
{n:,} timed queries compare automatic replay, direct yearly insertion
and direct unpartitioned insertion. All builds retained six current and
19,501 historical records.

Direct backdating populated 26 history-end years; replay populated one.
For the direct model, yearly partitioning yielded a {speed:.2f}x current-read
speedup, but increased allocated storage estimates by {(storage-1)*100:.1f}% and
historical lookup median latency by {(hist-1)*100:.1f}%. Import timings also
reflect different commit batching. These are single-machine measurements,
not universal performance guarantees.

![Exact yearly history distribution](docs/figures/yearly-partition-distribution.svg)

![Yearly partition performance](docs/figures/yearly-partition-performance.svg)

- [Full research report](results/{REPORT})
- [Extended dataset provenance](data/extended_metadata.md)
- [Raw full evidence](results/yearly_partitions_full.json)
- [Reproducible benchmark](scripts/benchmark_yearly_partitions.py)

'''
    if args.update_readme:
        rp=root/'README.md'; text=rp.read_text(); first=text.splitlines()[0]; anchor='## 2. Quick start: reproduce from a fresh clone'
        require(text.count(anchor)==1,'README anchor mismatch; no files written')
        if section not in text:
            require('### Real historical metadata and yearly system-time partitioning' not in text,'Existing section differs')
            text=text.replace(anchor,section+anchor,1)
        require(text.splitlines()[0]==first,'Area declaration changed')
    (root/'docs/figures').mkdir(parents=True,exist_ok=True)
    (root/'results'/REPORT).write_text('\n'.join(lines))
    (root/'data/extended_metadata.md').write_text('\n'.join(notes))
    (root/'docs/figures/yearly-partition-distribution.svg').write_text(distribution(full))
    (root/'docs/figures/yearly-partition-performance.svg').write_text(performance(full))
    if args.update_readme: rp.write_text(text)
    print(f'PASS: 9 full builds, {n:,} timed reads; smoke {ns} timed reads validated.')
    print('PASS: Dataset checksum, exact partition counts, timings and plan coverage validated.')
    print('PASS: Research report, dataset notes and two SVG figures generated.')
    if args.update_readme: print('PASS: README updated; Area 3 declaration preserved.')


if __name__=='__main__':
    main()
