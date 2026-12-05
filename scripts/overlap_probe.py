"""Probe temporal overlap detection and prevention in an isolated research schema.

Uses synthetic rows only. Creates and drops uniquely named scratch tables.
No global settings or WikiTime source tables are modified.
"""
import argparse
import json
import os
import platform
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pymysql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DATABASE = 'wikitimeportionresearch'


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def validate_periods(rows):
    """Reject nonpositive or overlapping half-open intervals per logical key."""
    previous_end = {}
    for key, start, end in sorted(rows):
        if start >= end:
            raise ValueError(f'Nonpositive interval for key {key}')
        if key in previous_end and start < previous_end[key]:
            raise ValueError(f'Overlapping intervals for key {key}')
        previous_end[key] = end


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'Choose a new evidence filename')
    load_dotenv(ROOT / '.env')
    port = int(os.getenv('WIKITIME_DB_PORT', '3307'))
    require(port == 3307, 'Use the isolated research schema on port 3307')
    conn = pymysql.connect(host='127.0.0.1', port=port,
                           user='wikitime_loader',
                           password=os.environ['WIKITIME_DB_PASSWORD'],
                           database=DATABASE, charset='utf8mb4',
                           autocommit=False, connect_timeout=8)
    prefix = 'wt_overlap_' + uuid4().hex[:16]
    system = prefix + '_sys'
    application = prefix + '_app'
    created = []
    evidence = {}
    try:
        with conn.cursor() as cur:
            def q(sql, params=()):
                cur.execute(sql, params)
                return cur.fetchall()

            try:
                q("SET time_zone='+00:00'")
                database, version, mode, secure = q(
                    'SELECT DATABASE(), VERSION(), '
                    '@@SESSION.system_versioning_asof, @@secure_timestamp')[0]
                require(database == DATABASE and str(mode).upper() == 'DEFAULT',
                        'Unexpected database or session state')
                evidence.update(server_version=version, database=database,
                                port=port, secure_timestamp=secure,
                                python=platform.python_version(),
                                synthetic=True)
                q(f'CREATE TABLE `{system}` (article_id INT NOT NULL, '
                  'revision_id INT NOT NULL, PRIMARY KEY(article_id)) '
                  'ENGINE=InnoDB WITH SYSTEM VERSIONING')
                created.append(system)
                q('SET SESSION system_versioning_insert_history=1')
                # Historical periods overlap for the first logical article.
                first = (1, 101, '2020-01-01', '2020-04-01')
                second = (1, 102, '2020-03-01', '2020-06-01')
                insert = (f'INSERT INTO `{system}` '
                          '(article_id,revision_id,ROW_START,ROW_END) '
                          'VALUES (%s,%s,%s,%s)')
                q(insert, first)
                conn.commit()
                rejection = None
                try:
                    q(insert, second)
                    conn.commit()
                except pymysql.MySQLError as exc:
                    conn.rollback()
                    rejection = {'code': exc.args[0], 'message': str(exc.args[1])}
                finally:
                    q('SET SESSION system_versioning_insert_history=0')
                history = q(f'SELECT article_id,revision_id,ROW_START,ROW_END '
                            f'FROM `{system}` FOR SYSTEM_TIME ALL '
                            'ORDER BY revision_id')
                accepted = rejection is None
                require(len(history) == (2 if accepted else 1),
                        'Unexpected persisted history count')
                lookups = {}
                for day in ('2020-02-01', '2020-03-01', '2020-04-01', '2020-06-01'):
                    rows = q(f'SELECT revision_id FROM `{system}` '
                             'FOR SYSTEM_TIME AS OF TIMESTAMP %s '
                             'WHERE article_id=1 ORDER BY revision_id',
                             (datetime.fromisoformat(day),))
                    lookups[day] = [r[0] for r in rows]
                expected = ([101], [101, 102], [102], []) if accepted else (
                    [101], [101], [], [])
                require(list(lookups.values()) == list(expected),
                        'AS OF results differ from the inserted periods')
                pairs = q(f'WITH versions AS (SELECT article_id,revision_id, '
                          f'ROW_START AS s, ROW_END AS e FROM `{system}` '
                          'FOR SYSTEM_TIME ALL) '
                          'SELECT a.article_id,a.revision_id,b.revision_id '
                          'FROM versions a JOIN versions b '
                          'ON a.article_id=b.article_id '
                          'AND a.revision_id<b.revision_id '
                          'AND a.s<b.e AND b.s<a.e')
                require(len(pairs) == int(accepted), 'SQL overlap detection mismatch')
                evidence['system_time'] = dict(overlap_accepted=accepted,
                                               rejection=rejection, history=history,
                                               as_of=lookups, overlap_pairs=pairs)
                print(f'System history: overlap accepted={accepted}; '
                      f'AS OF March 1={lookups["2020-03-01"]}; pairs={len(pairs)}')
                if rejection:
                    print(f'Server rejection: {rejection}')

                # Validate before attempting any direct history write.
                clean = [(1, '2020-01-01', '2020-03-01'),
                         (1, '2020-03-01', '2020-06-01'),
                         (2, '2020-02-01', '2020-04-01')]
                validate_periods(clean)
                invalid = {
                    'overlap': [(1, first[2], first[3]), (1, second[2], second[3])],
                    'nested': [(1, '2020-01-01', '2020-06-01'),
                               (1, '2020-02-01', '2020-03-01')],
                    'zero_length': [(1, '2020-01-01', '2020-01-01')],
                    'reversed': [(1, '2020-02-01', '2020-01-01')],
                }
                rejected = {}
                for case, rows in invalid.items():
                    try:
                        validate_periods(rows)
                    except ValueError as exc:
                        rejected[case] = str(exc)
                    else:
                        raise RuntimeError(f'Preflight accepted {case}')
                evidence['batch_preflight'] = dict(clean_accepted=True, rejected=rejected)
                print('PASS: batch validation accepts adjacency and distinct keys; '
                      'rejects overlap, nesting and invalid boundaries')

                # Native application-time protection is a different mechanism.
                q(f'CREATE TABLE `{application}` (article_id INT NOT NULL, '
                  'valid_from DATE NOT NULL, valid_to DATE NOT NULL, '
                  'PERIOD FOR validity(valid_from,valid_to), '
                  'UNIQUE KEY no_overlap (article_id, validity WITHOUT OVERLAPS)) '
                  'ENGINE=InnoDB')
                created.append(application)
                ins = (f'INSERT INTO `{application}` '
                       '(article_id,valid_from,valid_to) VALUES (%s,%s,%s)')
                cur.executemany(ins, clean)
                conn.commit()
                failures = {}
                attempts = [
                    ('overlapping_insert', ins, (1, '2020-02-01', '2020-04-01')),
                    ('overlapping_update', f'UPDATE `{application}` SET valid_from=%s '
                     'WHERE article_id=1 AND valid_from=%s', ('2020-02-01', '2020-03-01')),
                ]
                for name, sql, params in attempts:
                    try:
                        q(sql, params)
                    except pymysql.MySQLError as exc:
                        conn.rollback()
                        require(exc.args[0] == 1062, f'Unexpected error for {name}: {exc}')
                        failures[name] = {'code': exc.args[0], 'message': str(exc.args[1])}
                    else:
                        conn.rollback()
                        raise RuntimeError(f'Native constraint accepted {name}')
                stored = q(f'SELECT article_id,valid_from,valid_to FROM `{application}` '
                           'ORDER BY article_id,valid_from')
                require([(key, str(start), str(end)) for key, start, end in stored]
                        == clean, 'Constraint rejection changed the original rows')
                evidence['application_time'] = dict(accepted_rows=stored,
                                                    rejected=failures,
                                                    ddl=q(f'SHOW CREATE TABLE `{application}`')[0][1])
                print('PASS: WITHOUT OVERLAPS accepts adjacent periods and different keys; '
                      'rejects overlapping INSERT and UPDATE (1062)')
            finally:
                conn.rollback()
                try:
                    q('SET SESSION system_versioning_insert_history=0')
                finally:
                    for table in reversed(created):
                        q(f'DROP TABLE `{table}`')
                    conn.commit()
    finally:
        conn.close()
    evidence['utc'] = datetime.now(timezone.utc)
    evidence['scope'] = ('Synthetic system-time history and separate application-time '
                         'constraint. Batch validator is not a concurrent writer guard.')
    with args.output.open('x', encoding='utf-8') as out:
        json.dump(evidence, out, indent=2, default=str)
        out.write('\n')
    print(f'PASS: scratch tables removed; evidence saved to {args.output}')


if __name__ == '__main__':
    main()
