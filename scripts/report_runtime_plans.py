#!/usr/bin/env python3
"""Validate archived runtime plans and generate the research supplement."""
import argparse
from collections import Counter
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from statistics import median

MODELS = ('replay_yearly', 'direct_yearly', 'direct_plain')
LABELS = ('Replay yearly', 'Direct yearly', 'Direct unpartitioned')
DATA = 'wiki_extended_metadata.json.gz'
DIGEST = '2f2fee465146e882e0553745139a971ca23cf4f13d5a3b3d52964f75a653ea16'
REPORT = 'runtime_plans_2026-12-05.md'
FIGURE = 'runtime-plan-access.svg'
HEADING = '### Actual query execution statistics'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nodes(obj):
    if isinstance(obj, dict):
        if 'table_name' in obj and 'access_type' in obj:
            yield obj
        for value in obj.values():
            yield from nodes(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from nodes(value)


def validate(d, count, builds, repeats):
    require(d['dataset']['sha256'] == DIGEST, 'Dataset hash mismatch')
    require(d['dataset']['source_count'] == 19507 and
            d['dataset']['used_count'] == count, 'Dataset count mismatch')
    require(d['repeats'] == repeats and len(d['trials']) == builds,
            'Trial configuration mismatch')
    require(d['runtime_plan_protocol']['instrumented_select_only'] is True,
            'Unexpected instrumentation protocol')
    output = {m: [] for m in MODELS}
    for i, t in enumerate(d['trials'], 1):
        require(t['trial'] == i and set(t['models']) == set(MODELS), 'Trial mismatch')
        refs = None
        direct_dates = None
        for m in MODELS:
            b = t['models'][m]
            require((b['current'], b['all'], b['history']) == (6, count, count-6),
                    'Stored counts mismatch')
            p = b['runtime_plans']
            require(len(p) == 31 and p[0]['query'] == 'current_scan', 'Plan coverage mismatch')
            require(len(b['current_query']['samples_ms']) == repeats and
                    len(b['historical_lookup']['samples_ms']) == repeats*30,
                    'Timing sample count mismatch')
            identities = [(r['article_id'], r['revision_id'], r['source_time']) for r in p[1:]]
            require(len(set(identities)) == 30, 'Duplicate lookup')
            require(refs is None or refs == identities, 'Different logical lookup targets')
            refs = identities
            if m != 'replay_yearly':
                dates = [r['as_of'] for r in p[1:]]
                require(direct_dates is None or dates == direct_dates, 'Direct timestamps differ')
                direct_dates = dates
            for j, r in enumerate(p):
                a = r['access']; ns = list(nodes(r['analyze_json']))
                require(len(ns) == 1, 'Expected one access node')
                n = ns[0]
                require(r['sql'].startswith('SELECT ') and n['table_name'] in r['sql'], 'SQL mismatch')
                require(r['query'] == ('current_scan' if j == 0 else 'as_of_lookup') and
                        r['verified_result_rows'] == (6 if j == 0 else 1), 'Result count mismatch')
                require(n['r_loops'] == a['actual_loops'] == 1 and
                        n['r_rows'] == a['actual_rows_per_loop'] == a['actual_rows_read'], 'Runtime rows mismatch')
                for x,y in [('rows','estimated_rows_per_loop'),('r_index_rows','actual_index_rows_per_loop'),
                            ('r_filtered','actual_filtered_pct'),('access_type','access_type'),
                            ('key','key'),('partitions','partitions'),('r_engine_stats','engine_stats')]:
                    require(n.get(x) == a[y], f'Access summary mismatch: {x}')
                require(a['actual_index_rows_enumerated'] == n.get('r_index_rows'), 'Index count mismatch')
                ep = r['explain_partitions']
                require(len(ep) == 1 and ep[0]['table'] == n['table_name'], 'EXPLAIN node mismatch')
                require((ep[0]['partitions'].split(',') if ep[0]['partitions'] else None) == a['partitions'], 'Partition mismatch')
                require(a['engine_stats']['pages_accessed'] >= 0, 'Missing page count')
                if j == 0:
                    require(a['actual_rows_read'] == (count if m == 'direct_plain' else 6), 'Current scan mismatch')
                    require(a['partitions'] == (None if m == 'direct_plain' else ['pn']), 'Current partition mismatch')
            output[m].append(b)
    return output


def summary(b):
    current = [x['runtime_plans'][0]['access'] for x in b]
    hist = [r['access'] for x in b for r in x['runtime_plans'][1:]]
    rows = lambda a: a['actual_rows_read']
    pages = lambda a: a['engine_stats']['pages_accessed']
    return dict(current=median(map(rows,current)), cp=median(map(pages,current)),
                hr=median(map(rows,hist)), hmin=min(map(rows,hist)), hmax=max(map(rows,hist)),
                hp=median(map(pages,hist)), hparts=median(len(a['partitions']) for a in hist) if hist[0]['partitions'] else None,
                scanms=median(x['current_query']['median_ms'] for x in b),
                histms=median(x['historical_lookup']['median_ms'] for x in b),
                fullscans=sum(a['access_type']=='ALL' for a in hist))


def figure(s):
    colors = ('#AD520D','#087F86','#637188')
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="670" viewBox="0 0 1060 670">',
           '<rect width="1060" height="670" fill="white"/>',
           '<g font-family="Arial,sans-serif" fill="#233448">']
    def text(x,y,value,size=15,weight=400):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}">{escape(str(value))}</text>')
    text(24,35,'Actual execution work: yearly system-time partitions',25,700)
    text(24,58,'19,507 metadata records | three builds per model | 30 historical lookups per build')
    for i,(title,key) in enumerate((('Current scan: rows read','current'),('Current scan: buffer-pool pages accessed','cp'),('Historical lookup: median rows read','hr'),('Historical lookup: median buffer-pool pages accessed','hp'))):
        y = 90+i*133
        text(24,y,title,18,700)
        vals=[s[m][key] for m in MODELS]; mx=max(vals)
        for j,(label,v,color) in enumerate(zip(LABELS,vals,colors)):
            yy=y+12+j*29
            text(24,yy+17,label)
            width=570*v/mx
            out.append(f'<rect x="250" y="{yy}" width="{width:.3f}" height="20" rx="1" fill="{color}"/>')
            text(845,yy+16,f'{v:,.1f}' if v%1 else f'{v:,.0f}')
        out.append(f'<path d="M250 {y+99}H820" stroke="#cbd5e1"/>')
        text(250,y+114,'0',11); text(785,y+114,f'{mx:,.0f}' if mx%1==0 else f'{mx:,.1f}',11)
    text(24,644,'Independent linear scales; historical medians pool 90 recorded plans per model.',13)
    text(24,661,'Rows = r_rows × r_loops; page accesses are not physical disk reads.',13)
    out += ['</g>','</svg>']
    return '\n'.join(out)+'\n'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--update-readme',action='store_true')
    args=p.parse_args()
    root=Path(__file__).resolve().parents[1]
    results=root/'results'
    require(sha256((root/'data'/DATA).read_bytes()).hexdigest()==DIGEST,'Pinned dataset mismatch')
    full=json.loads((results/'runtime_plans_full.json').read_text())
    smoke=json.loads((results/'runtime_plans_smoke.json').read_text())
    validate(smoke,30,1,3)
    b=validate(full,19507,3,10)
    s={m:summary(b[m]) for m in MODELS}
    paired=Counter(); exceptions=[]
    for y,p in zip(b['direct_yearly'],b['direct_plain']):
        for a,z in zip(y['runtime_plans'][1:],p['runtime_plans'][1:]):
            require(a['revision_id']==z['revision_id'] and a['as_of']==z['as_of'],'Pair mismatch')
            x,w=a['access']['actual_rows_read'],z['access']['actual_rows_read']
            paired['less' if x<w else 'more' if x>w else 'equal']+=1
            if x!=w:
                exceptions.append((a['revision_id'],a['source_time'],x,w,z['access']['access_type']))
    require(sum(paired.values())==90,'Pair count mismatch')
    ratio=s['direct_plain']['current']/s['direct_yearly']['current']
    reduction=100*(1-1/ratio)
    table=['| Metric | Replay yearly | Direct yearly | Direct unpartitioned |','| --- | ---: | ---: | ---: |']
    for label,key in [('Current rows read','current'),('Current pages accessed','cp'),('Historical median rows read','hr'),('Historical min rows read','hmin'),('Historical max rows read','hmax'),('Historical median pages accessed','hp'),('Historical median selected partitions','hparts'),('Historical full-scan plans','fullscans'),('Current query median (ms)','scanms'),('Historical query median (ms)','histms')]:
        vals=[s[m][key] for m in MODELS]
        table.append('| '+label+' | '+' | '.join('N/A' if v is None else f'{v:.3f}' if key.endswith('ms') else f'{v:,g}' for v in vals)+' |')
    lines=['# Actual query execution statistics for yearly system-time partitions','',
           '## Scope and protocol','',
           f'- Recorded UTC: `{full["utc"]}`; MariaDB `{full["server_version"]}`; Python `{full["python"]}`.',
           f'- Client `{full["platform"]}`; isolated schema `{full["database"]}`, port {full["port"]}; buffer pool {full["buffer_pool_bytes"]//1048576} MiB.',
           f'- Pinned compressed dataset SHA-256: `{DIGEST}`; 19,507 accessible metadata records, not full revision text.',
           '- Three builds per model; 279 full runtime plans and 93 smoke plans. Each build captures one current scan and 30 historical lookups.',
           '- Each query is checked against its expected result before SELECT-only `ANALYZE FORMAT=JSON` and `EXPLAIN PARTITIONS`. Runtime plans are captured after timed reads; the timing samples exclude plan instrumentation.',
           '- Same logical revision targets for all models. Replay uses recorded import-time mappings, while both direct models use identical source timestamps. See the [original yearly experiment](yearly_partitions_2026-12-05.md).','',
           '## Runtime results','',*table,'',f'![Actual execution work](../docs/figures/{FIGURE})','',
           'Historical row and page medians pool 90 plan observations per model. Timing medians are medians of the three build-level medians. Current counts are identical across all three builds.','',
           '## Interpretation','',
           f'- The current scan returns six records in every model. Direct yearly partitioning reads six rows instead of 19,507: {ratio:,.2f} times as many rows are read without partitioning, or a {reduction:.3f}% reduction with partitioning. The current partition `pn` is selected alone.',
           '- Current scans access one buffer-pool page with partitioning versus 96 without it. These counts do not measure disk reads.',
           f'- Across 90 matched direct historical plans, yearly partitioning reads fewer rows in {paired["less"]}, the same in {paired["equal"]}, and more in {paired["more"]}.',
           '- The exceptional logical lookup is the earliest sampled IBM revision; the unpartitioned plan chooses a full table scan instead of a primary-key range. Observed differences:', '',
           '| Revision | Source UTC | Direct yearly rows | Direct plain rows | Plain access |','| --- | --- | ---: | ---: | --- |',
           *[f'| {rid} | {time} | {x:,g} | {w:,g} | {access} |' for rid,time,x,w,access in exceptions], '',
           '- Direct yearly historical lookups have higher median page accesses than direct unpartitioned lookups. The historical scan can span many selected partitions, so pruning current queries does not imply a historical speedup.',
           '- `rows` is an estimate; `r_rows` is the observed table-access row counter per loop (after index checks where applicable). All captured table nodes ran once. No plan exposes `r_index_rows`; index entries enumerated are therefore unavailable, not zero.',
           '- `pages_accessed` counts buffer-pool page accesses, not distinct pages or physical reads. Partition lists are optimizer selections, not measurements of physical I/O.',
           '- This instrumented run is not an independent-machine replication, a cold-cache experiment, a concurrent workload, or a universal ranking. The primary bitemporal application schema is unchanged.','',
           '## Reproduction','', 'Provision the isolated schema as in the original yearly experiment. Use fresh output filenames:', '', '```bash',
           'WIKITIME_DB_PORT=3307 python scripts/benchmark_yearly_partitions.py \\',
           '  --input data/wiki_extended_metadata.json.gz --trials 3 \\',
           '  --repeats 10 --runtime-plans --output results/runtime_plans_repeat.json',
           'python scripts/report_runtime_plans.py','```','',
           'The offline generator validates the archived smoke and full plans, counts and paired identities, not the new repeat file. It does not execute MariaDB or independently verify the recorded query results.','',
           '- [Full raw evidence](runtime_plans_full.json)','- [Smoke raw evidence](runtime_plans_smoke.json)',
           '- [Benchmark](../scripts/benchmark_yearly_partitions.py)','- [Report generator](../scripts/report_runtime_plans.py)',
           '- [MariaDB ANALYZE FORMAT=JSON documentation](https://mariadb.com/docs/server/reference/sql-statements/administrative-sql-statements/analyze-and-explain-statements/analyze-format-json)',
           '- [MariaDB row-counter interpretation](https://mariadb.com/docs/server/reference/sql-statements/administrative-sql-statements/analyze-and-explain-statements/analyze-interpreting-rows-and-filtered-members)','']
    section=f'''{HEADING}

A supplementary run captured 279 `ANALYZE FORMAT=JSON` plans
across nine builds on the 19,507-record metadata dataset.
Current scans read six rows with yearly partitioning versus
19,507 without it ({reduction:.3f}% fewer), with one versus 96
buffer-pool page accesses. Across 90 matched direct historical
lookups, row reads decreased in {paired['less']} and remained equal in {paired['equal']};
median page accesses increased from 15.5 to 79. These are
observed access counters, not physical disk reads or a universal
performance guarantee.

![Actual execution work](docs/figures/{FIGURE})

[Runtime execution report](results/{REPORT}) ·
[Raw plans](results/runtime_plans_full.json) ·
[Report generator](scripts/report_runtime_plans.py)

'''
    readme=root/'README.md'
    if args.update_readme:
        old=readme.read_text(); anchor='### Compression of real historical content'
        require(old.count(anchor)==1,'README anchor mismatch; no files written')
        require(HEADING not in old or section in old,'Existing section differs; no files written')
        new=old if section in old else old.replace(anchor,section+anchor,1)
        require(old.splitlines()[0]==new.splitlines()[0],'Area declaration changed')
    (results/REPORT).write_text('\n'.join(lines),encoding='utf-8')
    (root/'docs'/'figures'/FIGURE).write_text(figure(s),encoding='utf-8')
    if args.update_readme:
        readme.write_text(new,encoding='utf-8')
    print('PASS: 372 raw runtime plans and pinned dataset checksum validated.')
    print('PASS: Access summaries, partition selections and 90 matched direct historical lookups verified.')
    print('PASS: Report and SVG generated.')
    if args.update_readme:
        print('PASS: README updated; Area 3 declaration preserved.')


if __name__=='__main__':
    main()
