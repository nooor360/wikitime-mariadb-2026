"""Validate archived concurrency evidence and regenerate the research report."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
REPORT = 'concurrent_integrity_2026-12-05.md'
HEADING = '### Concurrent application-time integrity'
ANCHOR = '### Compression of real historical content'
A = ['2020-01-01', '2020-04-01']
B = ['2020-03-01', '2020-06-01']
MODES = [('preflight_only', None), ('native', 'commit'),
         ('native', 'rollback'), ('key_lock', 'commit'), ('key_lock', 'rollback')]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(path, trials):
    raw = path.read_bytes()
    d = json.loads(raw)
    require(d['trials'] == trials and d['synthetic'] is True and d['port'] == 3307
            and d['scratch_cleanup_completed'] is True, f'{path.name}: scope')
    require(d['period_a'] == A and d['period_b'] == B, 'Unexpected periods')
    sessions = d['sessions']
    require(len(sessions) == 2 and sessions[0][0] != sessions[1][0], 'Session identities')
    require(all(s[1:] == ['wikitimeportionresearch', '11.8.10-MariaDB-ubu2404',
                          'READ-COMMITTED', 2, 'DEFAULT'] for s in sessions), 'Session settings')
    require('WITHOUT OVERLAPS' in d['ddl']['native'] and
            'WITHOUT OVERLAPS' not in d['ddl']['plain'] and
            all('ENGINE=InnoDB' in s for s in d['ddl'].values()), 'DDL mismatch')
    cases = d['cases']
    require(len(cases) == trials * 5, 'Case count')
    for t in range(1, trials + 1):
        block = [c for c in cases if c['trial'] == t]
        require([(c['mode'], c.get('writer_a')) for c in block] == MODES, 'Scenario coverage')
        for c in block:
            if c['mode'] == 'preflight_only':
                require(c['preflight_counts'] == [0, 0] and c['rows'] == [A, B]
                        and c['overlap_pairs'] == 1, 'Unguarded result')
                continue
            first, retry = c['writer_b_while_a_open'], c['writer_b_retry']
            native = c['mode'] == 'native'
            committed = c['writer_a'] == 'commit'
            expected = A if committed else B
            require(first['outcome'] == 'sql_rejected' and first['code'] == 1205
                    and first['stage'] == ('insert' if native else 'logical_key_lock'), 'Initial lock outcome')
            if committed:
                require(retry['outcome'] == ('sql_rejected' if native else 'application_rejected')
                        and retry['stage'] == ('insert' if native else 'overlap_check')
                        and (retry.get('code') == 1062 if native else 'code' not in retry), 'Commit retry')
            else:
                require(retry['outcome'] == 'committed' and retry['stage'] == 'commit', 'Rollback retry')
            require(c['rows_before_controls'] == [expected] and c['overlap_pairs'] == 0, 'Persisted rows')
            require(all(c[k]['outcome'] == 'committed' for k in
                        ('adjacent_control', 'different_key_control')), 'Positive controls')
            require(c['final_rows'] == [expected, [expected[1], '2020-07-01']]
                    and c['different_key_rows'] == [B], 'Final controls')
            require(all(c[k]['elapsed_ms'] > 0 for k in ('writer_b_while_a_open',
                       'writer_b_retry', 'adjacent_control', 'different_key_control')), 'Timing values')
    return d, hashlib.sha256(raw).hexdigest()


def build(smoke, full, sh, fh):
    lines = ['# Concurrent application-time integrity', '', '## Scope and protocol', '',
             f'- Recorded UTC: `{full["utc"]}` (full run); `{smoke["utc"]}` (smoke run).',
             f'- MariaDB `{full["sessions"][0][2]}`; Python `{full["python"]}`; port {full["port"]}.',
             '- Two independent InnoDB connections in the isolated research schema `wikitimeportionresearch`.',
             '- `READ COMMITTED`; session lock wait timeout 2 seconds; session system-time viewpoint `DEFAULT`.',
             '- Synthetic application-time intervals only: A = [2020-01-01, 2020-04-01), B = [2020-03-01, 2020-06-01).',
             '- One smoke trial and three full trials, each with five transaction scenarios.',
             '- In the unguarded case, both sessions check before either inserts; A commits, then B inserts using its stale check.',
             '- In protected cases, A stays open during the entire first B attempt. B rolls back its failed transaction and retries after A commits or rolls back.',
             '- The key-lock model locks a pre-existing logical-key row with `SELECT ... FOR UPDATE` before checking and inserting.',
             '', '## Results', '',
             '| Scenario | First B attempt | B retry after A ends | Cases with overlap |',
             '| --- | --- | --- | ---: |',
             '| Preflight only | Committed after A commits | Not applicable | 3/3 |',
             '| Native constraint / A commits | Timeout 1205 | Duplicate key 1062 | 0/3 |',
             '| Native constraint / A rolls back | Timeout 1205 | Committed | 0/3 |',
             '| Key lock / A commits | Timeout 1205 | Application rejects overlap | 0/3 |',
             '| Key lock / A rolls back | Timeout 1205 | Committed | 0/3 |', '',
             'All 12 protected full-run cases preserved non-overlapping intervals. Both sequential positive controls succeeded in every protected case (24/24 control writes): an adjacent interval for the same key and overlapping dates for a distinct key. The smoke run reproduced all five outcomes and eight control writes.', '',
             '## Observed timing', '',
             'Medians of the three full-trial elapsed measurements, in milliseconds. First attempts intentionally time out; these are not throughput or normal latency comparisons.', '',
             '| Protected scenario | First B attempt (ms) | Retry (ms) |', '| --- | ---: | ---: |']
    for mode, action in MODES[1:]:
        cases = [c for c in full['cases'] if (c['mode'], c.get('writer_a')) == (mode, action)]
        times = [median(c[k]['elapsed_ms'] for c in cases) for k in ('writer_b_while_a_open','writer_b_retry')]
        lines.append(f'| {mode} / {action} | {times[0]:.3f} | {times[1]:.3f} |')
    lines += ['', '## Interpretation and limitations', '',
              '- An application preflight alone has a check-then-write race even under READ COMMITTED. The experiment explicitly schedules both checks before writes.',
              '- The native `UNIQUE KEY (article_id, validity WITHOUT OVERLAPS)` constraint prevented conflicting inserts in this protocol. A timeout does not itself establish a permanent constraint violation: after A rolled back, B could commit on retry.',
              '- Explicit locking serialized the logical-key validation protocol. It depends on all writers taking the same pre-existing key lock and retaining it until commit or rollback; bypassing the protocol is not prevented by the plain table.',
              '- Positive controls were sequential, not a demonstration of parallel throughput across distinct keys. These schedules do not establish fairness, deadlock rates, behavior under other isolation levels, or production performance.',
              '- The experiment uses scratch application-time tables, not the application bitemporal schema or manually imported system-time history. No application migration is implied. Scratch cleanup is recorded as successful.',
              '- The offline generator validates recorded outcomes and session metadata, not a fresh database execution.', '',
              '## Reproduction', '',
              'Use the normal virtual environment and provision the isolated research schema as described in the [historical modelling report](historical_models_2026-12-04.md). Use unused output filenames.', '',
              '```bash', 'WIKITIME_DB_PORT=3307 python scripts/concurrent_integrity.py \\',
              '  --trials 1 --output results/concurrent_integrity_repeat_smoke.json',
              'WIKITIME_DB_PORT=3307 python scripts/concurrent_integrity.py \\',
              '  --trials 3 --output results/concurrent_integrity_repeat_full.json',
              'python scripts/report_concurrent_integrity.py', '```', '',
              'The report generator reads the original archived evidence, not the newly named repeat files.', '',
              f'- [Full raw evidence](concurrent_integrity_full.json): SHA-256 `{fh}`.',
              f'- [Smoke raw evidence](concurrent_integrity_smoke.json): SHA-256 `{sh}`.',
              '- [Experiment implementation](../scripts/concurrent_integrity.py).',
              '- [Report generator](../scripts/report_concurrent_integrity.py).', '']
    return '\n'.join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--update-readme', action='store_true')
    args = p.parse_args()
    results = ROOT / 'results'
    smoke, sh = validate(results / 'concurrent_integrity_smoke.json', 1)
    full, fh = validate(results / 'concurrent_integrity_full.json', 3)
    report = build(smoke, full, sh, fh)
    section = f'''{HEADING}

Two independent InnoDB sessions under `READ COMMITTED` reproduced a
check-then-write race: preflight-only validation allowed overlapping
periods in all three full trials. Native `WITHOUT OVERLAPS` and explicit
logical-key locking prevented overlaps in all 12 protected scenarios.
Retries after rollback succeeded; all 24 sequential positive-control
writes succeeded. This is a controlled synthetic integrity experiment,
not a concurrent throughput benchmark or application schema migration.

[Concurrency report](results/{REPORT}) ·
[Experiment](scripts/concurrent_integrity.py) ·
[Raw evidence](results/concurrent_integrity_full.json) ·
[Report generator](scripts/report_concurrent_integrity.py)

'''
    if args.update_readme:
        readme = ROOT / 'README.md'
        old = readme.read_text(encoding='utf-8')
        require(old.count(ANCHOR) == 1, 'README anchor mismatch; no files written')
        require(HEADING not in old or section in old, 'Existing section differs; no files written')
        new = old if section in old else old.replace(ANCHOR, section + ANCHOR, 1)
        require(old.splitlines()[0] == new.splitlines()[0], 'Area declaration changed')
    (results / REPORT).write_text(report, encoding='utf-8')
    if args.update_readme:
        readme.write_text(new, encoding='utf-8')
    print('PASS: 20 scenarios, two-session settings, outcomes and persisted intervals validated.')
    print('PASS: 32 sequential positive-control writes validated; report generated.')
    if args.update_readme:
        print('PASS: README updated; Area 3 declaration preserved.')


if __name__ == '__main__':
    main()
