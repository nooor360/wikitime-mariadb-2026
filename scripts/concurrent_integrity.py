"""Compare concurrent application-time integrity using two InnoDB sessions.

Only uniquely named synthetic tables in wikitimeportionresearch are written.
A bounded lock wait deliberately keeps the first transaction open while the
second attempts a write. No global settings or application tables are changed.
"""
import argparse
import json
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pymysql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DATABASE = 'wikitimeportionresearch'
A = ('2020-01-01', '2020-04-01')
B = ('2020-03-01', '2020-06-01')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def q(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def check_overlap(conn, table, key, period):
    return q(conn, f'SELECT COUNT(*) FROM `{table}` WHERE article_id=%s '
             'AND valid_from < %s AND valid_to > %s',
             (key, period[1], period[0]))[0][0]


def insert(conn, table, key, period):
    q(conn, f'INSERT INTO `{table}` (article_id,valid_from,valid_to) '
      'VALUES (%s,%s,%s)', (key, *period))


def guard(conn, table, key):
    rows = q(conn, f'SELECT article_id FROM `{table}` '
             'WHERE article_id=%s FOR UPDATE', (key,))
    require(rows == ((key,),), 'Missing pre-existing logical-key lock row')


def read_rows(conn, table, key):
    return [[str(s), str(e)] for s, e in q(
        conn, f'SELECT valid_from,valid_to FROM `{table}` '
        'WHERE article_id=%s ORDER BY valid_from,valid_to', (key,))]


def overlap_pairs(conn, table, key):
    return q(conn, f'SELECT COUNT(*) FROM `{table}` a JOIN `{table}` b '
             'ON a.article_id=b.article_id AND a.id<b.id '
             'AND a.valid_from<b.valid_to AND b.valid_from<a.valid_to '
             'WHERE a.article_id=%s', (key,))[0][0]


def write_attempt(conn, table, locks, mode, key, period):
    """One transaction; rollback on rejection or SQL error, commit on success."""
    started = time.monotonic()
    stage = 'begin'
    result = {}
    try:
        conn.begin()
        if mode == 'key_lock':
            stage = 'logical_key_lock'
            guard(conn, locks, key)
            stage = 'overlap_check'
            if check_overlap(conn, table, key, period):
                conn.rollback()
                return {'outcome': 'application_rejected', 'stage': stage,
                        'elapsed_ms': (time.monotonic()-started)*1000}
        stage = 'insert'
        insert(conn, table, key, period)
        stage = 'commit'
        conn.commit()
        result = {'outcome': 'committed', 'stage': stage}
    except pymysql.MySQLError as exc:
        conn.rollback()
        if exc.args[0] not in (1062, 1205, 1213, 1020):
            raise
        result = {'outcome': 'sql_rejected', 'stage': stage,
                  'code': exc.args[0], 'message': str(exc.args[1])}
    finally:
        conn.rollback()
    result['elapsed_ms'] = (time.monotonic()-started)*1000
    return result


def unguarded_race(a, b, table, key):
    # Both transactions validate before either writes. Each uses its stale
    # validation result; a fresh check would see A after A commits.
    a.begin()
    b.begin()
    seen_a = check_overlap(a, table, key, A)
    seen_b = check_overlap(b, table, key, B)
    require(seen_a == seen_b == 0, 'Expected empty key')
    insert(a, table, key, A)
    a.commit()
    insert(b, table, key, B)
    b.commit()
    rows = read_rows(a, table, key)
    pairs = overlap_pairs(a, table, key)
    a.rollback()
    require(rows == [list(A), list(B)] and pairs == 1,
            'Unexpected unguarded race outcome')
    return {'mode': 'preflight_only', 'article_id': key,
            'preflight_counts': [seen_a, seen_b], 'rows': rows,
            'overlap_pairs': pairs}


def protected_case(a, b, table, locks, mode, key, action):
    a.begin()
    if mode == 'key_lock':
        guard(a, locks, key)
        require(check_overlap(a, table, key, A) == 0, 'Key not empty')
    insert(a, table, key, A)
    # B is a separate connection. A remains uncommitted for the entire
    # first attempt, which is bounded by the session lock-wait timeout.
    first = write_attempt(b, table, locks, mode, key, B)
    if action == 'commit':
        a.commit()
    else:
        a.rollback()
    retry = None
    if first['outcome'] != 'committed':
        retry = write_attempt(b, table, locks, mode, key, B)
    rows = read_rows(a, table, key)
    pairs = overlap_pairs(a, table, key)
    a.rollback()
    expected = A if action == 'commit' else B
    require(rows == [list(expected)] and pairs == 0,
            f'{mode}/{action}: unexpected persisted intervals {rows}; '
            f'first={first}; retry={retry}')
    if action == 'commit':
        require(first['outcome'] != 'committed' and retry is not None,
                'Conflicting writer committed before first transaction ended')
        if mode == 'native':
            require(retry.get('code') == 1062, 'Expected native duplicate-key rejection')
        else:
            require(retry['outcome'] == 'application_rejected', 'Expected locked recheck rejection')
    else:
        require((retry or first)['outcome'] == 'committed', 'Expected writer after rollback')
    # Sequential positive controls: adjoining interval and overlapping dates
    # for a different logical key, using the same protection path.
    adj = (expected[1], '2020-07-01')
    other = key + 10000
    adjoining = write_attempt(b, table, locks, mode, key, adj)
    separate = write_attempt(b, table, locks, mode, other, B)
    require(adjoining['outcome'] == separate['outcome'] == 'committed',
            'Positive control was rejected')
    final = read_rows(a, table, key)
    other_rows = read_rows(a, table, other)
    require(final == [list(expected), list(adj)] and other_rows == [list(B)]
            and overlap_pairs(a, table, key) == 0, 'Positive controls changed integrity')
    a.rollback()
    return {'mode': mode, 'article_id': key, 'writer_a': action,
            'writer_b_while_a_open': first, 'writer_b_retry': retry,
            'rows_before_controls': rows, 'overlap_pairs': pairs,
            'adjacent_control': adjoining, 'different_key_control': separate,
            'final_rows': final, 'different_key_rows': other_rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trials', type=int, choices=range(1, 6), default=3)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'Choose a new evidence filename')
    load_dotenv(ROOT / '.env')
    port = int(os.getenv('WIKITIME_DB_PORT', '3307'))
    require(port == 3307, 'Use the existing research schema on port 3307')
    opts = dict(host='127.0.0.1', port=port, user='wikitime_loader',
                password=os.environ['WIKITIME_DB_PASSWORD'], database=DATABASE,
                charset='utf8mb4', autocommit=False, connect_timeout=8,
                read_timeout=15, write_timeout=15)
    prefix = 'wt_concurrent_' + uuid4().hex[:16]
    plain, native, locks = (prefix + s for s in ('_plain', '_native', '_keys'))
    created = []
    a = pymysql.connect(**opts)
    b = None
    evidence = {'synthetic': True, 'trials': args.trials, 'port': port,
                'python': platform.python_version(), 'cases': [],
                'period_a': A, 'period_b': B,
                'protocol': 'READ COMMITTED; A held open during bounded B attempt; '
                            'B rolls back failures and retries in a fresh transaction; '
                            'positive controls are sequential, not a throughput test.'}
    try:
        b = pymysql.connect(**opts)
        for conn in (a, b):
            q(conn, "SET SESSION time_zone='+00:00'")
            q(conn, 'SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED')
            q(conn, 'SET SESSION innodb_lock_wait_timeout=2')
            q(conn, 'SET SESSION lock_wait_timeout=5')
            conn.commit()
        sessions = [q(c, 'SELECT CONNECTION_ID(), DATABASE(), VERSION(), '
                      '@@tx_isolation, @@innodb_lock_wait_timeout, '
                      '@@session.system_versioning_asof')[0] for c in (a, b)]
        require(sessions[0][0] != sessions[1][0], 'Need two independent sessions')
        require(all(s[1] == DATABASE and s[3] == 'READ-COMMITTED' and s[4] == 2
                    and str(s[5]).upper() == 'DEFAULT' for s in sessions),
                f'Unexpected session settings: {sessions}')
        evidence['sessions'] = sessions
        a.commit()
        b.commit()
        base = ('id INT NOT NULL AUTO_INCREMENT PRIMARY KEY, '
                'article_id INT NOT NULL, valid_from DATE NOT NULL, '
                'valid_to DATE NOT NULL, PERIOD FOR validity(valid_from,valid_to)')
        q(a, f'CREATE TABLE `{plain}` ({base}, KEY article_idx(article_id)) ENGINE=InnoDB')
        created.append(plain)
        q(a, f'CREATE TABLE `{native}` ({base}, UNIQUE KEY no_overlap '
          '(article_id, validity WITHOUT OVERLAPS)) ENGINE=InnoDB')
        created.append(native)
        q(a, f'CREATE TABLE `{locks}` (article_id INT PRIMARY KEY) ENGINE=InnoDB')
        created.append(locks)
        for n in range(1, args.trials + 1):
            for k in (n*10+3, n*10+4):
                for key in (k, k+10000):
                    q(a, f'INSERT INTO `{locks}` VALUES (%s)', (key,))
        a.commit()
        evidence['ddl'] = {name: q(a, f'SHOW CREATE TABLE `{table}`')[0][1]
                           for name, table in [('plain', plain), ('native', native), ('locks', locks)]}
        a.commit()
        for n in range(1, args.trials + 1):
            result = unguarded_race(a, b, plain, n*10)
            evidence['cases'].append(dict(trial=n, **result))
            print(f'Trial {n}: preflight-only: both committed, overlap pairs=1')
            for i, (mode, action) in enumerate((('native', 'commit'), ('native', 'rollback'),
                                               ('key_lock', 'commit'), ('key_lock', 'rollback')), 1):
                result = protected_case(a, b, native if mode == 'native' else plain,
                                        locks, mode, n*10+i, action)
                evidence['cases'].append(dict(trial=n, **result))
                first, retry = result['writer_b_while_a_open'], result['writer_b_retry']
                print(f'Trial {n}: {mode}/{action}: first={first["outcome"]}'
                      f'/{first.get("code", "-")}; retry={retry}; overlap pairs=0')
    finally:
        if b is not None:
            b.close()
        try:
            a.rollback()
            for table in reversed(created):
                q(a, f'DROP TABLE `{table}`')
            a.commit()
        finally:
            a.close()
    evidence['utc'] = datetime.now(timezone.utc).isoformat()
    evidence['scratch_cleanup_completed'] = True
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(evidence, f, indent=2, default=str)
        f.write('\n')
    print(f'PASS: {len(evidence["cases"])} transaction scenarios; scratch tables removed.')
    print(f'PASS: Evidence saved to {args.output}')


if __name__ == '__main__':
    main()
