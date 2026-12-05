"""Compare lossless content storage on the pinned WikiTime snapshot.

Uses unique scratch system-versioned tables in wikitimeportionresearch only.
No global settings, original tables or application data are modified.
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
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
DATABASE = 'wikitimeportionresearch'
MODELS = ('plain', 'native', 'explicit')
SEED = 20261205


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def utc(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(
        timezone.utc).replace(tzinfo=None)


def dataset(path):
    raw = path.read_bytes()
    snap = json.loads(raw)
    groups = []
    for article in snap['articles']:
        revisions = sorted(article['revisions'], key=lambda r: r['timestamp'])
        starts = [utc(r['timestamp']) for r in revisions]
        cutoff = utc(snap['cutoff_utc'])
        require(starts and all(a < b for a, b in zip(starts, starts[1:] + [cutoff])),
                'Expected positive, ordered source periods')
        groups.append([(article['article_id'], r['revision_id'], start, end,
                        r['content'].encode('utf-8'))
                       for r, start, end in zip(revisions, starts, starts[1:] + [cutoff])])
    rows = [r for g in groups for r in g]
    require(len(groups) == 6 and len(rows) == 72 and
            len({r[1] for r in rows}) == 72 and len({g[0][0] for g in groups}) == 6,
            'Expected the pinned six-article 72-revision snapshot')
    require(all(r[4] for r in rows), 'Unexpected empty content')
    return groups, {'sha256': digest(raw), 'articles': len(groups), 'revisions': len(rows),
                    'utf8_content_bytes': sum(len(r[4]) for r in rows),
                    'cutoff_utc': snap['cutoff_utc']}


def stats(samples):
    require(bool(samples), 'No timing samples')
    return {'median_ms': statistics.median(samples),
            'p95_ms': sorted(samples)[math.ceil(.95 * len(samples)) - 1],
            'min_ms': min(samples), 'max_ms': max(samples), 'samples_ms': samples}


def run_trial(conn, groups, trial, repeats, rng):
    rows = [r for g in groups for r in g]
    expected = {(r[0], r[1]): (r[2], len(r[4]), digest(r[4])) for r in rows}
    order = list(MODELS)
    # Balanced Latin-square order across the first three trials.
    offset = (trial - 1) % len(order)
    order = order[offset:] + order[:offset]
    lookup_order = list(rows)
    rng.shuffle(lookup_order)
    prefix = 'wt_compress_' + uuid4().hex[:16]
    created = []
    metrics = {}
    with conn.cursor() as cur:
        def q(sql, params=()):
            cur.execute(sql, params)
            return cur.fetchall()

        try:
            probe = prefix + '_sentinel'
            q(f'CREATE TABLE `{probe}` (id INT PRIMARY KEY) '
              'ENGINE=InnoDB WITH SYSTEM VERSIONING')
            created.append(probe)
            q(f'INSERT INTO `{probe}` VALUES (1)')
            conn.commit()
            sentinel = q(f'SELECT ROW_END FROM `{probe}`')[0][0]
            conn.commit()
            expected_periods = {(r[0], r[1]): (r[2], r[3] if i < len(g)-1 else sentinel)
                                for g in groups for i, r in enumerate(g)}
            for model in order:
                table = prefix + '_' + model
                column = 'LONGBLOB COMPRESSED' if model == 'native' else 'LONGBLOB'
                q(f'CREATE TABLE `{table}` (article_id BIGINT NOT NULL PRIMARY KEY, '
                  'revision_id BIGINT NOT NULL, content_bytes BIGINT NOT NULL, '
                  f'payload {column} NOT NULL) '
                  'ENGINE=InnoDB ROW_FORMAT=DYNAMIC WITH SYSTEM VERSIONING')
                created.append(table)
                ddl = q(f'SHOW CREATE TABLE `{table}`')[0][1]
                require(('COMPRESSED' in ddl.upper()) == (model == 'native'),
                        f'{model}: unexpected compression attribute')
                encode = 'COMPRESS(%s)' if model == 'explicit' else '%s'
                decode = 'UNCOMPRESS(payload)' if model == 'explicit' else 'payload'
                q('SET SESSION system_versioning_insert_history=1')
                start = time.perf_counter_ns()
                for g in groups:
                    values = [(r[0], r[1], len(r[4]), r[4], r[2],
                               r[3] if i < len(g)-1 else sentinel)
                              for i, r in enumerate(g)]
                    # Same statement count for each model, even with SQL COMPRESS().
                    for value in values:
                        cur.execute(f'INSERT INTO `{table}` '
                                    '(article_id,revision_id,content_bytes,payload,ROW_START,ROW_END) '
                                    f'VALUES (%s,%s,%s,{encode},%s,%s)', value)
                    conn.commit()
                import_ms = (time.perf_counter_ns() - start) / 1e6
                q('SET SESSION system_versioning_insert_history=0')
                actual = q(f'SELECT article_id,revision_id,content_bytes,{decode},ROW_START,ROW_END '
                           f'FROM `{table}` FOR SYSTEM_TIME ALL')
                require(len(actual) == 72, f'{model}: wrong total count')
                require({(a,b): (s,n,digest(content)) for a,b,n,content,s,e in actual} == expected,
                        f'{model}: content or metadata mismatch')
                require({(a,b): (s,e) for a,b,n,content,s,e in actual} == expected_periods,
                        f'{model}: system periods mismatch')
                require(q(f'SELECT COUNT(*) FROM `{table}`')[0][0] == 6,
                        f'{model}: wrong current count')
                byte_sums = q(f'SELECT SUM(content_bytes),SUM(OCTET_LENGTH(payload)) '
                              f'FROM `{table}` FOR SYSTEM_TIME ALL')[0]
                logical_bytes, sql_payload_bytes = map(int, byte_sums)
                require(logical_bytes == sum(len(r[4]) for r in rows), 'Wrong logical byte count')
                if model != 'explicit':
                    require(sql_payload_bytes == logical_bytes, 'Wrong transparent payload length')
                analyze = q(f'ANALYZE TABLE `{table}`')
                require(any(str(r[-1]).upper() == 'OK' for r in analyze),
                        f'{model}: ANALYZE failed: {analyze}')
                storage = q('SELECT DATA_LENGTH,INDEX_LENGTH FROM information_schema.TABLES '
                            'WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s', (DATABASE,table))[0]
                conn.commit()
                samples = []
                for rep in range(repeats + 1):
                    for article, revision, date, end, content in lookup_order:
                        start = time.perf_counter_ns()
                        got = q(f'SELECT revision_id,{decode} FROM `{table}` '
                                'FOR SYSTEM_TIME AS OF TIMESTAMP %s WHERE article_id=%s',
                                (date,article))
                        elapsed = (time.perf_counter_ns() - start) / 1e6
                        require(len(got) == 1 and got[0][0] == revision and got[0][1] == content,
                                f'{model}: historical lookup mismatch for {revision}')
                        if rep:
                            samples.append(elapsed)
                conn.commit()
                metrics[model] = {'ddl': ddl, 'import_ms': import_ms,
                                  'current_rows': 6, 'all_rows': 72, 'historical_rows': 66,
                                  'logical_content_bytes': logical_bytes,
                                  'sql_visible_payload_bytes': sql_payload_bytes,
                                  'data_bytes_estimate': int(storage[0]),
                                  'index_bytes_estimate': int(storage[1]),
                                  'historical_lookup': stats(samples), 'warmup_reads': 72,
                                  'all_content_sha256_and_periods_verified': True}
                m = metrics[model]
                print(f'Trial {trial} {model:8s}: import {import_ms:.3f} ms; '
                      f'lookup {m["historical_lookup"]["median_ms"]:.3f} ms; '
                      f'allocation {(int(storage[0])+int(storage[1]))/1024:.1f} KiB; '
                      f'SQL-visible payload {sql_payload_bytes:,} bytes', flush=True)
            return {'trial': trial, 'order': order, 'models': metrics}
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
    p.add_argument('--input', type=Path, default=ROOT / 'data/wiki_snapshot.json')
    p.add_argument('--output', type=Path)
    p.add_argument('--trials', type=int, default=3, choices=range(1,6))
    p.add_argument('--repeats', type=int, default=10, choices=range(1,21))
    p.add_argument('--validate-only', action='store_true')
    args = p.parse_args()
    groups, source = dataset(args.input)
    print(f'PASS: {source["revisions"]} source revisions; '
          f'{source["utf8_content_bytes"]:,} UTF-8 bytes validated.', flush=True)
    if args.validate_only:
        return
    require(args.output is not None and not args.output.exists(), 'Choose a new --output path')
    import pymysql
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    port = int(os.getenv('WIKITIME_DB_PORT', '3307'))
    require(port == 3307, 'Use isolated research schema on port 3307')
    conn = pymysql.connect(host='127.0.0.1', port=port, user='wikitime_loader',
                           password=os.environ['WIKITIME_DB_PASSWORD'], database=DATABASE,
                           charset='utf8mb4', binary_prefix=True, autocommit=False, connect_timeout=8)
    try:
        with conn.cursor() as cur:
            cur.execute("SET time_zone='+00:00'")
            cur.execute('SELECT DATABASE(), VERSION(), @@SESSION.system_versioning_asof, '
                        '@@secure_timestamp, @@innodb_buffer_pool_size, '
                        '@@SESSION.column_compression_threshold, '
                        '@@SESSION.column_compression_zlib_level')
            db, version, mode, secure, pool, threshold, level = cur.fetchone()
            require(db == DATABASE and str(mode).upper() == 'DEFAULT', 'Wrong session state')
            cur.execute('SELECT COMPRESS(%s),UNCOMPRESS(COMPRESS(%s))', (b'check', b'check'))
            packed, unpacked = cur.fetchone()
            require(packed is not None and unpacked == b'check', 'Compression unavailable')
            conn.commit()
        rng = random.Random(SEED)
        trials = [run_trial(conn, groups, i, args.repeats, rng) for i in range(1,args.trials+1)]
    finally:
        conn.close()
    evidence = {'utc': datetime.now(timezone.utc), 'database': DATABASE, 'port': port,
                'server_version': version, 'secure_timestamp': secure, 'buffer_pool_bytes': pool,
                'column_compression_threshold': threshold, 'column_compression_zlib_level': level,
                'platform': platform.platform(), 'python': platform.python_version(),
                'source': source, 'repeats': args.repeats, 'seed': SEED, 'trials': trials,
                'notes': ['Three storage models, same direct historical timestamp mapping and content.',
                          'Latest revision remains current; original Wikipedia text stored as UTF-8 bytes.',
                          'Import uses one INSERT per revision and commits per article; excludes DDL, validation and ANALYZE.',
                          'Read timings include database execution and complete payload transfer; validation excluded.',
                          'Native compression is transparent: SQL-visible length is logical, not compressed bytes.',
                          'Explicit COMPRESS payload length includes its format overhead.',
                          'DATA_LENGTH and INDEX_LENGTH are engine allocation estimates, not physical file sizes.',
                          'Warm reads, one machine, no controlled concurrency or cold-cache protocol.']}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(evidence, f, indent=2, default=str)
        f.write('\n')
    print(f'PASS: content hashes, historical periods and lookups verified; scratch tables removed; evidence: {args.output}')


if __name__ == '__main__':
    main()
