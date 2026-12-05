"""Validate archived population-scaling runs and regenerate the report and figures."""
import argparse
import html
import hashlib
import json
import math
import statistics as st
from pathlib import Path

FILES = [
    'temporal_benchmark_20261205T174657Z_1994d2.json',
    'temporal_benchmark_20261205T174700Z_814271.json',
    'temporal_benchmark_20261205T174704Z_2ffb50.json',
    'temporal_benchmark_20261205T174737Z_0d31f1.json',
    'temporal_benchmark_20261205T174845Z_f8f1fb.json',
]
POPULATIONS = [1000, 5000, 10000, 50000, 100000]
REPORT = 'partition_population_scaling_2026-12-05.md'
HEADING = '### Current population scaling'
ANCHOR = '### Concurrent application-time integrity'
MODELS = ['ordinary', 'versioned', 'partitioned']
COLORS = {'ordinary':'#64748b', 'versioned':'#b45309', 'partitioned':'#087e83'}
LABELS = {'ordinary':'Ordinary InnoDB', 'versioned':'Unpartitioned', 'partitioned':'Partitioned'}
QUERIES = {m+'/'+q for m in MODELS for q in (['current_scan','current_point'] if m=='ordinary' else ['current_scan','current_point','history_scan','history_point','initial_asof_scan'])}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_stats(row, n):
    a = sorted(row['samples_ms'])
    require(len(a)==n and all(math.isfinite(x) and x>=0 for x in a), 'Invalid samples')
    for k,v in [('median_ms', st.median(a)), ('min_ms',a[0]), ('max_ms',a[-1]), ('p95_ms',a[math.ceil(.95*n)-1])]:
        require(math.isclose(row[k],v,rel_tol=1e-10,abs_tol=1e-10), 'Invalid summary '+k)


def load(root):
    data=[]
    for filename,n in zip(FILES,POPULATIONS):
        r = 4
        d=json.loads((root/'results'/filename).read_text())
        require(d['parameters']==dict(rows=n,rounds=r,trials=3,repeats=20,warmups=3), 'Unexpected parameters')
        require(d['payload_bytes']==256 and d['database_port']==3308 and d['source_counts_before']==d['source_counts_after']==[6,72], 'Unexpected environment/counts')
        require(d['random_seed']==20261203, 'Unexpected seed')
        require([t['trial'] for t in d['trials']]==[1,2,3], 'Trial identifiers')
        for t in d['trials']:
            require(t['checks']=='PASS', 'Trial did not pass')
            expected={'current':n,'all_versions':n*(r+1),'historical':n*r}
            require(t['exact_counts']=={'ordinary':{'current':n},'versioned':expected,'partitioned':expected}, 'Row count mismatch')
            require(set(t['query_ms'])==QUERIES and set(t['committed_update_ms'])==set(MODELS), 'Missing metrics')
            for row in t['query_ms'].values(): validate_stats(row,20)
            for row in t['committed_update_ms'].values(): validate_stats(row,r)
            for m in MODELS:
                rows=t['storage_estimates'][m]
                require({x[0] for x in rows}==({'p_current','p_history'} if m=='partitioned' else {None}), 'Storage partitions')
                require(all(x[2]>=0 and x[3]>=0 for x in rows), 'Invalid storage')
            p=t['explain_partitions']
            require(set(p)==QUERIES and all(len(v)==1 for v in p.values()), 'Plan coverage mismatch')
            require(set(t['initial_insert_ms'])==set(MODELS) and all(math.isfinite(x) and x>=0 for x in t['initial_insert_ms'].values()), 'Invalid insertion timing')
            require(p['partitioned/current_scan'][0]['partitions']=='p_current', 'Pruning mismatch')
            require(set(p['partitioned/history_scan'][0]['partitions'].split(','))=={'p_history','p_current'}, 'History plan mismatch')
        data.append(d)
    for k in ['server_version','innodb_buffer_pool_bytes','client_platform','python']:
        require(len({d[k] for d in data})==1, 'Environment differs: '+k)
    return data


def values(d,m,key,stat='median_ms'):
    if key=='storage': return [sum(x[2]+x[3] for x in t['storage_estimates'][m])/2**20 for t in d['trials']]
    if key=='update': return [t['committed_update_ms'][m][stat] for t in d['trials']]
    return [t['query_ms'][m+'/'+key][stat] for t in d['trials']]


