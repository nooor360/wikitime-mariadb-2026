"""Validate the five preserved crossover runs and reproduce report and SVGs."""
import argparse
import html
import json
import math
import statistics as st
from pathlib import Path

FILES = [
    'temporal_benchmark_20261205T010523Z_b28506.json',
    'temporal_benchmark_20261205T010539Z_72f303.json',
    'temporal_benchmark_20261205T010549Z_e53a9c.json',
    'temporal_benchmark_20261205T010623Z_1b9994.json',
    'temporal_benchmark_20261205T010727Z_9efa44.json',
]
ROUNDS = [1, 4, 10, 19, 30]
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
    for filename,r in zip(FILES,ROUNDS):
        d=json.loads((root/'results'/filename).read_text())
        require(d['parameters']==dict(rows=10000,rounds=r,trials=3,repeats=20,warmups=3), 'Unexpected parameters')
        require(d['payload_bytes']==256 and d['database_port']==3308 and d['source_counts_before']==d['source_counts_after']==[6,72], 'Unexpected environment/counts')
        require(d['random_seed']==20261203, 'Unexpected seed')
        require([t['trial'] for t in d['trials']]==[1,2,3], 'Trial identifiers')
        for t in d['trials']:
            require(t['checks']=='PASS', 'Trial did not pass')
            expected={'current':10000,'all_versions':10000*(r+1),'historical':10000*r}
            require(t['exact_counts']=={'ordinary':{'current':10000},'versioned':expected,'partitioned':expected}, 'Row count mismatch')
            require(set(t['query_ms'])==QUERIES and set(t['committed_update_ms'])==set(MODELS), 'Missing metrics')
            for row in t['query_ms'].values(): validate_stats(row,20)
            for row in t['committed_update_ms'].values(): validate_stats(row,r)
            for m in MODELS:
                rows=t['storage_estimates'][m]
                require({x[0] for x in rows}==({'p_current','p_history'} if m=='partitioned' else {None}), 'Storage partitions')
                require(all(x[2]>=0 and x[3]>=0 for x in rows), 'Invalid storage')
            p=t['explain_partitions']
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
    p=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',f'<rect width="{W}" height="{H}" fill="white"/>','<g font-family="Arial,sans-serif" fill="#233448">',f'<text x="28" y="34" font-size="25" font-weight="bold">{esc(title)}</text>','<text x="28" y="58" font-size="15">10,000 current rows; 256-byte payload; three trials at each history depth</text>']
    for i,(key,label,unit,models) in enumerate(panels):
        y=90+275*i; x0,x1=88,910; y0,y1=y+202,y+55
        vmax=max(max(values(d,m,key)) for d in data for m in models)*1.12
        xp=lambda n:x0+(x1-x0)*(n-20000)/290000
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
                x=xp(nversions(d)); a=values(d,m,key); v=st.median(a); yy=yp(v)
                points.append(f'{x:.2f},{yy:.2f}')
                p.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="{yp(max(a)):.2f}" y2="{yp(min(a)):.2f}" stroke="{COLORS[m]}" stroke-width="2" opacity=".55"/>')
            p.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{COLORS[m]}" stroke-width="2.5"/>')
            for xy in points:
                x,yy=xy.split(','); p.append(f'<circle cx="{x}" cy="{yy}" r="4" fill="{COLORS[m]}" stroke="white"/>')
        for d in data:
            x=xp(nversions(d)); p.append(f'<text x="{x:.2f}" y="{y0+20}" font-size="12" text-anchor="middle">{nversions(d)//1000}k</text>')
        p.append(f'<text x="499" y="{y0+39}" font-size="12" text-anchor="middle">Total versions per versioned table (ordinary remains 10k)</text>')
    p.append(f'<text x="28" y="{H-15}" font-size="13">Points: median of trial summaries. Vertical ranges: minimum to maximum trial summary, not confidence intervals.</text>')
    p.append('</g></svg>')
    return '\n'.join(p)+'\n'


