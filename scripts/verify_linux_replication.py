"""Validate the archived independent run and reproduce its comparison report."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

import report_audit_history as audit
import report_compression as compression
import report_concurrent_integrity as concurrency
import report_historical_models as historical
import report_population_scaling as temporal
import report_runtime_plans as runtime

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / 'results'
EVIDENCE = RESULTS / 'linux_replication'
REPORT = RESULTS / 'linux_replication_2026-12-06.md'
COMMIT = '427dddddac2f6484a6b7e0289989c8478a0ed1a3'
RUN = '47685632205'
TEMPORAL = {
    'temporal-baseline': (10000, 10, 'temporal_benchmark_20261203T183350Z_a9c17d.json'),
    'temporal-deep-history': (10000, 30, 'temporal_benchmark_20261205T010727Z_9efa44.json'),
    'temporal-large-population': (100000, 4, 'temporal_benchmark_20261205T174845Z_f8f1fb.json'),
}
WORKLOADS = ('historical-models', 'yearly-runtime-plans', 'compression',
             'concurrent-integrity', *TEMPORAL, 'audit-history')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def model_med(d, model, metric):
    return median(metric(t['models'][model]) for t in d['trials'])


def temporal_check(d, n, rounds):
    require(d['parameters'] == dict(rows=n, rounds=rounds, trials=3,
                                    repeats=20, warmups=3), 'Temporal parameters')
    require(d['payload_bytes'] == 256 and d['random_seed'] == 20261203
            and d['source_counts_before'] == d['source_counts_after'] == [6, 72],
            'Temporal configuration or source counts')
    require([t['trial'] for t in d['trials']] == [1, 2, 3], 'Trial IDs')
    for t in d['trials']:
        expected = dict(current=n, all_versions=n*(rounds+1), historical=n*rounds)
        require(t['checks'] == 'PASS' and t['exact_counts'] == {
            'ordinary': {'current': n}, 'versioned': expected,
            'partitioned': expected}, 'Temporal correctness')
        require(set(t['query_ms']) == temporal.QUERIES and
                set(t['committed_update_ms']) == set(temporal.MODELS), 'Metric coverage')
        for row in t['query_ms'].values():
            temporal.validate_stats(row, 20)
        for row in t['committed_update_ms'].values():
            temporal.validate_stats(row, rounds)
        for q in ('current_scan', 'current_point', 'history_scan',
                  'history_point', 'initial_asof_scan'):
            plan = t['explain_partitions']['partitioned/'+q]
            expected_parts = {'p_current'} if q.startswith('current') else {'p_history', 'p_current'}
            require(len(plan) == 1 and set(plan[0]['partitions'].split(',')) == expected_parts,
                    'Partition selection mismatch')


def build():
    files = {}
    require({p.name for p in EVIDENCE.iterdir()} ==
            {'linux-'+w+'-1' for w in WORKLOADS}, 'Artifact set mismatch')
    for w in WORKLOADS:
        folder = EVIDENCE / ('linux-'+w+'-1')
        paths = list(folder.glob('*.json'))
        env = folder / 'environment.txt'
        require(len(paths) == 1 and set(folder.iterdir()) == {paths[0], env}, 'Artifact contents')
        text = env.read_text(encoding='utf-8')
        require(text.splitlines()[:3] == [f'Commit: {COMMIT}', f'Run: {RUN} / attempt 1',
                                           f'Workload: {w}'], 'Provenance mismatch')
        require('x86_64' in text and 'Python 3.13.18' in text and
                '11.8.10-MariaDB-ubu2404\t134217728\tNO' in text, 'Environment mismatch')
        files[w] = (paths[0], env)
    data = {w: read(p[0]) for w, p in files.items()}
    for w, d in data.items():
        require(d['python'] == '3.13.18', 'Python mismatch')
        if w != 'concurrent-integrity':
            require(d['server_version'] == '11.8.10-MariaDB-ubu2404' and
                    d.get('innodb_buffer_pool_bytes', d.get('buffer_pool_bytes')) == 134217728,
                    'Server configuration mismatch')
    snapshot = digest(ROOT/'data/wiki_snapshot.json')
    extended = digest(ROOT/'data/wiki_extended_metadata.json.gz')
    h = data['historical-models']; hm = read(RESULTS/'historical_models_full.json')
    historical.summarize(h, snapshot); historical.summarize(hm, snapshot)
    c = data['compression']; cm = read(RESULTS/'compression_full.json')
    require(c['source']['sha256'] == cm['source']['sha256'] == snapshot, 'Compression source hash')
    compression.validate(c, 3, 10); compression.validate(cm, 3, 10)
    y = data['yearly-runtime-plans']; ym = read(RESULTS/'runtime_plans_full.json')
    require(y['dataset']['sha256'] == ym['dataset']['sha256'] == extended, 'Extended hash')
    ys = runtime.validate(y, 19507, 3, 10); yms = runtime.validate(ym, 19507, 3, 10)
    for d in (y, ym):
        for trial in d['trials']:
            for m, years in [('replay_yearly', 1), ('direct_yearly', 26), ('direct_plain', 26)]:
                require(len(trial['models'][m]['history_end_years']) == years, 'Year distribution')
    con, _ = concurrency.validate(files['concurrent-integrity'][0], 3)
    concurrency.validate(RESULTS/'concurrent_integrity_full.json', 3)
    a, counts = audit.load(files['audit-history'][0], (10000, 5, 3, 20, 3))
    am, _ = audit.load(RESULTS/'audit_history_full.json', (10000, 5, 3, 20, 3))
    require(counts == (12, 1020, 60), 'Audit dimensions')
    lines = ['# Independent Linux replication of selected full-size workloads', '',
             '## Provenance and scope', '',
             f'- [GitHub Actions run {RUN}](https://github.com/nooor360/wikitime-mariadb-2026/actions/runs/{RUN}), attempt 1, December 6, 2026; commit `{COMMIT}`.',
             '- Eight successful jobs on disposable Ubuntu 24.04 x86-64 runners; Python 3.13.18, MariaDB 11.8.10, 128 MiB InnoDB buffer pool. Original measurements used a macOS ARM64 client and Docker.',
             '- Same pinned inputs and selected full-size configurations; each timed workload has three trial builds per model. The concurrency workload has three repetitions of five schedules. The runner CPU models and environments differ by job; this is not a controlled OS or hardware comparison.',
             '- The workflow bootstraps and runs the application suite, checks scratch cleanup and reruns the suite before uploading evidence. The offline verifier checks recorded parameters, counts, assertions and available raw statistics/plans; it does not rerun MariaDB.', '',
             '## Temporal scaling: current and historical scans', '',
             'Times are milliseconds, medians of trial medians. The three configurations vary history depth or current population; they are not a complete scaling sweep on Linux.', '',
             '| Current rows | Versions per history-retaining table | Environment | Ordinary current | Unpartitioned current | Partitioned current | Current speedup | Unpartitioned history | Partitioned history |',
             '| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for w, (n, r, local) in TEMPORAL.items():
        for label, d in [('Mac', read(RESULTS/local)), ('Linux', data[w])]:
            temporal_check(d, n, r)
            v = [median(t['query_ms'][k]['median_ms'] for t in d['trials']) for k in
                 ('ordinary/current_scan','versioned/current_scan','partitioned/current_scan',
                  'versioned/history_scan','partitioned/history_scan')]
            lines.append(f'| {n:,} | {n*(r+1):,} | {label} | {v[0]:.3f} | {v[1]:.3f} | {v[2]:.3f} | {v[1]/v[2]:.2f}x | {v[3]:.3f} | {v[4]:.3f} |')
    lines += ['', 'Current scans select `p_current` alone in every partitioned build; historical scans and initial `AS OF` scans select both partitions. The current-scan advantage recurs in all three configurations on both environments. Historical scans do not consistently improve. Larger Linux workloads are substantially slower in absolute terms, so these results do not isolate a platform effect.', '',
              '### Between-build variability: current scan', '',
              'Ranges are minimum and maximum of three build medians (ms), not confidence intervals.', '',
              '| Workload | Environment | Unpartitioned range | Partitioned range |', '| --- | --- | ---: | ---: |']
    for w, (_, _, local) in TEMPORAL.items():
        for label, d in [('Mac', read(RESULTS/local)), ('Linux', data[w])]:
            ranges = []
            for m in ('versioned', 'partitioned'):
                v = [t['query_ms'][m+'/current_scan']['median_ms'] for t in d['trials']]
                ranges.append(f'{min(v):.3f}–{max(v):.3f}')
            lines.append(f'| {w.removeprefix("temporal-")} | {label} | {ranges[0]} | {ranges[1]} |')
    lines += ['', '## Historical timestamp models', '',
              'All nine builds per environment verified source content and metadata. Replay uses measured import-time mappings, direct insertion uses historical system timestamps, and bitemporal lookup uses application validity.', '',
              '| Model | Mac import (ms) | Linux import (ms) | Mac lookup (ms) | Linux lookup (ms) |', '| --- | ---: | ---: | ---: | ---: |']
    for m in historical.MODELS:
        v = [model_med(d, m, fn) for fn in (lambda x:x['import_ms'], lambda x:x['query_ms']['median_ms']) for d in (hm,h)]
        lines.append(f'| {m} | ' + ' | '.join(f'{x:.3f}' for x in v) + ' |')
    lines += ['', 'Direct insertion and bitemporal import both beat per-revision replay in these builds. Their meanings are not interchangeable; the bitemporal model retains the two clocks independently.', '',
              '## Yearly partitioning and actual execution plans', '',
              'Both environments used 19,507 revision metadata records (not full text). Replay concentrated all 19,501 historical records in the import year; both direct models retained historical end dates across 26 years. Each environment captured 279 SELECT runtime plans.', '',
              '| Model | Environment | Current rows read | Current pages accessed | Historical median rows read | Historical median pages accessed |', '| --- | --- | ---: | ---: | ---: | ---: |']
    for m in runtime.MODELS:
        for label, s in [('Mac',runtime.summary(yms[m])), ('Linux',runtime.summary(ys[m]))]:
            lines.append(f'| {m} | {label} | {s["current"]:g} | {s["cp"]:g} | {s["hr"]:g} | {s["hp"]:g} |')
    lines += ['', 'Current partition pruning reads six rows instead of 19,507 on both environments. Historical queries can traverse many partitions. Runtime row counters describe table access, and buffer-pool page accesses are not physical disk reads.', '',
              '## Compression', '', '| Model | Mac allocation (KiB) | Linux allocation (KiB) | Mac lookup (ms) | Linux lookup (ms) |', '| --- | ---: | ---: | ---: | ---: |']
    for m in compression.MODELS:
        v = [model_med(d,m,fn) for fn in (lambda x:(x['data_bytes_estimate']+x['index_bytes_estimate'])/1024,lambda x:x['historical_lookup']['median_ms']) for d in (cm,c)]
        lines.append(f'| {m} | {v[0]:,.0f} | {v[1]:,.0f} | {v[2]:.3f} | {v[3]:.3f} |')
    lines += ['', 'All content hashes and periods verified. Both compression approaches reduced estimated allocation by 54.39% in each environment, at the cost of higher median historical lookup latency. Allocation is engine metadata rather than a physical file-size measurement.', '',
              '## Native versus explicit audit history', '', '| Model | Environment | Update (ms) | Current scan (ms) | Full-history scan (ms) | Initial AS OF scan (ms) |', '| --- | --- | ---: | ---: | ---: | ---: |']
    for m in audit.MODELS:
        for label,d in [('Mac',am),('Linux',a)]:
            v = [audit.med(d,m,k) for k in ('update','current_scan','all_versions','initial_asof_scan')]
            lines.append(f'| {m} | {label} | ' + ' | '.join(audit.number(x) for x in v) + ' |')
    lines += ['', 'All twelve Linux builds passed rollback and deletion/restoration assertions; the nine history-retaining builds also retained the deletion gap. Native history preserved 60,000 versions per build. Both environments show the same update ranking (ordinary, manual, native, trigger); native full-history scans were faster than explicit history, but current scans were slower. Ordinary storage is a no-history reference, not an equivalent auditing model.', '',
              '## Concurrent temporal integrity', '',
              f'Linux reproduced {sum(x["overlap_pairs"] > 0 for x in con["cases"])} overlapping cases out of three unguarded check-then-write schedules; none of twelve protected schedules overlapped. This agrees with the original local result. Both the native constraint and logical-key lock protocol passed the tested commit, rollback and sequential positive controls. It does not establish production throughput or safety for arbitrary writers.', '',
              '## Limits and reproduction', '',
              'The results support repeatability of selected correctness checks and qualitative trade-offs, not equality of latency distributions or a universal performance ranking. The jobs use different runner hardware, three builds per model, warm queries and distinct cache and scheduling conditions. Full-size replication covers these eight configurations, not every original scaling point or standalone experiment. The main application schema is unchanged.', '',
              'Use the [manual workflow](../.github/workflows/research-replication.yml) on a fresh checkout to repeat the selected workload matrix. Download its eight artifacts. Archived evidence below preserves the original JSON and environment files; the SHA-256 values identify the files used for this report, rather than authenticating their external origin.', '',
              'From the repository root, run `python scripts/verify_linux_replication.py` to validate the recorded evidence and check that this report reproduces. Use `--write` to regenerate the report deliberately.', '',
              '| Workload | Raw JSON | Environment |', '| --- | --- | --- |']
    for w,(p,e) in files.items():
        lines.append(f'| {w} | [JSON]({p.relative_to(RESULTS).as_posix()}) | [Environment]({e.relative_to(RESULTS).as_posix()}) |')
    lines += ['', '### Evidence SHA-256', '', '```text']
    for w,(p,e) in files.items():
        for f in (p,e):
            lines.append(f'{digest(f)}  {f.relative_to(RESULTS).as_posix()}')
    lines += ['```', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Regenerate the comparison report')
    args = parser.parse_args()
    generated = build()
    if args.write:
        REPORT.write_text(generated, encoding='utf-8')
    else:
        require(REPORT.read_text(encoding='utf-8') == generated, 'Replication report differs')
    print('PASS: Eight independent Linux artifacts validated; comparison report reproduced.')


if __name__ == '__main__':
    main()