def med(d,m,key,stat='median_ms'):
    return st.median(values(d,m,key,stat))


def nversions(d): return d['parameters']['rows']*(d['parameters']['rounds']+1)


def figure(data, panels, title):
    W,H=980, 100+len(panels)*275
    esc=html.escape
    p=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',f'<rect width="{W}" height="{H}" fill="white"/>','<g font-family="Arial,sans-serif" fill="#233448">',f'<text x="28" y="34" font-size="25" font-weight="bold">{esc(title)}</text>','<text x="28" y="58" font-size="15">Four update rounds; 256-byte payload; three trials per population</text>']
    for i,(key,label,unit,models) in enumerate(panels):
        y=90+275*i; x0,x1=88,910; y0,y1=y+202,y+55
        vmax=max(max(values(d,m,key)) for d in data for m in models)*1.12
        xp=lambda n:x0+(x1-x0)*(math.log10(n)-3)/2
        yp=lambda v:y0-(y0-y1)*v/vmax
        p.append(f'<text x="28" y="{y}" font-size="18" font-weight="bold">{esc(label)} ({unit})</text>')
        for j in range(5):
            v=vmax*j/4; yy=yp(v)
            p.extend([f'<line x1="{x0}" y1="{yy:.2f}" x2="{x1}" y2="{yy:.2f}" stroke="#dce4ec"/>',f'<text x="{x0-10}" y="{yy+4:.2f}" font-size="12" text-anchor="end">{v:.2f}</text>'])
        for j,m in enumerate(models):
            lx=90+j*215
            p.extend([f'<line x1="{lx}" y1="{y+25}" x2="{lx+20}" y2="{y+25}" stroke="{COLORS[m]}" stroke-width="3"/>',f'<text x="{lx+26}" y="{y+29}" font-size="13">{LABELS[m]}</text>'])
            points=[]
            for d in data:
                x=xp(d['parameters']['rows']); a=values(d,m,key); v=st.median(a); yy=yp(v)
                points.append(f'{x:.2f},{yy:.2f}')
                p.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="{yp(max(a)):.2f}" y2="{yp(min(a)):.2f}" stroke="{COLORS[m]}" stroke-width="2" opacity=".55"/>')
            p.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{COLORS[m]}" stroke-width="2.5"/>')
            for xy in points:
                x,yy=xy.split(','); p.append(f'<circle cx="{x}" cy="{yy}" r="4" fill="{COLORS[m]}" stroke="white"/>')
        for d in data:
            x=xp(d['parameters']['rows']); p.append(f'<text x="{x:.2f}" y="{y0+20}" font-size="12" text-anchor="middle">{d["parameters"]["rows"]//1000}k</text>')
        p.append(f'<text x="499" y="{y0+39}" font-size="12" text-anchor="middle">Current population (logarithmic horizontal scale)</text>')
    p.append(f'<text x="28" y="{H-15}" font-size="13">Points: median of trial summaries. Vertical ranges: minimum to maximum trial summary, not confidence intervals.</text>')
    p.append('</g></svg>')
    return '\n'.join(p)+'\n'


