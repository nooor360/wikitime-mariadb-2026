"""Compare three historical time models on the pinned WikiTime snapshot.

Only uniquely named scratch tables in wikitimeportionresearch are written.
Run from the existing WikiTime checkout. No global settings are changed.
"""
import argparse
import hashlib
import json
import math
import os
import platform
import random
import statistics
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pymysql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DATABASE = 'wikitimeportionresearch'
MODELS = ('replay', 'direct', 'bitemporal')
SEED = 20261204


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def utc(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(
        timezone.utc).replace(tzinfo=None)


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def dataset():
    raw = (ROOT / 'data/wiki_snapshot.json').read_bytes()
    snapshot = json.loads(raw)
    cutoff = utc(snapshot['cutoff_utc'])
    groups = []
    for article in snapshot['articles']:
        rows = sorted(article['revisions'], key=lambda r: r['timestamp'])
        starts = [utc(r['timestamp']) for r in rows]
        require(all(a < b for a, b in zip(starts, starts[1:] + [cutoff])),
                'Source periods must be strictly increasing')
        groups.append([
            (article['article_id'], r['revision_id'], start, r['editor_name'],
             r['edit_comment'], r['content'], end)
            for r, start, end in zip(rows, starts, starts[1:] + [cutoff])
        ])
    require(len(groups) == 6 and sum(map(len, groups)) == 72,
            'Expected the pinned six-article, 72-revision snapshot')
    return groups, cutoff, hashlib.sha256(raw).hexdigest()


def stats(values):
    return {'median_ms': statistics.median(values),
            'p95_ms': sorted(values)[math.ceil(.95 * len(values)) - 1],
            'min_ms': min(values), 'max_ms': max(values),
            'samples_ms': values}


def run_trial(conn, groups, cutoff, number, repeats, rng):
    names = {m: 'wt_models_' + uuid4().hex[:16] + '_' + m for m in MODELS}
    created = []
    rows = [r for g in groups for r in g]
    expected = {(r[0], r[1]): (r[2], r[3], r[4], digest(r[5])) for r in rows}
    order = list(MODELS)
    rng.shuffle(order)
    metrics = {}
    with conn.cursor() as cur:
        def q(sql, params=()):
            cur.execute(sql, params)
            return cur.fetchall()

        try:
            # Get the engine's active-row sentinel instead of hard-coding it.
            probe = 'wt_models_' + uuid4().hex[:16] + '_sentinel'
            q(f'CREATE TABLE `{probe}` (id INT PRIMARY KEY) '
              'ENGINE=InnoDB WITH SYSTEM VERSIONING')
            created.append(probe)
            q(f'INSERT INTO `{probe}` (id) VALUES (1)')
            conn.commit()
            sentinel = q(f'SELECT ROW_END FROM `{probe}`')[0][0]
            conn.commit()
            for model in order:
                table = names[model]
                base = ('article_id BIGINT NOT NULL, revision_id BIGINT NOT NULL, '
                        'source_time DATETIME(6) NOT NULL, editor_name TEXT NOT NULL, '
                        'edit_comment TEXT NOT NULL, content LONGTEXT NOT NULL, ')
                extra = ('valid_from DATETIME(6) NOT NULL, '
                         'valid_to DATETIME(6) NOT NULL, '
                         'PERIOD FOR validity(valid_from, valid_to), '
                         'PRIMARY KEY(article_id, valid_from)'
                         if model == 'bitemporal' else 'PRIMARY KEY(article_id)')
                q(f'CREATE TABLE `{table}` ({base}{extra}) '
                  'ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 WITH SYSTEM VERSIONING')
                created.append(table)
                cols = 'article_id,revision_id,source_time,editor_name,edit_comment,content'
                start = time.perf_counter_ns()
                if model == 'replay':
                    for group in groups:
                        first, *rest = group
                        cur.execute(f'INSERT INTO `{table}` ({cols}) '
                                    'VALUES (%s,%s,%s,%s,%s,%s)', first[:6])
                        conn.commit()
                        for r in rest:
                            cur.execute(f'UPDATE `{table}` SET revision_id=%s, '
                                        'source_time=%s,editor_name=%s,edit_comment=%s,'
                                        'content=%s WHERE article_id=%s',
                                        (*r[1:6], r[0]))
                            conn.commit()
                elif model == 'direct':
                    q('SET SESSION system_versioning_insert_history=1')
                    for group in groups:
                        values = [(*r[:6], r[2], r[6] if i < len(group)-1 else sentinel)
                                  for i, r in enumerate(group)]
                        cur.executemany(f'INSERT INTO `{table}` ({cols},ROW_START,ROW_END) '
                                        'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)', values)
                        conn.commit()
                    q('SET SESSION system_versioning_insert_history=0')
                else:
                    for group in groups:
                        values = [(*r[:6], r[2], r[6]) for r in group]
                        cur.executemany(f'INSERT INTO `{table}` ({cols},valid_from,valid_to) '
                                        'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)', values)
                        conn.commit()
                elapsed = (time.perf_counter_ns() - start) / 1e6
                viewpoint = q('SELECT UTC_TIMESTAMP(6)')[0][0]
                conn.commit()
                all_rows = q(f'SELECT article_id,revision_id,source_time,editor_name,'
                             f'edit_comment,content,ROW_START,ROW_END FROM `{table}` '
                             'FOR SYSTEM_TIME ALL ORDER BY article_id,source_time')
                actual = {(r[0], r[1]): (r[2], r[3], r[4], digest(r[5])) for r in all_rows}
                require(len(all_rows) == 72 and actual == expected,
                        f'{model}: source metadata or content differs')
                current = q(f'SELECT COUNT(*) FROM `{table}`')[0][0]
                require(current == (72 if model == 'bitemporal' else 6),
                        f'{model}: unexpected current count {current}')
                mappings = {(r[0], r[1]): r[6] for r in all_rows}
                for g in groups:
                    versions = [r for r in all_rows if r[0] == g[0][0]]
                    if model != 'bitemporal':
                        require(all(r[6] < r[7] for r in versions), 'Nonpositive system period')
                        require(all(a[7] == b[6] for a, b in zip(versions, versions[1:])),
                                'System period gap or overlap')
                        require(versions[-1][7] == sentinel, 'Missing active version')
                    if model == 'direct':
                        require(all(r[6] == r[2] for r in versions), 'Direct dates differ')
                    if model == 'replay':
                        require(all(r[6] > cutoff for r in versions), 'Unexpected replay clock')
                if model == 'bitemporal':
                    periods = q(f'SELECT article_id,revision_id,valid_from,valid_to FROM `{table}`')
                    require(set(periods) == {(r[0],r[1],r[2],r[6]) for r in rows},
                            'Bitemporal validity periods differ')
                # Query the same revision and full payload at each start and midpoint.
                jobs = []
                for r in rows:
                    for instant in (r[2], r[2] + (r[6]-r[2])/2):
                        if model == 'bitemporal':
                            sql = (f'SELECT revision_id,content FROM `{table}` '
                                   'FOR SYSTEM_TIME AS OF TIMESTAMP %s '
                                   'WHERE article_id=%s AND valid_from<=%s AND valid_to>%s')
                            params = (viewpoint, r[0], instant, instant)
                        else:
                            sql = (f'SELECT revision_id,content FROM `{table}` '
                                   'FOR SYSTEM_TIME AS OF TIMESTAMP %s WHERE article_id=%s')
                            params = (mappings[(r[0],r[1])] if model == 'replay' else instant, r[0])
                        jobs.append((sql, params, r[1], digest(r[5])))
                samples = []
                for repeat in range(repeats+1):
                    rng.shuffle(jobs)
                    for sql, params, rev, h in jobs:
                        t = time.perf_counter_ns()
                        answer = q(sql, params)
                        dt = (time.perf_counter_ns()-t)/1e6
                        require(len(answer)==1 and answer[0][0]==rev and digest(answer[0][1])==h,
                                f'{model}: historical lookup mismatch for {rev}')
                        if repeat:
                            samples.append(dt)
                # Direct calendar-time queries on replay cannot reconstruct the original dates.
                if model == 'replay':
                    for g in groups:
                        require(not q(f'SELECT revision_id FROM `{table}` FOR SYSTEM_TIME '
                                      'AS OF TIMESTAMP %s WHERE article_id=%s', (g[0][2],g[0][0])),
                                'Replay unexpectedly returns data at original source time')
                conn.commit()
                analyze = q(f'ANALYZE TABLE `{table}`')
                require(any(str(r[-1]).upper() == 'OK' for r in analyze),
                        f'ANALYZE TABLE did not report OK: {analyze}')
                storage = q('SELECT DATA_LENGTH,INDEX_LENGTH FROM information_schema.TABLES '
                            'WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s', (DATABASE,table))[0]
                metrics[model] = {'import_ms': elapsed, 'current_rows': current,
                                  'all_rows': len(all_rows), 'historical_rows': len(all_rows)-current,
                                  'query_ms': stats(samples), 'data_bytes_estimate': int(storage[0]),
                                  'index_bytes_estimate': int(storage[1]),
                                  'first_system_start': min(r[6] for r in all_rows),
                                  'last_system_start': max(r[6] for r in all_rows),
                                  'source_content_and_metadata_verified': True,
                                  'lookup_checks_including_warmup': len(jobs)*(repeats+1)}
                conn.commit()
                print(f'Trial {number} {model:10s}: import {elapsed:.3f} ms; '
                      f'query median {metrics[model]["query_ms"]["median_ms"]:.3f} ms; '
                      f'current/all {current}/{len(all_rows)}', flush=True)
            return {'trial': number, 'order': order, 'models': metrics}
        finally:
            conn.rollback()
            try:
                q('SET SESSION system_versioning_insert_history=0')
            finally:
                for table in reversed(created):
                    q(f'DROP TABLE `{table}`')
                conn.commit()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--trials', type=int, default=3, choices=range(1,6))
    p.add_argument('--repeats', type=int, default=5, choices=range(1,11))
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    require(not args.output.exists(), 'Output already exists; choose a fresh filename')
    groups, cutoff, checksum = dataset()
    load_dotenv(ROOT / '.env')
    port = int(os.getenv('WIKITIME_DB_PORT', '3307'))
    require(port == 3307, 'Use the isolated research schema on port 3307')
    conn = pymysql.connect(host='127.0.0.1', port=port, user='wikitime_loader',
                           password=os.environ['WIKITIME_DB_PASSWORD'], database=DATABASE,
                           charset='utf8mb4', autocommit=False, connect_timeout=8)
    try:
        with conn.cursor() as cur:
            cur.execute("SET time_zone='+00:00'")
            cur.execute('SELECT DATABASE(), VERSION(), @@SESSION.system_versioning_asof, '
                        '@@secure_timestamp, @@innodb_buffer_pool_size')
            database, version, mode, secure, pool = cur.fetchone()
            require(database == DATABASE and str(mode).upper() == 'DEFAULT', 'Wrong session state')
            conn.commit()
        rng = random.Random(SEED)
        results = [run_trial(conn, groups, cutoff, i, args.repeats, rng)
                   for i in range(1, args.trials+1)]
    finally:
        conn.close()
    report = {'utc': datetime.now(timezone.utc), 'database': DATABASE, 'port': port,
              'server_version': version, 'secure_timestamp': secure, 'buffer_pool_bytes': pool,
              'platform': platform.platform(), 'python': platform.python_version(),
              'snapshot_sha256': checksum, 'source_cutoff_utc': cutoff, 'source_revisions': 72,
              'source_articles': 6, 'repeats': args.repeats, 'seed': SEED,
              'notes': ['Replay uses measured import-time mappings, not historical edit-time AS OF.',
                        'Direct and bitemporal use original timestamps inside snapshot coverage.',
                        'Replay commits per revision; direct and bitemporal commit per article.',
                        'Storage is engine data/index estimate, not file size.'], 'trials': results}
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2, default=str)
        f.write('\n')
    print(f'PASS: all comparisons verified; scratch tables removed; evidence: {args.output}')


if __name__ == '__main__':
    main()
