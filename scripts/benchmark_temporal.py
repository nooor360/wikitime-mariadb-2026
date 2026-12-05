"""Controlled system-time benchmark. Only uniquely named scratch tables are used."""
import argparse
import json
import math
import os
import platform
import random
import statistics
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pymysql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ('ordinary', 'versioned', 'partitioned')
PAYLOAD_BYTES = 256


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def query(cursor, sql, params=()):
    cursor.execute(sql, params)
    return cursor.fetchall()


def measure(cursor, sql, params=()):
    start = time.perf_counter_ns()
    result = query(cursor, sql, params)
    return result, (time.perf_counter_ns() - start) / 1e6


def summary(samples):
    ordered = sorted(samples)
    return {'median_ms': statistics.median(ordered),
            'min_ms': ordered[0], 'max_ms': ordered[-1],
            'p95_ms': ordered[math.ceil(0.95 * len(ordered)) - 1],
            'samples_ms': samples}


def run_trial(connection, args, trial, rng):
    names = {config: 'wt_bench_' + uuid.uuid4().hex[:16] + '_' + config
             for config in CONFIGS}
    created = []
    write_ms = {config: [] for config in CONFIGS}
    insert_ms = {}
    viewpoints = {}
    rows = [(i, 0, f'{i:012d}'.ljust(PAYLOAD_BYTES, 'x'))
            for i in range(1, args.rows + 1)]
    order = list(CONFIGS)
    rng.shuffle(order)
    with connection.cursor() as cur:
        try:
            for config in order:
                table = names[config]
                ddl = (f'CREATE TABLE `{table}` ('
                       'id INT NOT NULL PRIMARY KEY, score INT NOT NULL, '
                       'payload VARCHAR(256) CHARACTER SET ascii NOT NULL'
                       ') ENGINE=InnoDB')
                if config != 'ordinary':
                    ddl += ' WITH SYSTEM VERSIONING'
                if config == 'partitioned':
                    ddl += (' PARTITION BY SYSTEM_TIME ('
                            'PARTITION p_history HISTORY, '
                            'PARTITION p_current CURRENT)')
                cur.execute(ddl)
                created.append(table)
                start = time.perf_counter_ns()
                cur.executemany(f'INSERT INTO `{table}` (id,score,payload) '
                                'VALUES (%s,%s,%s)', rows)
                connection.commit()
                insert_ms[config] = (time.perf_counter_ns() - start) / 1e6
                if config != 'ordinary':
                    viewpoints[config] = query(cur, 'SELECT UTC_TIMESTAMP(6)')[0][0]

            # Each update is committed separately and modifies every row.
            # Rotate the configuration order to reduce systematic order bias.
            for round_number in range(1, args.rounds + 1):
                rng.shuffle(order)
                for config in order:
                    start = time.perf_counter_ns()
                    affected = cur.execute(f'UPDATE `{names[config]}` '
                                           'SET score = score + 1')
                    connection.commit()
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    require(affected == args.rows, 'Unexpected update row count')
                    write_ms[config].append(elapsed)
                print(f'Trial {trial}: update {round_number}/{args.rounds}', flush=True)

            aggregate = 'COUNT(*), SUM(score), SUM(LENGTH(payload))'
            n, r = args.rows, args.rounds
            current_expected = (n, n*r, n*PAYLOAD_BYTES)
            history_expected = (n*(r+1), n*r*(r+1)//2, n*(r+1)*PAYLOAD_BYTES)
            asof_expected = (n, 0, n*PAYLOAD_BYTES)
            point_id = n//2 or 1
            point_expected = ((point_id, r),)
            history_point_expected = tuple((point_id, i) for i in range(r+1))
            cases = {}
            exact_counts, storage, ddl_used = {}, {}, {}
            for config in CONFIGS:
                table = f'`{names[config]}`'
                ddl_used[config] = query(cur, f'SHOW CREATE TABLE {table}')[0][1]
                current = query(cur, f'SELECT {aggregate} FROM {table}')[0]
                require(current == current_expected, f'{config}: current data mismatch')
                counts = {'current': int(current[0])}
                cases[config, 'current_scan'] = (f'SELECT SQL_NO_CACHE {aggregate} FROM {table}', (), (current_expected,))
                cases[config, 'current_point'] = (f'SELECT SQL_NO_CACHE id, score FROM {table} WHERE id = %s', (point_id,), point_expected)
                if config != 'ordinary':
                    history = query(cur, f'SELECT {aggregate} FROM {table} FOR SYSTEM_TIME ALL')[0]
                    require(history == history_expected, f'{config}: history mismatch')
                    # Confirm every generation has exactly the expected number of rows.
                    generations = query(cur, f'SELECT score, COUNT(*) FROM {table} FOR SYSTEM_TIME ALL GROUP BY score ORDER BY score')
                    require(generations == tuple((i, n) for i in range(r+1)), f'{config}: generation counts mismatch')
                    counts.update(all_versions=int(history[0]), historical=int(history[0]-current[0]))
                    cases[config, 'history_scan'] = (f'SELECT SQL_NO_CACHE {aggregate} FROM {table} FOR SYSTEM_TIME ALL', (), (history_expected,))
                    cases[config, 'history_point'] = (f'SELECT SQL_NO_CACHE id, score FROM {table} FOR SYSTEM_TIME ALL WHERE id = %s ORDER BY score', (point_id,), history_point_expected)
                    cases[config, 'initial_asof_scan'] = (f'SELECT SQL_NO_CACHE {aggregate} FROM {table} FOR SYSTEM_TIME AS OF TIMESTAMP %s', (viewpoints[config],), (asof_expected,))
                exact_counts[config] = counts
                # Statistics describe allocated pages, not exact logical bytes.
                query(cur, f'ANALYZE TABLE {table}')
                storage[config] = query(cur, 'SELECT PARTITION_NAME, TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH FROM information_schema.PARTITIONS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s ORDER BY PARTITION_ORDINAL_POSITION', (names[config],))

            plans, samples = {}, {key: [] for key in cases}
            keys = list(cases)
            for key, (sql, params, expected) in cases.items():
                require(query(cur, sql, params) == expected, f'{key}: query result mismatch')
                cur.execute('EXPLAIN PARTITIONS ' + sql, params)
                columns = [d[0] for d in cur.description]
                plans['/'.join(key)] = [dict(zip(columns, row)) for row in cur.fetchall()]

            current_plan = plans['partitioned/current_scan']
            history_plan = plans['partitioned/history_scan']
            require(len(current_plan) == 1 and current_plan[0]['partitions'] == 'p_current', 'Current scan did not prune history')
            require(len(history_plan) == 1 and set(history_plan[0]['partitions'].split(',')) == {'p_current', 'p_history'}, 'History scan did not access both partitions')

            # Interleaved warmups and measurements; includes client round trip.
            for iteration in range(args.warmups + args.repeats):
                rng.shuffle(keys)
                for key in keys:
                    sql, params, expected = cases[key]
                    result, ms = measure(cur, sql, params)
                    require(result == expected, f'{key}: result changed during measurement')
                    if iteration >= args.warmups:
                        samples[key].append(ms)

            return {'trial': trial, 'tables': names, 'ddl': ddl_used,
                    'exact_counts': exact_counts, 'storage_estimates': storage,
                    'initial_insert_ms': insert_ms,
                    'committed_update_ms': {k: summary(v) for k,v in write_ms.items() if v},
                    'initial_system_viewpoints_utc': viewpoints,
                    'query_ms': {'/'.join(k): summary(v) for k,v in samples.items()},
                    'explain_partitions': plans, 'checks': 'PASS'}
        finally:
            connection.rollback()
            for name in reversed(created):
                # Drop only tables this process successfully created, never pre-existing tables.
                cur.execute(f'DROP TABLE `{name}`')
            connection.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=10000)
    parser.add_argument('--rounds', type=int, default=10)
    parser.add_argument('--trials', type=int, default=3)
    parser.add_argument('--repeats', type=int, default=20)
    parser.add_argument('--warmups', type=int, default=3)
    args = parser.parse_args()
    if not (1 <= args.rows <= 100000 and 0 <= args.rounds <= 30
            and 1 <= args.trials <= 10 and 1 <= args.repeats <= 100
            and 0 <= args.warmups <= 20 and args.rows*(args.rounds+1) <= 500000):
        parser.error('Invalid or excessively large benchmark parameters')
    load_dotenv(ROOT / '.env')
    port = int(os.getenv('WIKITIME_DB_PORT', '3307'))
    conn = pymysql.connect(host='127.0.0.1', port=port,
                           user='wikitime_loader', password=os.environ['WIKITIME_DB_PASSWORD'],
                           database='wikitime', charset='utf8mb4', autocommit=False,
                           connect_timeout=8)
    try:
        with conn.cursor() as cur:
            cur.execute("SET time_zone = '+00:00'")
            asof_mode = query(
                cur, "SELECT @@SESSION.system_versioning_asof"
            )[0][0]
            print(f"Session system_versioning_asof: {asof_mode}")
            require(
                str(asof_mode).upper() == "DEFAULT",
                "Benchmark requires default system-time visibility"
            )
            version, buffer_pool = query(cur, 'SELECT VERSION(), @@innodb_buffer_pool_size')[0]
            # Core source counts are checked before and after the benchmark.
            source_sql = 'SELECT (SELECT COUNT(*) FROM wiki_articles), (SELECT COUNT(*) FROM wiki_revisions)'
            before = query(cur, source_sql)[0]
            require(before == (6, 72), 'Expected pinned WikiTime dataset not found')
            conn.commit()
        rng = random.Random(20261203)
        results = [run_trial(conn, args, i, rng) for i in range(1, args.trials+1)]
        with conn.cursor() as cur:
            after = query(cur, source_sql)[0]
            require(after == before, 'Source counts changed')
        print('\nAll benchmark assertions passed.')
        print(f'MariaDB {version}; port {port}; source counts {after}')
        for trial in results:
            print(f"\nTrial {trial['trial']} — exact counts: {trial['exact_counts']}")
            if trial['committed_update_ms']:
                print('Committed update median (ms):')
                for config, value in trial['committed_update_ms'].items():
                    print(f"  {config:12s} {value['median_ms']:.3f}")
            else:
                print('Committed update timings: not applicable (zero rounds)')
            print('Query median / p95 (ms):')
            for key, value in trial['query_ms'].items():
                print(f"  {key:32s} {value['median_ms']:.3f} / {value['p95_ms']:.3f}")
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        path = ROOT / 'results' / f'temporal_benchmark_{stamp}_{uuid.uuid4().hex[:6]}.json'
        path.parent.mkdir(exist_ok=True)
        report = {'utc': stamp, 'server_version': version,
                  'innodb_buffer_pool_bytes': buffer_pool, 'client_platform': platform.platform(),
                  'python': platform.python_version(), 'database_port': port,
                  'parameters': vars(args), 'payload_bytes': PAYLOAD_BYTES,
                  'random_seed': 20261203, 'source_counts_before': before,
                  'source_counts_after': after, 'trials': results}
        path.write_text(json.dumps(report, indent=2, default=str)+'\n', encoding='utf-8')
        print(f'Raw results: {path.relative_to(ROOT)}')
    finally:
        conn.close()


if __name__ == '__main__':
    main()