def report(data, root):
    d = data[0]
    lines = [
        '# System-time partitioning: current population scaling', '',
        '## Environment and protocol', '',
        f'- MariaDB `{d["server_version"]}`; Python `{d["python"]}`; port {d["database_port"]}.',
        f'- Client `{d["client_platform"]}`; InnoDB buffer pool {d["innodb_buffer_pool_bytes"]/2**20:.0f} MiB.',
        '- Recorded December 5, 2026 UTC. Synthetic 256-byte ASCII payloads; the pinned source counts remained six articles and 72 revisions.',
        '- Ordinary InnoDB, unpartitioned system versioning and CURRENT/HISTORY partitioned system versioning. Four committed full-table updates per build; current population varies from 1,000 to 100,000.',
        '- Three trial builds per scale and model, 12 query cases per trial, 20 timed samples and three warm-ups per case. Configuration and query orders are shuffled using seed 20261203; population sizes run in ascending order.',
        '- 15 trial records, 45 model builds, 3,600 measured reads, 540 configured warm-up reads and 180 committed update measurements. Client round-trip is included.',
        '- Each query is checked against its expected result. The offline generator validates recorded checks, counts, raw sample summaries and execution-plan coverage; it does not rerun MariaDB.',
        '- Reported medians and p95s are medians of the respective trial summaries, not pooled percentiles. Trial ranges are descriptive, not confidence intervals.', '',
        '## Current aggregate scans', '',
        '| Current rows | Total versions per versioned table | Ordinary ms | Unpartitioned ms | Partitioned ms | Unpartitioned / partitioned | Unpartitioned trial range ms | Partitioned trial range ms |',
        '| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |',
    ]
    for d in data:
        a,b,c = [med(d,m,'current_scan') for m in MODELS]
        v = values(d,'versioned','current_scan'); q = values(d,'partitioned','current_scan')
        lines.append(f'| {d["parameters"]["rows"]:,} | {nversions(d):,} | {a:.3f} | {b:.3f} | {c:.3f} | {b/c:.2f}x | {min(v):.3f}–{max(v):.3f} | {min(q):.3f}–{max(q):.3f} |')
    lines += ['', '![Current scans and updates](../docs/figures/partition-population-current.svg)', '',
              '## Updates and allocated storage', '',
              '| Current rows | Ordinary update ms | Unpartitioned update ms | Partitioned update ms | Ordinary MiB | Unpartitioned MiB | Partitioned MiB |',
              '| ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for d in data:
        u = [med(d,m,'update') for m in MODELS]; s = [med(d,m,'storage') for m in MODELS]
        lines.append(f'| {d["parameters"]["rows"]:,} | ' + ' | '.join(f'{x:.3f}' for x in u+s) + ' |')
    lines += ['', '![Historical scans and storage](../docs/figures/partition-population-history.svg)', '',
              'Storage is the sum of `DATA_LENGTH` and `INDEX_LENGTH` estimates after ANALYZE, not physical disk usage. Update times summarize all four rounds, not the marginal cost of the final round.', '',
              '## Query latency by operation', '', 'Cells: median of trial medians / median of trial p95s (ms).', '']
    for key in ['current_scan','current_point','history_scan','history_point','initial_asof_scan']:
        models = MODELS if key.startswith('current') else MODELS[1:]
        lines += [f'### {key.replace("_"," ").capitalize()}', '', '| Current rows | '+' | '.join(LABELS[m] for m in models)+' |', '| ---: | '+' | '.join('---:' for m in models)+' |']
        for d in data:
            lines.append(f'| {d["parameters"]["rows"]:,} | '+' | '.join(f'{med(d,m,key):.3f} / {med(d,m,key,"p95_ms"):.3f}' for m in models)+' |')
        lines.append('')
    lines += ['## Optimizer plans', '', 'All 15 partitioned current-scan plans selected `p_current` only. Full-history scans selected both partitions. The following estimated row counts are not measured row visits.', '', '| Current rows | Unpartitioned estimated rows (median) | Partitioned estimated rows (median) |', '| ---: | ---: | ---: |']
    for d in data:
        estimates = [st.median(int(t['explain_partitions'][m+'/current_scan'][0]['rows']) for t in d['trials']) for m in MODELS[1:]]
        lines.append(f'| {d["parameters"]["rows"]:,} | {estimates[0]:,} | {estimates[1]:,} |')
    largest = data[-1]; a,b,c = [med(largest,m,'current_scan') for m in MODELS]
    u = [med(largest,m,'update') for m in MODELS]; s = [med(largest,m,'storage') for m in MODELS]
    lines += ['', '## Interpretation and limitations', '',
              f'- At 100,000 current rows (500,000 total versions per versioned table), current aggregate scans fell from {b:.3f} to {c:.3f} ms with partitioning ({b/c:.2f}x, {100*(1-c/b):.1f}% lower). Ordinary InnoDB took {a:.3f} ms, but retains no historical versions.',
              '- Current scan speedup increased across the five observed populations; current indexed point queries remained sub-millisecond in all trial medians. These are aggregate scans, not bulk content transfer measurements.',
              f'- At the largest scale, partitioned update median was {u[2]:.3f} ms versus {u[1]:.3f} ms unpartitioned and {u[0]:.3f} ms ordinary. At 1,000 rows partitioned updates instead cost more than unpartitioned. No universal crossover is established.',
              f'- At 100,000 rows, full-history scan medians were {med(largest,"versioned","history_scan"):.3f} and {med(largest,"partitioned","history_scan"):.3f} ms. Initial AS OF scans also improved at that scale, but partitioning does not consistently improve these queries at smaller scales. History point lookups did not show a consistent benefit.',
              f'- The largest allocated storage estimates were {s[0]:.3f}, {s[1]:.3f} and {s[2]:.3f} MiB respectively. Partitioned allocation exceeds unpartitioned at 1,000 rows but is lower at larger tested sizes. This is not a guarantee of physical disk savings.',
              '- Current population and total history grow together at a fixed four-to-one historical/current ratio. The separate [history-depth experiment](partition_crossover_2026-12-05.md) varies the ratio at a fixed population. These are complementary one-dimensional sweeps, not a full factorial design.',
              '- The largest versioned allocation estimates exceed the configured 128 MiB buffer pool. Cache effects are plausible but not isolated; population order, shared resources and only three trials limit causal and statistical inference. No controlled cold-cache or concurrent workload is measured.',
              '- Synthetic rows and CURRENT/HISTORY partitions are distinct from the real Wikipedia metadata yearly-partition experiment. The production bitemporal schema is unchanged.', '',
              '## Reproduction', '', 'Use the disposable secondary database with scratch-table privileges, the pinned fixture and adequate free storage. Run from the repository root with its virtual environment active.', '',
              '```bash', 'for rows in 1000 5000 10000 50000 100000; do', '  WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py \\', '    --rows "$rows" --rounds 4 --trials 3 \\', '    --repeats 20 --warmups 3 || break', 'done', '```', '',
              'New runs create distinct timestamped files. The generator reads the five original files below, not repeat runs. Regenerate the archived report and figures with `python scripts/report_population_scaling.py`.', '', '## Raw evidence', '']
    for f in FILES:
        digest = hashlib.sha256((root/'results'/f).read_bytes()).hexdigest()
        lines.append(f'- [{f}]({f}): SHA-256 `{digest}`.')
    return '\n'.join(lines)+'\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--update-readme', action='store_true')
    args = parser.parse_args(); root = args.root.resolve(); data = load(root)
    d = data[-1]; b = med(d,'versioned','current_scan'); c = med(d,'partitioned','current_scan')
    section = f"""{HEADING}

A complementary synthetic experiment held the update depth at four
rounds while varying current population from 1,000 to 100,000 rows
(up to 500,000 versions per versioned table). Across 15 trials and
3,600 measured reads, CURRENT/HISTORY partitioning reduced current
aggregate scan latency at every tested scale. At the largest scale,
the median fell from {b:.3f} to {c:.3f} ms ({b/c:.2f}x); ordinary InnoDB
was {med(d,'ordinary','current_scan'):.3f} ms. Historical reads, updates and allocation show
workload-dependent trade-offs; no universal crossover is established.

![Current population scan and update scaling](docs/figures/partition-population-current.svg)

[Population scaling report](results/{REPORT}) ·
[Historical and storage figure](docs/figures/partition-population-history.svg) ·
[Benchmark](scripts/benchmark_temporal.py) ·
[Report generator](scripts/report_population_scaling.py)

"""
    if args.update_readme:
        readme = root/'README.md'; old = readme.read_text(encoding='utf-8')
        require(old.count(ANCHOR)==1, 'README anchor mismatch; no files written')
        require(HEADING not in old or section in old, 'Existing section differs; no files written')
        new = old if section in old else old.replace(ANCHOR, section+ANCHOR, 1)
        require(new.splitlines()[0]==old.splitlines()[0], 'Area declaration changed')
    out = root/'docs'/'figures'; out.mkdir(parents=True,exist_ok=True)
    (root/'results'/REPORT).write_text(report(data,root),encoding='utf-8')
    (out/'partition-population-current.svg').write_text(figure(data,[('current_scan','Current aggregate scan','ms',MODELS),('update','Committed full-table update','ms',MODELS)],'System-time partitioning: current population'),encoding='utf-8')
    (out/'partition-population-history.svg').write_text(figure(data,[('history_scan','Full-history aggregate scan','ms',MODELS[1:]),('initial_asof_scan','Initial-state AS OF scan','ms',MODELS[1:]),('storage','Allocated data and index estimate','MiB',MODELS)],'System-time partitioning: history and storage'),encoding='utf-8')
    if args.update_readme: readme.write_text(new,encoding='utf-8')
    print('PASS: 15 trial records, 3600 timed reads and 180 committed updates validated.')
    print('PASS: Counts, sample statistics and partition plans validated.')
    print('PASS: Report and two SVG figures generated.')
    if args.update_readme: print('PASS: README updated; Area 3 declaration preserved.')


if __name__=='__main__': main()
