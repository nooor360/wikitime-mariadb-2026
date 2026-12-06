"""Validate archived audit-history measurements and regenerate report and figure."""
import argparse
import json
import math
import statistics as st
from datetime import datetime
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ('ordinary', 'manual', 'trigger', 'native')
LABELS = dict(zip(MODELS, ('Ordinary InnoDB', 'Manual audit', 'Trigger audit', 'Native versioning')))
QUERIES = ('current_scan', 'current_point', 'all_versions', 'initial_asof_scan', 'initial_asof_point')
METRICS = {'update': 'Committed full-table update', 'current_scan': 'Current aggregate scan',
           'current_point': 'Current point lookup', 'all_versions': 'Full-history aggregate',
           'initial_asof_scan': 'Initial-state AS OF scan', 'initial_asof_point': 'Initial-state AS OF point'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_stats(record, count):
    v = record['samples_ms']
    require(len(v) == count and all(math.isfinite(x) and x >= 0 for x in v), 'Invalid timing samples')
    expected = {'median_ms': st.median(v), 'mean_ms': st.mean(v),
                'stdev_ms': st.stdev(v) if len(v) > 1 else None,
                'p95_ms': sorted(v)[math.ceil(.95 * len(v))-1], 'min_ms': min(v), 'max_ms': max(v)}
    for key, value in expected.items():
        require(record[key] is None if value is None else math.isclose(record[key], value, rel_tol=1e-10, abs_tol=1e-10), f'Statistic mismatch: {key}')


def load(path, expected):
    d = json.loads(path.read_text(encoding='utf-8'))
    p = d['parameters']
    require(tuple(p[k] for k in ('rows', 'rounds', 'trials', 'repeats', 'warmups')) == expected, 'Unexpected run parameters')
    n, r, trials, repeats, _ = expected
    require(d['schema'] == 'wikitimeauditresearch' and d['port'] == 3307 and d['payload_bytes'] == 256 and d['seed'] == 20261206, 'Unexpected configuration')
    require(d['source_counts_before'] == d['source_counts_after'] == [6, 72] and d['scratch_cleanup_completed'] is True, 'Source counts or cleanup mismatch')
    require(len(d['trials']) == trials, 'Wrong trial count')
    builds = reads = updates = 0
    for i, t in enumerate(d['trials'], 1):
        require(t['trial'] == i and sorted(t['order']) == sorted(MODELS) and set(t['models']) == set(MODELS), 'Invalid trial or model order')
        for model in MODELS:
            x = t['models'][model]
            history = model != 'ordinary'
            require(x['model'] == model and x['historical_queries_supported'] is history, 'Wrong model')
            require(x['current'] == [n, n*r], 'Wrong current state')
            require(x['all_versions'] == ([n*(r+1), n*r*(r+1)//2] if history else [n, n*r]), 'Wrong version state')
            require(x['rollback_verified'] is True and x['delete_restore_verified'] is True and x['deletion_gap_verified'] is (True if history else None), 'Lifecycle assertion missing')
            times = [datetime.fromisoformat(v) for v in x['checkpoints'] + [x['gap_checkpoint'], x['restored_checkpoint']]]
            require(len(times) == r+3 and all(a < b for a,b in zip(times,times[1:])), 'Invalid checkpoint sequence')
            ddl = x['ddl']; sizes = x['storage_estimates']
            table_keys = {k for k in ddl if k.endswith(('_current','_history'))}
            require(len(table_keys) == (2 if model in ('manual','trigger') else 1) and len(ddl) == (4 if model == 'trigger' else len(table_keys)), 'Unexpected DDL count')
            require(all('ENGINE=InnoDB' in ddl[k] for k in table_keys), 'Non-InnoDB table')
            require(any('WITH SYSTEM VERSIONING' in ddl[k] for k in table_keys) is (model == 'native'), 'Incorrect native DDL')
            if model == 'trigger':
                require(any('BEFORE UPDATE' in v for v in ddl.values()) and any('BEFORE DELETE' in v for v in ddl.values()), 'Missing trigger DDL')
            require(len(sizes) == len(table_keys) and {v[0] for v in sizes} == table_keys and all(v[1]>=0 and v[2]>=0 for v in sizes), 'Invalid allocation metadata')
            require(x['allocated_bytes'] == sum(v[1]+v[2] for v in sizes), 'Allocation mismatch')
            require(math.isfinite(x['insert_ms']) and x['insert_ms'] >= 0, 'Invalid insertion timing')
            validate_stats(x['update_ms'], r)
            require(set(x['query_ms']) == set(QUERIES if history else QUERIES[:2]), 'Unexpected query cases')
            for record in x['query_ms'].values():
                validate_stats(record, repeats)
            builds += 1; reads += repeats*len(x['query_ms']); updates += r
    return d, (builds, reads, updates)


def model_records(d, model):
    return [t['models'][model] for t in d['trials']]


def records(d, model, key):
    return [x['update_ms'] if key == 'update' else x['query_ms'][key] for x in model_records(d,model) if key == 'update' or key in x['query_ms']]


def med(d, model, key):
    a = records(d,model,key)
    return st.median(x['median_ms'] for x in a) if a else None


def number(x):
    return 'N/A' if x is None else f'{x:.3f}'


def svg(d):
    colors = ('#64748b','#a84e09','#8757a0','#087c83')
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="940" viewBox="0 0 1080 940" role="img" aria-labelledby="title desc">',
           '<title id="title">Audit history: measured latency</title>',
           '<desc id="desc">Four models compared on synthetic rows; ordinary InnoDB has no historical query support.</desc>',
           '<rect width="1080" height="940" fill="white"/>',
           '<g font-family="Arial,sans-serif" fill="#203047">',
           '<text x="28" y="39" font-size="27" font-weight="bold">Audit history: measured latency</text>',
           '<text x="28" y="65" font-size="16">10,000 current rows; five updates; three builds per model</text>']
    for j,key in enumerate(('update','current_scan','all_versions','initial_asof_scan')):
        y = 105+j*194
        vals = [med(d,m,key) for m in MODELS]
        maximum = max(v for v in vals if v is not None)
        out.append(f'<text x="28" y="{y}" font-size="19" font-weight="bold">{escape(METRICS[key])} (ms)</text>')
        for i,(m,v,c) in enumerate(zip(MODELS,vals,colors)):
            yy = y+20+i*34
            out.append(f'<text x="28" y="{yy+18}" font-size="15">{LABELS[m]}</text>')
            if v is None:
                out.append(f'<text x="255" y="{yy+18}" font-size="14" fill="#64748b">N/A — no history</text>')
            else:
                w=660*v/maximum
                out.append(f'<rect x="255" y="{yy}" width="{w:.3f}" height="23" fill="{c}" rx="2"/>')
                out.append(f'<text x="{265+w:.3f}" y="{yy+17}" font-size="15">{v:.3f}</text>')
    out += ['<text x="28" y="906" font-size="14">Independent linear scales starting at zero. Median of trial medians; lower is faster.</text>',
            '<text x="28" y="926" font-size="14">Client round-trip included. Ordinary InnoDB is a no-history reference, not an equivalent alternative.</text>', '</g></svg>']
    return '\n'.join(out)+'\n'


def report(d, smoke, counts, smoke_counts):
    lines = ['# Native system versioning versus explicit audit history', '', '## Scope and method', '',
             f'- Recorded UTC: `{d["utc"]}` (full), `{smoke["utc"]}` (smoke).',
             f'- MariaDB `{d["server_version"]}`; Python `{d["python"]}`; client `{d["client_platform"]}`; InnoDB buffer pool {d["innodb_buffer_pool_bytes"]//1048576} MiB.',
             '- Synthetic 256-byte ASCII payloads; a single writer; one committed transaction per full-table increment. The six articles and 72 full-content Wikipedia revisions are not part of this workload.',
             '- Ordinary InnoDB retains only current rows. Manual history copies old rows with `INSERT ... SELECT` before each update or delete in the same transaction. The trigger model uses row-level BEFORE UPDATE and BEFORE DELETE triggers; its application supplies the new start timestamp on updates. Native system versioning retains prior rows automatically.',
             '- Explicit history queries combine current and historical rows with `UNION ALL` and half-open time predicates; native queries use `FOR SYSTEM_TIME`. UTC checkpoints are sampled after commits, not transaction-precise or concurrent timestamp tests.',
             '- Each full build inserts 10,000 rows, increments every row five times, and measures 20 samples per query after three warm-ups. Model and query order are shuffled with seed 20261206. Allocation is measured before the lifecycle test.',
             f'- Full: {counts[0]} builds, {counts[1]:,} timed reads, {counts[2]} committed update measurements. Smoke: {smoke_counts[0]} builds, {smoke_counts[1]} timed reads, {smoke_counts[2]} update measurements.',
             '- The benchmark checks row identities, payloads, counts and value sums, historical scan/point results at every checkpoint, and all timed query results. The offline report generator verifies archived counts, flags, DDL, checkpoint order and sample statistics; it does not rerun MariaDB.', '', '## Measured results', '',
             'Timing entries are medians of three trial medians (milliseconds), except initial insertion, which is the median of three single-build measurements. Allocation is the median of estimated data plus index bytes converted to MiB.', '',
             '| Metric | Ordinary | Manual | Trigger | Native |','| --- | ---: | ---: | ---: | ---: | ---: |']
    def row(label, vals):
        lines.append('| '+label+' | '+' | '.join(number(v) for v in vals)+' |')
    row('Initial insertion (ms)', [st.median(x['insert_ms'] for x in model_records(d,m)) for m in MODELS])
    for k,label in METRICS.items(): row(label+' (ms)',[med(d,m,k) for m in MODELS])
    row('Allocation estimate (MiB)', [st.median(x['allocated_bytes'] for x in model_records(d,m))/1048576 for m in MODELS])
    lines += ['', '![Audit history latency comparison](../docs/figures/audit-history-latency.svg)', '', '### Variability and pooled descriptive statistics', '',
              'Each row pools raw samples across the three builds of one model. Sample standard deviation uses n−1; p95 is nearest-rank. Trial-median range describes between-build variation, not a confidence interval. Pooled means and percentiles are not medians of trial summaries and repeated samples are not independent builds.', '',
              '| Model | Measurement | Samples | Mean ms | Sample SD ms | P95 ms | Trial-median range ms |','| --- | --- | ---: | ---: | ---: | ---: | ---: |']
    for m in MODELS:
        for k,label in METRICS.items():
            rec=records(d,m,k)
            if not rec: continue
            v=[x for r in rec for x in r['samples_ms']]; trial=[r['median_ms'] for r in rec]
            lines.append(f'| {LABELS[m]} | {label} | {len(v)} | {st.mean(v):.3f} | {st.stdev(v):.3f} | {sorted(v)[math.ceil(.95*len(v))-1]:.3f} | {min(trial):.3f}–{max(trial):.3f} |')
    lines += ['', '## Correctness and trade-offs', '',
              '- Before lifecycle checks each history-retaining full build stores 60,000 versions, including 10,000 current rows. Ordinary InnoDB stores 10,000 current rows only. All 16 builds passed the recorded rollback and deletion/restoration assertions; all 12 history-retaining builds also preserved the historical deletion gap.',
              f'- Native committed updates took {med(d,"native","update"):.3f} ms versus {med(d,"trigger","update"):.3f} ms for triggers and {med(d,"manual","update"):.3f} ms for explicit manual auditing. The set-based manual history copy was faster than native in this workload; triggers were slower.',
              f'- Native full-history aggregate scans took {med(d,"native","all_versions"):.3f} ms versus {med(d,"manual","all_versions"):.3f} ms for manual history. Current aggregate scans were slower with native history ({med(d,"native","current_scan"):.3f} versus {med(d,"manual","current_scan"):.3f} ms). Initial-state scans also favored the two explicit history models. Point lookup medians were close.',
              '- Native versioning removes explicit archival DML, separate history-table maintenance, and hand-written union queries for these operations. The manual approach depends on every writer obeying the archival protocol. The trigger model automates the copy but still requires timestamp handling and trigger definitions. Native versioning does not replace application validity, backups or integrity policy.',
              '- This is a single-machine, single-writer, warm-up-based synthetic workload. Query plans, index layouts and statement counts differ by model. Allocation figures are estimates, not physical file sizes; the identical payload is not representative of Wikipedia text. No significance, universal performance advantage, production throughput or concurrent safety follows from these three builds.', '', '## Reproduction', '',
              'After normal WikiTime bootstrap, an administrator provisions the separate research schema (check that the existing loader account uses host `%`):', '', '```sql',
              'CREATE DATABASE IF NOT EXISTS wikitimeauditresearch;',
              'GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, TRIGGER',
              "ON wikitimeauditresearch.* TO 'wikitime_loader'@'%';", '```', '',
              'No application-schema privileges or global settings need changing. The benchmark requires the normal local environment, port 3307 and a new output filename. It creates and removes uniquely named scratch tables in this dedicated schema.', '', '```bash',
              'WIKITIME_DB_PORT=3307 python scripts/benchmark_audit_history.py \\',
              '  --rows 10000 --rounds 5 --trials 3 --repeats 20 --warmups 3 \\',
              '  --output results/audit_history_repeat.json', '', 'python scripts/report_audit_history.py', '```', '',
              'The report command regenerates the published report and figure from the original evidence, not the repeat. Raw files: [full](audit_history_full.json), [smoke](audit_history_smoke.json). Implementation: [benchmark](../scripts/benchmark_audit_history.py).', '']
    return '\n'.join(lines)


def update_docs(root,d):
    p=root/'README.md'; g=root/'docs/research_guide.md'
    text=p.read_text(encoding='utf-8'); guide=g.read_text(encoding='utf-8')
    anchor='## 7. Automated test coverage'; ga='### History retention does not replace integrity controls or backups'
    link='results/audit_history_2026-12-06.md'
    summary=(f'Native system versioning, explicit application-managed auditing and trigger-maintained auditing all retained 60,000 versions per full build and preserved tested rollback and deletion-gap semantics. '
             f'Native committed updates took {med(d,"native","update"):.3f} ms versus {med(d,"manual","update"):.3f} ms for manual and {med(d,"trigger","update"):.3f} ms for trigger auditing. Native full-history scans were faster, but its current scans were slower than both explicit-history models. Ordinary InnoDB retained no history. These single-writer results do not establish a universal winner.')
    if link not in text:
        require(text.count(anchor)==1,'README anchor missing')
        text=text.replace(anchor,'### Native versioning versus manual audit history\n\n'+summary+' See the [audit-history report]('+link+') for the workload, raw samples, storage and variability.\n\n'+anchor,1)
    if link not in guide:
        require(guide.count(ga)==1,'Research guide anchor missing')
        guide=guide.replace(ga,'### Native versioning replaces explicit archival logic, not every design choice\n\n'+summary+' See the [audit-history experiment](../'+link+').\n\n'+ga,1)
        row='| Compression | [Benchmark](../scripts/benchmark_compression.py) | [Report](../results/compression_2026-12-05.md) |'
        require(guide.count(row)==1,'Research guide index anchor missing')
        guide=guide.replace(row,row+'\n| Audit-history alternatives | [Benchmark](../scripts/benchmark_audit_history.py) | [Report](../'+link+') |',1)
    text=text.replace('the eight archived research reports','the nine archived research reports')
    guide=guide.replace('Eight report generators','Nine report generators')
    require(text.splitlines()[0]==p.read_text(encoding='utf-8').splitlines()[0],'Area declaration changed')
    p.write_text(text,encoding='utf-8'); g.write_text(guide,encoding='utf-8')


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',type=Path,default=ROOT); p.add_argument('--update-readme',action='store_true'); a=p.parse_args()
    root=a.root; full,counts=load(root/'results/audit_history_full.json',(10000,5,3,20,3)); smoke,sc=load(root/'results/audit_history_smoke.json',(100,2,1,3,1))
    print(f'PASS: {counts[0]+sc[0]} builds, {counts[1]+sc[1]} timed reads and {counts[2]+sc[2]} update samples validated.')
    (root/'results/audit_history_2026-12-06.md').write_text(report(full,smoke,counts,sc),encoding='utf-8')
    (root/'docs/figures/audit-history-latency.svg').write_text(svg(full),encoding='utf-8')
    print('PASS: Counts, recorded lifecycle flags, DDL, checkpoint order and raw statistics validated; report and SVG generated.')
    if a.update_readme:
        update_docs(root,full); print('PASS: README and research guide updated; Area 3 declaration preserved.')


if __name__=='__main__':
    main()
