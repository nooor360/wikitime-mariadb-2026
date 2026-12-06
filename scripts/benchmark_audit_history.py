"""Compare current-only, explicit audit, trigger audit and native system history.

Uses synthetic rows in a dedicated research schema. No application writes.
"""

import argparse
import json
import math
import os
import platform
import random
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pymysql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DATABASE = 'wikitimeauditresearch'
MODELS = ('ordinary', 'manual', 'trigger', 'native')
PAYLOAD = 'x' * 256
SEED = 20261206


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def stats(samples):
    return {'samples_ms': samples, 'median_ms': statistics.median(samples),
            'mean_ms': statistics.mean(samples),
            'stdev_ms': statistics.stdev(samples) if len(samples) > 1 else None,
            'p95_ms': sorted(samples)[math.ceil(.95 * len(samples)) - 1],
            'min_ms': min(samples), 'max_ms': max(samples)}


def run_model(conn, model, args, rng):
    prefix = 'wt_audit_' + uuid4().hex[:16]
    table = prefix + '_current'
    hist = prefix + '_history'
    explicit = model in ('manual', 'trigger')
    retains = model != 'ordinary'
    created = []
    with conn.cursor() as cur:
        def q(sql, params=()):
            cur.execute(sql, params)
            return cur.fetchall()

        def clock():
            return q('SELECT UTC_TIMESTAMP(6)')[0][0]

        def aggregate(sql, params=()):
            return tuple(int(v or 0) for v in q(sql, params)[0])

        def current_sql():
            return f'SELECT COUNT(*), SUM(val) FROM `{table}`'

        def all_sql():
            if model == 'native':
                return current_sql() + ' FOR SYSTEM_TIME ALL'
            if explicit:
                return ('SELECT COUNT(*), SUM(val) FROM ('
                        f'SELECT val FROM `{table}` UNION ALL '
                        f'SELECT val FROM `{hist}`) AS versions')
            return current_sql()

        def at_sql(stamp, point=False):
            require(retains, 'Ordinary table cannot query historical states')
            target = ' AND id = 1' if point else ''
            if model == 'native':
                return (current_sql() + ' FOR SYSTEM_TIME AS OF %s' +
                        (' WHERE id = 1' if point else ''), (stamp,))
            return ('SELECT COUNT(*), SUM(val) FROM ('
                    f'SELECT val FROM `{table}` WHERE recorded_from <= %s{target} '
                    f'UNION ALL SELECT val FROM `{hist}` '
                    f'WHERE recorded_from <= %s AND recorded_to > %s{target}'
                    ') AS versions', (stamp, stamp, stamp))

        def change(where='', delete=False):
            if model == 'manual':
                q('SET @audit_stamp = UTC_TIMESTAMP(6)')
                q(f'INSERT INTO `{hist}` (id,val,payload,recorded_from,recorded_to) '
                  f'SELECT id,val,payload,recorded_from,@audit_stamp FROM `{table}`{where}')
            if delete:
                q(f'DELETE FROM `{table}`{where}')
            else:
                extra = (', recorded_from=@audit_stamp' if model == 'manual' else
                         ', recorded_from=UTC_TIMESTAMP(6)' if explicit else '')
                q(f'UPDATE `{table}` SET val=val+1{extra}{where}')

        def insert_rows(rows):
            extra_col = ',recorded_from' if explicit else ''
            extra_val = ',%s' if explicit else ''
            stamp = clock() if explicit else None
            sql = (f'INSERT INTO `{table}` (id,val,payload{extra_col}) '
                   f'VALUES (%s,%s,%s{extra_val})')
            for i in range(0, len(rows), 1000):
                batch = rows[i:i+1000]
                cur.executemany(sql, [(*r, stamp) for r in batch] if explicit else batch)

        try:
            base = ('id INT NOT NULL, val INT NOT NULL, '
                    'payload VARCHAR(256) CHARACTER SET ascii NOT NULL')
            extra = ', recorded_from DATETIME(6) NOT NULL' if explicit else ''
            suffix = ' WITH SYSTEM VERSIONING' if model == 'native' else ''
            q(f'CREATE TABLE `{table}` ({base}{extra}, PRIMARY KEY(id)) '
              f'ENGINE=InnoDB{suffix}')
            created.append(table)
            if explicit:
                q(f'CREATE TABLE `{hist}` ({base}, '
                  'recorded_from DATETIME(6) NOT NULL, recorded_to DATETIME(6) NOT NULL, '
                  'PRIMARY KEY(id,recorded_from)) ENGINE=InnoDB')
                created.append(hist)
            if model == 'trigger':
                cols = '(id,val,payload,recorded_from,recorded_to)'
                old = 'OLD.id,OLD.val,OLD.payload,OLD.recorded_from'
                q(f'CREATE TRIGGER `{prefix}_update` BEFORE UPDATE ON `{table}` '
                  f'FOR EACH ROW INSERT INTO `{hist}` {cols} VALUES ({old},NEW.recorded_from)')
                q(f'CREATE TRIGGER `{prefix}_delete` BEFORE DELETE ON `{table}` '
                  f'FOR EACH ROW INSERT INTO `{hist}` {cols} VALUES ({old},UTC_TIMESTAMP(6))')
            ddl = {t: q(f'SHOW CREATE TABLE `{t}`')[0][1] for t in created}
            if model == 'trigger':
                ddl.update({prefix + s: q(f'SHOW CREATE TRIGGER `{prefix + s}`')[0][2]
                            for s in ('_update', '_delete')})
            conn.commit()
            rows = [(i, 0, PAYLOAD) for i in range(1, args.rows + 1)]
            start = time.perf_counter_ns()
            insert_rows(rows)
            conn.commit()
            insert_ms = (time.perf_counter_ns() - start) / 1e6
            checkpoints = [clock()]
            updates = []
            for _ in range(args.rounds):
                conn.commit()
                time.sleep(.002)
                start = time.perf_counter_ns()
                change()
                conn.commit()
                updates.append((time.perf_counter_ns() - start) / 1e6)
                checkpoints.append(clock())
            require(all(a < b for a, b in zip(checkpoints, checkpoints[1:])),
                    'Server checkpoints are not strictly increasing')
            n, r = args.rows, args.rounds
            current = (n, n*r)
            full = (n*(r+1), n*r*(r+1)//2) if retains else current
            require(aggregate(current_sql()) == current, 'Unexpected current state')
            require(aggregate(all_sql()) == full, 'Unexpected version count or sum')
            # Validate every historical checkpoint, not only the timed one.
            if retains:
                for i, stamp in enumerate(checkpoints):
                    require(aggregate(*at_sql(stamp)) == (n, n*i), 'Historical scan mismatch')
                    require(aggregate(*at_sql(stamp, True)) == (1, i), 'Historical point mismatch')
                if model == 'native':
                    version_source = f'SELECT id,val,payload FROM `{table}` FOR SYSTEM_TIME ALL'
                else:
                    version_source = (f'SELECT id,val,payload FROM `{table}` UNION ALL '
                                      f'SELECT id,val,payload FROM `{hist}`')
            else:
                version_source = f'SELECT id,val,payload FROM `{table}`'
            groups = q(f'SELECT val,COUNT(*),COUNT(DISTINCT id),MIN(id),MAX(id),'
                       f'SUM(payload <> %s) FROM ({version_source}) AS versions GROUP BY val ORDER BY val',
                       (PAYLOAD,))
            levels = range(r+1) if retains else (r,)
            require(groups == tuple((i,n,n,1,n,0) for i in levels), 'Version identity or payload mismatch')
            # Measure storage before the separate lifecycle checks.
            for t in created:
                q(f'ANALYZE TABLE `{t}`')
            sizes = q('SELECT TABLE_NAME,DATA_LENGTH,INDEX_LENGTH FROM information_schema.TABLES '
                      'WHERE TABLE_SCHEMA=%s AND TABLE_NAME IN (' + ','.join(['%s']*len(created)) + ')',
                      (DATABASE, *created))
            require(len(sizes) == len(created), 'Missing storage statistics')
            queries = {'current_scan': (current_sql(), (), current),
                       'current_point': (current_sql()+' WHERE id=1', (), (1,r))}
            if retains:
                queries['all_versions'] = (all_sql(), (), full)
                queries['initial_asof_scan'] = (*at_sql(checkpoints[0]), (n,0))
                queries['initial_asof_point'] = (*at_sql(checkpoints[0], True), (1,0))
            timings = {name: [] for name in queries}
            for repeat in range(args.warmups + args.repeats):
                order = list(queries)
                rng.shuffle(order)
                for name in order:
                    sql, params, expected = queries[name]
                    start = time.perf_counter_ns()
                    result = aggregate(sql, params)
                    elapsed = (time.perf_counter_ns()-start)/1e6
                    require(result == expected, f'{name} returned incorrect data')
                    if repeat >= args.warmups:
                        timings[name].append(elapsed)
            conn.commit()
            # A rolled-back write must not create persistent history.
            time.sleep(.002)
            change(' WHERE id=1')
            require(aggregate(current_sql()+' WHERE id=1') == (1,r+1), 'Update not visible')
            conn.rollback()
            require(aggregate(current_sql()) == current, 'Rollback changed current state')
            require(aggregate(all_sql()) == full, 'Rollback changed history')
            conn.commit()
            # A committed delete and reinsert must leave a genuine historical gap.
            time.sleep(.002)
            change(' WHERE id=1', delete=True)
            conn.commit()
            gap = clock()
            require(aggregate(current_sql()+' WHERE id=1') == (0,0), 'Delete failed')
            conn.commit()
            time.sleep(.002)
            insert_rows([(1,r,PAYLOAD)])
            conn.commit()
            restored = clock()
            require(aggregate(current_sql()) == current, 'Restore failed')
            require(aggregate(all_sql()) == (full[0]+1,full[1]+r) if retains else
                    aggregate(all_sql()) == current, 'Unexpected lifecycle version count')
            if retains:
                require(aggregate(*at_sql(gap, True)) == (0,0), 'Deletion gap lost')
                require(aggregate(*at_sql(restored, True)) == (1,r), 'Restored state missing')
                require(aggregate(*at_sql(checkpoints[-1], True)) == (1,r), 'Pre-delete history lost')
            return {'model':model, 'ddl':ddl, 'current':current, 'all_versions':full,
                    'historical_queries_supported':retains, 'checkpoints':checkpoints,
                    'insert_ms':insert_ms, 'update_ms':stats(updates),
                    'query_ms':{name:stats(samples) for name,samples in timings.items()},
                    'storage_estimates':sizes,
                    'allocated_bytes':sum(int(d)+int(i) for _,d,i in sizes),
                    'rollback_verified':True, 'delete_restore_verified':True,
                    'deletion_gap_verified':True if retains else None,
                    'gap_checkpoint':gap, 'restored_checkpoint':restored}
        finally:
            conn.rollback()
            # Drop the current table first; its triggers refer to history.
            for t in created:
                q(f'DROP TABLE `{t}`')
            conn.commit()
            require(not q('SELECT TABLE_NAME FROM information_schema.TABLES '
                          'WHERE TABLE_SCHEMA=%s AND LEFT(TABLE_NAME,%s)=%s',
                          (DATABASE,len(prefix),prefix)), 'Scratch table cleanup failed')
            conn.commit()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rows', type=int, default=10000)
    p.add_argument('--rounds', type=int, default=5)
    p.add_argument('--trials', type=int, default=3)
    p.add_argument('--repeats', type=int, default=20)
    p.add_argument('--warmups', type=int, default=3)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    require(1 <= args.rows <= 50000 and 1 <= args.rounds <= 10 and
            1 <= args.trials <= 5 and 1 <= args.repeats <= 100 and
            0 <= args.warmups <= 10 and args.rows*(args.rounds+1) <= 250000,
            'Invalid or excessive benchmark size')
    require(not args.output.exists(), 'Choose a new evidence filename')
    load_dotenv(ROOT / '.env')
    port = int(os.getenv('WIKITIME_DB_PORT', '3307'))
    require(port == 3307, 'Use the dedicated research schema on port 3307')
    conn = pymysql.connect(host='127.0.0.1', port=port, user='wikitime_loader',
                           password=os.environ['WIKITIME_DB_PASSWORD'], database=DATABASE,
                           charset='utf8mb4', autocommit=False, connect_timeout=8)
    source_sql = ('SELECT (SELECT COUNT(*) FROM wikitime.wiki_articles), '
                  '(SELECT COUNT(*) FROM wikitime.wiki_revisions)')
    evidence = {'parameters':vars(args), 'python':platform.python_version(),
                'client_platform':platform.platform(), 'seed':SEED, 'port':port,
                'schema':DATABASE, 'payload_bytes':len(PAYLOAD), 'trials':[],
                'protocol':'Single writer; equivalent full-table increments in one transaction; '
                'manual archival uses separate SQL statements; triggers archive per row; '
                'native uses engine-managed system time. Historical checkpoints are sampled '
                'after each commit; not a test of transaction-precise timestamps. Storage '
                'figures are engine allocation estimates. Ordinary retains no history.'}
    try:
        with conn.cursor() as cur:
            cur.execute("SET SESSION time_zone='+00:00'")
            cur.execute('SELECT DATABASE(),VERSION(),@@innodb_buffer_pool_size,@@SESSION.system_versioning_asof')
            db, version, buffer_pool, asof = cur.fetchone()
            require(db == DATABASE and str(asof).upper() == 'DEFAULT', 'Unexpected schema or session')
            evidence.update(server_version=version, innodb_buffer_pool_bytes=buffer_pool)
            cur.execute(source_sql)
            before = cur.fetchone()
            require(before == (6,72), 'Pinned application counts unexpected')
            conn.commit()
        rng = random.Random(SEED)
        for trial in range(1,args.trials+1):
            order = list(MODELS)
            rng.shuffle(order)
            record = {'trial':trial,'order':order,'models':{}}
            for model in order:
                result = run_model(conn,model,args,rng)
                record['models'][model] = result
                print(f'Trial {trial} {model}: {result["current"][0]} current / '
                      f'{result["all_versions"][0]} stored; update median '
                      f'{result["update_ms"]["median_ms"]:.3f} ms; rollback/delete/restore PASS', flush=True)
            evidence['trials'].append(record)
        with conn.cursor() as cur:
            cur.execute(source_sql)
            after = cur.fetchone()
            require(after == before, 'Application source counts changed')
        evidence.update(source_counts_before=before,source_counts_after=after,
                        scratch_cleanup_completed=True, utc=datetime.now(timezone.utc).isoformat())
    finally:
        conn.close()
    with args.output.open('x',encoding='utf-8') as f:
        json.dump(evidence,f,indent=2,default=str)
        f.write('\n')
    print(f'PASS: {args.trials*len(MODELS)} builds, history and lifecycle assertions; scratch tables removed.')
    print(f'PASS: Source counts unchanged; evidence: {args.output}')


if __name__ == '__main__':
    main()
