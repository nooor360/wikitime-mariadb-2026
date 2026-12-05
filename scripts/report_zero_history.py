"""Reproduce the supplemental zero-history report from preserved evidence."""
import argparse
import json
from pathlib import Path
from statistics import median

from report_partition_crossover import (
    MODELS, QUERIES, load, med, nversions, require, validate_stats,
)

FILE = 'temporal_benchmark_20261205T011654Z_d28d8a.json'
REPORT = 'partition_zero_history_2026-12-05.md'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument('--update-readme', action='store_true')
    args = p.parse_args()
    root = args.root.resolve()
    original = load(root)
    d = json.loads((root / 'results' / FILE).read_text())
    require(d['parameters'] == dict(rows=10000, rounds=0, trials=3, repeats=20, warmups=3), 'Unexpected baseline parameters')
    for key in ('server_version', 'innodb_buffer_pool_bytes', 'client_platform', 'python', 'database_port', 'payload_bytes', 'random_seed'):
        require(d[key] == original[0][key], 'Environment mismatch: ' + key)
    require(d['source_counts_before'] == d['source_counts_after'] == [6, 72], 'Source counts')
    require([t['trial'] for t in d['trials']] == [1, 2, 3], 'Trial IDs')
    for t in d['trials']:
        expected = dict(current=10000, all_versions=10000, historical=0)
        require(t['checks'] == 'PASS' and t['exact_counts'] == dict(ordinary=dict(current=10000), versioned=expected, partitioned=expected), 'Trial counts')
        require(set(t['query_ms']) == QUERIES and t['committed_update_ms'] == {}, 'Unexpected metrics')
        for q in t['query_ms'].values():
            validate_stats(q, 20)
        for m in MODELS:
            r = t['storage_estimates'][m]
            require({x[0] for x in r} == ({'p_current', 'p_history'} if m == 'partitioned' else {None}), 'Storage partition mismatch')
            require(all(x[2] >= 0 and x[3] >= 0 for x in r), 'Invalid allocation')
        plans = t['explain_partitions']
        require(plans['partitioned/current_scan'][0]['partitions'] == 'p_current', 'Current pruning')
        require(set(plans['partitioned/history_scan'][0]['partitions'].split(',')) == {'p_current', 'p_history'}, 'History plan')
    a, b, c = [med(d, m, 'current_scan') for m in MODELS]
    extra = (med(d, 'partitioned', 'storage') - med(d, 'versioned', 'storage')) * 1024
    lines = ['# Supplement: partitioning with zero accumulated history', '',
        'This later experiment extends the [original five-scale report](partition_crossover_2026-12-05.md), which remains reproducible from its original five JSON files.', '',
        '## Protocol', '', f'- Recorded UTC: `{d["utc"]}`; MariaDB `{d["server_version"]}`; Python `{d["python"]}`.',
        f'- Client `{d["client_platform"]}`; port {d["database_port"]}; buffer pool {d["innodb_buffer_pool_bytes"] // 2**20} MiB.',
        '- 10,000 current rows, 256-byte payload, zero update rounds, three trial builds per configuration.',
        '- 720 measured reads and 108 configured warm-up reads; no committed update samples.',
        '- Both versioned tables had exactly 10,000 total versions and no historical rows. The pinned source counts remained 6 articles and 72 revisions.', '',
        '## Baseline results', '', 'Query cells show median of trial medians / median of trial p95s (ms). Storage is data/index allocation metadata, not physical disk usage.', '',
        '| Measurement | Ordinary | Unpartitioned | Partitioned |', '| --- | ---: | ---: | ---: |']
    for key in ('current_scan', 'current_point', 'history_scan', 'history_point', 'initial_asof_scan'):
        cells = [f'{med(d,m,key):.3f} / {med(d,m,key,"p95_ms"):.3f}' if m+'/'+key in QUERIES else 'N/A' for m in MODELS]
        lines.append('| '+key.replace('_',' ')+' | '+' | '.join(cells)+' |')
    lines.append('| Allocated MiB | '+' | '.join(f'{med(d,m,"storage"):.3f}' for m in MODELS)+' |')
    lines += ['', '| Trial | Unpartitioned current scan (ms) | Partitioned current scan (ms) |', '| ---: | ---: | ---: |']
    for t in d['trials']:
        lines.append(f'| {t["trial"]} | {t["query_ms"]["versioned/current_scan"]["median_ms"]:.3f} | {t["query_ms"]["partitioned/current_scan"]["median_ms"]:.3f} |')
    lines += ['', '## Combined six-scale summary', '', '| Total versions | Ordinary (ms) | Unpartitioned (ms) | Partitioned (ms) | Speedup |', '| ---: | ---: | ---: | ---: | ---: |']
    for run in [d]+original:
        x,y,z = [med(run,m,'current_scan') for m in MODELS]
        lines.append(f'| {nversions(run):,} | {x:.3f} | {y:.3f} | {z:.3f} | {y/z:.2f}x |')
    lines += ['', '## Interpretation', '',
        f'- With zero history, partitioning reduced median current scan latency by {(1-c/b)*100:.1f}% ({b-c:.3f} ms; {b/c:.2f}x), with {extra:.0f} KiB additional estimated allocation. The partitioned scan was faster in each of the three paired trials.',
        '- All three current scan plans selected only p_current; full-history scans selected both partitions. The unpartitioned current scan also includes a system-time visibility predicate in its plan. This is a plausible contributor to the baseline difference, not a separately isolated cause.',
        '- No current-scan latency crossover was observed across the six sampled depths. A small benefit was already observed at zero history. This does not establish a universal crossover or a workload-wide economic break-even.',
        '- The baseline was run separately after the five-scale experiment, not randomized jointly with it. Three trials are descriptive evidence, not a significance test. Other query types did not consistently benefit.',
        '- Zero rounds means update timing is not applicable, not zero latency. The original report remains the source for update and workload trade-offs.', '',
        '## Reproduction', '', 'Run with the patched benchmark on the secondary database, with the virtual environment active:', '', '```bash', 'WIKITIME_DB_PORT=3308 python scripts/benchmark_temporal.py --rows 10000 --rounds 0 --trials 3 --repeats 20 --warmups 3', '```', '',
        'The benchmark writes a new timestamped JSON file. This report generator intentionally uses the preserved baseline and five earlier files, not a silently substituted rerun.', '',
        '```bash', 'python scripts/report_zero_history.py', '```', '', f'- [Raw baseline evidence]({FILE})', '- [Original five-scale report](partition_crossover_2026-12-05.md)', '- [Report generator](../scripts/report_zero_history.py)', '']
    report = '\n'.join(lines)
    if args.update_readme:
        rp = root/'README.md'
        text = rp.read_text()
        first = text.splitlines()[0]
        old = 'Partitioning benefited current aggregate scans at every\ntested scale. The exact crossover below 20,000 versions\nremains unmeasured.'
        new = ('Partitioning benefited current aggregate scans at every\n'
               'tested scale in the original five-scale experiment. A later\n'
               f'zero-history baseline also showed a small benefit ({b/c:.2f}x).\n'
               'No current-scan latency crossover was observed across the six\n'
               'sampled depths; a workload-wide break-even is not established.\n\n'
               f'- [Supplementary zero-history baseline](results/{REPORT})')
        require(text.count(old) == 1 or (old not in text and text.count(new) == 1), 'README anchor mismatch; no files written')
        text = text.replace(old, new, 1)
        require(text.splitlines()[0] == first, 'Area declaration changed')
    (root/'results'/REPORT).write_text(report)
    if args.update_readme:
        rp.write_text(text)
    print('PASS: Baseline counts, 720 samples, statistics and plans validated.')
    print('PASS: All five earlier datasets revalidated; six-scale report generated.')
    if args.update_readme:
        print('PASS: README updated; Area 3 declaration preserved.')


if __name__ == '__main__':
    main()