def report(data):
    d=data[0]; lines=['# System-time partitioning: history-depth scaling experiment','',
    '## Environment and protocol','',f'- MariaDB: `{d["server_version"]}`; Python: `{d["python"]}`.',f'- Client: `{d["client_platform"]}`; port {d["database_port"]}; InnoDB buffer pool: {d["innodb_buffer_pool_bytes"]/2**20:.0f} MiB.',
    '- Recorded on December 5, 2026 UTC. Synthetic records; pinned source counts remained 6 articles and 72 revisions.',
    '- Three configurations: ordinary InnoDB, unpartitioned system-versioned, and system-versioned with separate CURRENT/HISTORY partitions.',
    '- 10,000 current rows and 256-byte ASCII payloads; 1, 4, 10, 19 and 30 committed full-table update rounds.',
    '- Three independent trial builds per scale and configuration; 20 timed samples and three warm-ups for each of 12 query cases per trial. Client round-trip included. Configuration and query order shuffled with seed 20261203.',
    '- All 15 trial assertions passed; 3,600 timed reads, 540 warm-up reads, and 576 committed update timings.',
    '- Summaries below are medians of the three trial medians (or trial p95s where stated), not pooled samples. Ranges are descriptive, not confidence intervals. Storage is allocated data/index metadata, not disk-image size.', '',
    '## Current aggregate scans','', '| Total versions | Ordinary ms | Unpartitioned ms | Partitioned ms | Speedup | Unpartitioned trial range ms | Partitioned trial range ms |','| ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for d in data:
        a,b,c=[med(d,m,'current_scan') for m in MODELS]; v=values(d,'versioned','current_scan'); p=values(d,'partitioned','current_scan')
        lines.append(f'| {nversions(d):,} | {a:.3f} | {b:.3f} | {c:.3f} | {b/c:.2f}x | {min(v):.3f}–{max(v):.3f} | {min(p):.3f}–{max(p):.3f} |')
    lines+=['','![Current scan and update scaling](../docs/figures/partition-crossover-current.svg)','','## Update and storage trade-offs','','| Versions | Ordinary update ms | Unpartitioned update ms | Partitioned update ms | Ordinary MiB | Unpartitioned MiB | Partitioned MiB | Partitioned minus unpartitioned MiB |','| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for d in data:
        u=[med(d,m,'update') for m in MODELS]; s=[med(d,m,'storage') for m in MODELS]
        lines.append(f'| {nversions(d):,} | '+' | '.join(f'{x:.3f}' for x in u+s+[s[2]-s[1]])+' |')
    lines+=['','## Historical and indexed query behaviour','', '![Historical and storage scaling](../docs/figures/partition-crossover-history.svg)','','Each cell below is the median of trial medians / median of trial p95s, in ms.','']
    for key in ['current_scan','current_point','history_scan','history_point','initial_asof_scan']:
        models=MODELS if key.startswith('current') else MODELS[1:]
        lines += [f'### {key.replace("_"," ").capitalize()}','', '| Versions | '+' | '.join(LABELS[m] for m in models)+' |','| ---: | '+' | '.join('---:' for m in models)+' |']
        for d in data: lines.append(f'| {nversions(d):,} | '+' | '.join(f'{med(d,m,key):.3f} / {med(d,m,key,"p95_ms"):.3f}' for m in models)+' |')
        lines.append('')
    lines+=['## Execution plans','','All 15 partitioned current-scan plans selected only `p_current`; every full-history scan selected both `p_current` and `p_history`. The following are optimizer estimated rows, not observed row visits.','','| Versions | Unpartitioned estimated rows (median) | Partitioned estimated rows (median) |','| ---: | ---: | ---: |']
    for d in data:
        e=lambda m:st.median(int(t['explain_partitions'][m+'/current_scan'][0]['rows']) for t in d['trials'])
        lines.append(f'| {nversions(d):,} | {e("versioned"):,} | {e("partitioned"):,} |')
    lines+=['','## Interpretation and limitations','','- Current aggregate scans benefited at every measured scale (1.78x to 15.36x). The smallest tested scale already shows an advantage: an exact crossover is not identified. No zero-history or sub-20,000-version fixed-current baseline was measured.',
    '- At 20,000 versions partitioned updates were slower, while their median was lower at the other four depths. At 310,000 versions one trial had a slower partitioned update median than unpartitioned. These are whole-build summaries across update rounds, not marginal costs at the final depth.',
    '- Full-history and initial-state AS OF scans do not consistently improve. At 310,000 versions initial AS OF is slower with partitioning. Current point lookups show much smaller differences than aggregate scans.',
    '- Storage differences are not monotonic: partitioning sometimes costs additional allocated pages and sometimes uses fewer. Metadata estimates are not exact physical disk occupancy; page allocation and statistics can vary.',
    '- Both ordinary and partitioned current scan latency rises at the two largest depths even though their current row counts are fixed. Shared buffer/cache pressure is a plausible explanation (128 MiB buffer pool), not an isolated causal finding. Sequential scale order, shared resources and only three trials limit inference.',
    '- As a deliberately simplified example at 20,000 versions, the median extra partitioned full-table update cost is about 11.47 ms and the median current-scan saving is about 0.98 ms. Dividing gives roughly 12 current scans per full-table update to offset the measured extra update latency, ignoring all other operations and storage. This is an illustrative cost model, not an experimentally observed mixed-workload break-even.',
    '- A workload-wide break-even depends on query mix, update frequency, storage budget and the value of historical access. No universal crossover or throughput claim follows from these data. This is CURRENT/HISTORY partitioning, not yearly partitioning or real Wikipedia-scale history.', '',
    '## Reproduction','','Use the disposable secondary database with scratch-table privileges and the pinned fixture. Run from the repository root with the virtual environment active. Keep enough free host and Docker space. The following is a POSIX shell example:','', '```bash', 'for rounds in 1 4 10 19 30; do','  WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py \\', '    --rows 10000 --rounds "$rounds" --trials 3 \\', '    --repeats 20 --warmups 3 || break','done','```','','New runs use distinct timestamped filenames. The report generator deliberately reads the five original evidence files below; it will not silently substitute reruns. Regenerate the published report and figures with `python scripts/report_partition_crossover.py`.','','## Raw evidence','']
    lines += [f'- [{f}]({f})' for f in FILES]
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    args=parser.parse_args(); root=args.root.resolve(); data=load(root)
    out=root/'docs'/'figures'; out.mkdir(parents=True,exist_ok=True)
    (root/'results'/'partition_crossover_2026-12-05.md').write_text(report(data),encoding='utf-8')
    (out/'partition-crossover-current.svg').write_text(figure(data,[('current_scan','Current aggregate scan','ms',MODELS),('update','Committed full-table update','ms',MODELS)],'System-time partitioning: current workload'),encoding='utf-8')
    (out/'partition-crossover-history.svg').write_text(figure(data,[('history_scan','Full-history aggregate scan','ms',MODELS[1:]),('initial_asof_scan','Initial-state AS OF scan','ms',MODELS[1:]),('storage','Allocated data and index estimate','MiB',MODELS)],'System-time partitioning: history and storage'),encoding='utf-8')
    print('PASS: 15 trial records, 3600 timed reads and 576 committed updates validated.')
    print('PASS: Counts, summary statistics and partition plans validated.')
    print('Wrote report and two SVG figures.')

if __name__=='__main__': main()
