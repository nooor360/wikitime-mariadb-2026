#!/usr/bin/env python3
"""Compare yearly system-time partitions using public revision metadata only.

Uses uniquely named scratch tables in the existing isolated research schema.
Does not write to the WikiTime application schema or change global settings.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import statistics
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
DATABASE = 'wikitimeportionresearch'
TITLES = ('MariaDB', 'Herman Hollerith', 'Relational database', 'SQL', 'IBM', 'Bremen')
MODELS = ('direct_plain', 'direct_yearly', 'replay_yearly')
CUTOFF = '2026-11-30T00:00:00Z'


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def utc(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(
        timezone.utc).replace(tzinfo=None)


def dataset(path, limit):
    raw = path.read_bytes()
    obj = json.loads(gzip.decompress(raw))
    require(obj['source'] == 'https://en.wikipedia.org/w/api.php', 'Unexpected source')
    require(obj['cutoff_exclusive'] == CUTOFF, 'Unexpected cutoff')
    require(set(obj['articles']) == set(TITLES), 'Unexpected titles')
    groups, seen, pages, info = [], set(), set(), {}
    for title in TITLES:
        a = obj['articles'][title]
        require(a['status'] == 'complete' and not a['continuation'], title + ': incomplete')
        page = a['pageid']
        require(type(page) is int and page > 0 and page not in pages, 'Invalid page ID')
        pages.add(page)
        revs = a['revisions']
        require(bool(revs), title + ': empty')
        starts = [utc(r['timestamp']) for r in revs]
        require(all(x < y for x, y in zip(starts, starts[1:] + [utc(CUTOFF)])),
                title + ': nonpositive period')
        group = []
        for r, start in zip(revs, starts):
            rid, parent, size = r['revid'], r['parentid'], r['size']
            require(type(rid) is int and rid > 0 and rid not in seen, 'Invalid/duplicate revision ID')
            require(type(parent) is int and parent >= 0 and type(size) is int and size >= 0,
                    'Invalid parent or size')
            seen.add(rid)
            group.append((page, rid, parent, start, size))
        gaps = sum(b[2] != a[1] for a, b in zip(group, group[1:]))
        info[title] = {'pageid': page, 'count': len(group), 'first': starts[0],
                       'last': starts[-1], 'parent_chain_discontinuities': gaps}
        groups.append(group[:limit] if limit else group)
    return groups, {'sha256': hashlib.sha256(raw).hexdigest(), 'cutoff_exclusive': CUTOFF,
                    'source_count': len(seen), 'articles': info,
                    'used_count': sum(map(len, groups)), 'limit_per_article': limit,
                    'used_source_years': dict(sorted(Counter(r[3].year for g in groups for r in g).items()))}


def stats(samples):
    return {'median_ms': statistics.median(samples),
            'p95_ms': sorted(samples)[math.ceil(.95 * len(samples)) - 1],
            'samples_ms': samples}


def table_nodes(obj, table):
    """Find the real table access nodes, even under a filesort."""
    found = []
    if isinstance(obj, dict):
        if obj.get('table_name') == table and 'access_type' in obj:
            found.append(obj)
        for value in obj.values():
            found.extend(table_nodes(value, table))
    elif isinstance(obj, list):
        for value in obj:
            found.extend(table_nodes(value, table))
    return found


def runtime_access(plan, table):
    nodes = table_nodes(plan, table)
    require(len(nodes) == 1, 'Expected one table access in runtime plan')
    node = nodes[0]
    loops, rows = node.get('r_loops'), node.get('r_rows')
    require(isinstance(loops, (int, float)) and loops > 0,
            'Missing actual loop count')
    require(isinstance(rows, (int, float)) and rows >= 0,
            'Missing actual rows read')
    index_rows = node.get('r_index_rows')
    require(index_rows is None or
            (isinstance(index_rows, (int, float)) and index_rows >= 0),
            'Invalid actual index tuple count')
    return {
        'estimated_rows_per_loop': node.get('rows'),
        'actual_loops': loops,
        'actual_rows_per_loop': rows,
        'actual_rows_read': rows * loops,
        'actual_index_rows_per_loop': index_rows,
        'actual_index_rows_enumerated': (None if index_rows is None
                                         else index_rows * loops),
        'actual_filtered_pct': node.get('r_filtered'),
        'access_type': node['access_type'],
        'key': node.get('key'),
        'partitions': node.get('partitions'),
        'engine_stats': node.get('r_engine_stats'),
    }


def trial(conn, groups, order, repeats, runtime_plans=False):
    created = []
    metrics = {}
    token = uuid4().hex[:16]
    source = sorted(r for g in groups for r in g)
    latest = sorted(g[-1] for g in groups)
    total = len(source)
    with conn.cursor() as cur:
        def q(sql, params=()):
            cur.execute(sql, params)
            return cur.fetchall()

        def timed(sql, params, expected):
            require(q(sql, params) == expected, 'Warmup result mismatch')
            samples = []
            for _ in range(repeats):
                t = time.perf_counter_ns()
                actual = q(sql, params)
                samples.append((time.perf_counter_ns()-t)/1e6)
                require(actual == expected, 'Timed query result mismatch')
            return stats(samples)

        def capture_runtime(sql, params, table, metadata, expected):
            # SELECT only. Runtime instrumentation is separate from timed reads.
            require(sql.startswith('SELECT '), 'Only SELECT may be analyzed')
            require(q(sql, params) == expected, 'Runtime query result mismatch')
            rows = q('ANALYZE FORMAT=JSON ' + sql, params)
            require(len(rows) == 1 and len(rows[0]) == 1, 'Invalid ANALYZE result')
            plan = json.loads(rows[0][0])
            access = runtime_access(plan, table)
            partitions = q('EXPLAIN PARTITIONS ' + sql, params)
            keys = [c[0] for c in cur.description]
            return {**metadata, 'sql': sql, 'parameters': params,
                    'verified_result_rows': len(expected), 'access': access,
                    'analyze_json': plan,
                    'explain_partitions': [dict(zip(keys, row)) for row in partitions]}

        try:
            probe = 'wt_year_' + token + '_sentinel'
            q(f'CREATE TABLE `{probe}` (id INT PRIMARY KEY) ENGINE=InnoDB WITH SYSTEM VERSIONING')
            created.append(probe)
            q(f'INSERT INTO `{probe}` (id) VALUES (1)')
            conn.commit()
            sentinel = q(f'SELECT ROW_END FROM `{probe}`')[0][0]
            conn.commit()
            for model in order:
                table = 'wt_year_' + token + '_' + model
                ddl = (f'CREATE TABLE `{table}` (article_id BIGINT NOT NULL, '
                       'revision_id BIGINT NOT NULL, parent_id BIGINT NOT NULL, '
                       'source_time DATETIME(6) NOT NULL, content_bytes BIGINT NOT NULL, '
                       'PRIMARY KEY(article_id)) ENGINE=InnoDB WITH SYSTEM VERSIONING')
                if model != 'direct_plain':
                    ddl += (" PARTITION BY SYSTEM_TIME INTERVAL 1 YEAR "
                            "STARTS '2001-01-01 00:00:00' AUTO PARTITIONS 28")
                q(ddl)
                created.append(table)
                cols = 'article_id,revision_id,parent_id,source_time,content_bytes'
                started = time.perf_counter_ns()
                if model.startswith('direct'):
                    q('SET SESSION system_versioning_insert_history=1')
                    for g in groups:
                        values = [(*r, r[3], g[i+1][3] if i+1 < len(g) else sentinel)
                                  for i, r in enumerate(g)]
                        cur.executemany(f'INSERT INTO `{table}` ({cols},ROW_START,ROW_END) '
                                        'VALUES (%s,%s,%s,%s,%s,%s,%s)', values)
                        conn.commit()
                    q('SET SESSION system_versioning_insert_history=0')
                else:
                    for g in groups:
                        q(f'INSERT INTO `{table}` ({cols}) VALUES (%s,%s,%s,%s,%s)', g[0])
                        conn.commit()
                        for r in g[1:]:
                            q(f'UPDATE `{table}` SET revision_id=%s,parent_id=%s,source_time=%s,'
                              'content_bytes=%s WHERE article_id=%s', (*r[1:], r[0]))
                            conn.commit()
                elapsed = (time.perf_counter_ns()-started)/1e6
                rows = q(f'SELECT {cols},ROW_START,ROW_END FROM `{table}` FOR SYSTEM_TIME ALL')
                require(sorted(r[:5] for r in rows) == source, model + ': source metadata mismatch')
                require(sorted(q(f'SELECT {cols} FROM `{table}`')) == latest,
                        model + ': current metadata mismatch')
                by_id = {r[1]: r for r in rows}
                require(len(by_id) == total, 'Duplicate stored revision')
                for g in groups:
                    for i, r in enumerate(g):
                        a = by_id[r[1]]
                        require(a[5] < a[6], model + ': nonpositive system interval')
                        require(a[6] == (by_id[g[i+1][1]][5] if i+1 < len(g) else sentinel),
                                model + ': broken system interval chain')
                        if model.startswith('direct'):
                            require(a[5] == r[3], model + ': timestamp mismatch')
                end_years = Counter(r[6].year for r in rows if r[6] != sentinel)
                partition_info = []
                q(f'ANALYZE TABLE `{table}`')
                part_meta = q('SELECT PARTITION_NAME,PARTITION_DESCRIPTION,DATA_LENGTH,INDEX_LENGTH '
                              'FROM information_schema.PARTITIONS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s '
                              'ORDER BY PARTITION_ORDINAL_POSITION', (DATABASE, table))
                for name, description, data, index in part_meta:
                    if name is None:
                        continue
                    require(re.fullmatch(r'[A-Za-z0-9_]+', name) is not None, 'Invalid partition name')
                    detail = q(f'SELECT ROW_END,COUNT(*) FROM `{table}` PARTITION (`{name}`) '
                               'GROUP BY ROW_END')
                    history = Counter()
                    current = 0
                    for end, count in detail:
                        if end == sentinel:
                            current += count
                        else:
                            history[end.year] += count
                    partition_info.append({'name': name, 'description': description,
                                           'exact_current': current, 'exact_history': sum(history.values()),
                                           'history_end_years': dict(sorted(history.items())),
                                           'data_bytes_estimate': int(data), 'index_bytes_estimate': int(index)})
                if partition_info:
                    counts = Counter()
                    for p in partition_info:
                        counts.update(p['history_end_years'])
                    require(counts == end_years, model + ': partition counts mismatch')
                    require(sum(p['exact_current'] for p in partition_info) == len(groups),
                            model + ': current partition count mismatch')
                current_sql = f'SELECT {cols} FROM `{table}` ORDER BY article_id'
                current = timed(current_sql, (), tuple(latest))
                explain = q('EXPLAIN ' + current_sql)
                plan_columns = [c[0] for c in cur.description]
                current_plan = [dict(zip(plan_columns, r)) for r in explain]
                historical_samples = []
                historical_plans = []
                runtime_queries = []
                for g in groups:
                    # Equivalent logical lookups: replay uses measured import-time mapping.
                    for i in sorted({0, len(g)//4, len(g)//2, 3*len(g)//4, len(g)-1}):
                        r = g[i]
                        when = by_id[r[1]][5]
                        sql = (f'SELECT revision_id FROM `{table}` FOR SYSTEM_TIME AS OF TIMESTAMP %s '
                               'WHERE article_id=%s')
                        params = (when, r[0])
                        values = timed(sql, params, ((r[1],),))
                        historical_samples.extend(values['samples_ms'])
                        plan = q('EXPLAIN ' + sql, params)
                        keys = [c[0] for c in cur.description]
                        historical_plans.append({'revision_id': r[1], 'as_of': when,
                                                 'plan': [dict(zip(keys, row)) for row in plan]})
                        if runtime_plans:
                            runtime_queries.append((sql, params, {
                                'query': 'as_of_lookup', 'article_id': r[0],
                                'revision_id': r[1], 'source_time': r[3],
                                'as_of': when}, ((r[1],),)))
                        if model == 'replay_yearly':
                            require(not q(sql, (r[3], r[0])), 'Replay unexpectedly covers source time')
                metrics[model] = {'ddl': ddl, 'import_ms': elapsed, 'current': len(groups),
                                  'all': total, 'history': total-len(groups),
                                  'history_end_years': dict(sorted(end_years.items())),
                                  'partitions': partition_info, 'current_query': current,
                                  'current_explain': current_plan,
                                  'historical_lookup': stats(historical_samples),
                                  'historical_explains': historical_plans,
                                  'allocation_estimate_bytes': sum(int(r[2])+int(r[3]) for r in part_meta)}
                if runtime_plans:
                    captured = [capture_runtime(current_sql, (), table,
                                                {'query': 'current_scan'}, tuple(latest))]
                    for sql, params, metadata, expected in runtime_queries:
                        captured.append(capture_runtime(sql, params, table, metadata, expected))
                    metrics[model]['runtime_plans'] = captured
                    actual = captured[0]['access']['actual_rows_read']
                    history_rows = [r['access']['actual_rows_read'] for r in captured[1:]]
                    print(f'{model}: {len(captured)} actual plans; '
                          f'current rows read {actual:g}; '
                          f'AS OF rows read {min(history_rows):g}–{max(history_rows):g}',
                          flush=True)
                conn.commit()
                print(f'{model}: {total:,} total / {len(groups)} current; '
                      f'{len(partition_info)} partitions; {len(end_years)} history-end years; '
                      f'import {elapsed:.1f} ms; current {current["median_ms"]:.3f} ms', flush=True)
            return metrics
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
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--limit-per-article', type=int, default=0, help='0 uses all available records')
    p.add_argument('--trials', type=int, choices=range(1, 6), default=3)
    p.add_argument('--repeats', type=int, choices=range(1, 51), default=10)
    p.add_argument('--validate-only', action='store_true')
    p.add_argument('--runtime-plans', action='store_true',
                   help='Capture actual ANALYZE JSON and partition plans after timing')
    args = p.parse_args()
    require(args.limit_per_article >= 0, 'Invalid limit')
    groups, metadata = dataset(args.input, args.limit_per_article)
    print(f'PASS: {metadata["source_count"]:,} source revisions validated; '
          f'{metadata["used_count"]:,} selected', flush=True)
    if args.validate_only:
        return
    require(not args.output.exists(), 'Choose a new output filename')
    import pymysql
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    port = int(os.getenv('WIKITIME_DB_PORT', '3307'))
    require(port == 3307, 'Use port 3307 and isolated research schema')
    conn = pymysql.connect(host='127.0.0.1', port=port, user='wikitime_loader',
                           password=os.environ['WIKITIME_DB_PASSWORD'], database=DATABASE,
                           charset='utf8mb4', autocommit=False, connect_timeout=8)
    try:
        with conn.cursor() as cur:
            cur.execute("SET time_zone='+00:00'")
            cur.execute('SELECT DATABASE(), VERSION(), @@SESSION.system_versioning_asof, '
                        '@@secure_timestamp, @@innodb_buffer_pool_size')
            db, version, mode, secure, pool = cur.fetchone()
            require(db == DATABASE and str(mode).upper() == 'DEFAULT', 'Wrong session state')
            conn.commit()
        rng = random.Random(20261205)
        runs = []
        for i in range(args.trials):
            order = list(MODELS)
            rng.shuffle(order)
            print(f'Trial {i+1}: {", ".join(order)}', flush=True)
            runs.append({'trial': i+1, 'order': order,
                         'models': trial(conn, groups, order, args.repeats, args.runtime_plans)})
    finally:
        conn.close()
    result = {'utc': datetime.now(timezone.utc), 'database': DATABASE, 'port': port,
              'server_version': version, 'secure_timestamp': secure, 'buffer_pool_bytes': pool,
              'platform': platform.platform(), 'python': platform.python_version(),
              'dataset': metadata, 'repeats': args.repeats, 'trials': runs,
              'notes': ['Metadata only, not revision text.', 'History years describe ROW_END, not edit year.',
                        'Replay commits per revision; direct insertion commits per article.',
                        'Replay historical lookups use measured import-time mapping; direct uses original dates.',
                        'Storage is engine metadata estimate, not exact disk size.']}
    if args.runtime_plans:
        result['runtime_plan_protocol'] = {
            'instrumented_select_only': True,
            'rows_read': 'r_rows * r_loops (after index checks)',
            'index_tuples': 'r_index_rows * r_loops when provided; null otherwise',
            'timing_scope': 'Plans collected after timed reads in each build; '
                            'not a controlled timing replication of the earlier experiment.',
            'partition_scope': 'EXPLAIN PARTITIONS shows optimizer selection; '
                               'not a physical I/O counter.',
        }
        expected = sum(len({0, len(g)//4, len(g)//2, 3*len(g)//4, len(g)-1})
                       for g in groups) + 1
        require(all(len(m['runtime_plans']) == expected for run in runs
                    for m in run['models'].values()), 'Incomplete runtime evidence')
        print(f'PASS: {expected * len(runs) * len(MODELS)} runtime plans captured.', flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, default=str)
        f.write('\n')
    print(f'PASS: All comparisons verified; scratch tables removed; evidence: {args.output}')


if __name__ == '__main__':
    main()
