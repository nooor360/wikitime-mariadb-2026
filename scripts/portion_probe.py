"""Disposable MariaDB bitemporal FOR PORTION OF probe for WikiTime.

Run from the WikiTime root with its existing virtual environment.
Only a uniquely named scratch table in the configured database is modified.
The table is dropped after the probe; successful evidence is saved as JSON.
"""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pymysql
from dotenv import load_dotenv


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--database",
        choices=["wikitime", "wikitimeportionresearch"],
        default="wikitime",
    )
    args = parser.parse_args()
    root = Path.cwd()
    require((root / "compose.yaml").is_file() and
            (root / "scripts/bootstrap_wikitime.py").is_file(),
            "Run from the WikiTime repository root")
    load_dotenv(root / ".env")
    port = int(os.getenv("WIKITIME_DB_PORT", "3308"))
    table = "wt_portion_probe_" + uuid4().hex[:16]
    qtable = f"`{table}`"
    conn = pymysql.connect(
        host="127.0.0.1", port=port, user="wikitime_loader",
        password=os.environ["WIKITIME_DB_PASSWORD"], database=args.database,
        charset="utf8mb4", autocommit=True, connect_timeout=8,
        cursorclass=pymysql.cursors.DictCursor,
    )
    created = False
    try:
        with conn.cursor() as cur:
            def query(sql, params=()):
                cur.execute(sql, params)
                return cur.fetchall()

            query("SET time_zone = '+00:00'")
            server = query("SELECT VERSION() AS version")[0]["version"]
            query(f"""CREATE TABLE {qtable} (
                case_id INT NOT NULL,
                label VARCHAR(40) NOT NULL,
                valid_from DATE NOT NULL,
                valid_to DATE NOT NULL,
                PERIOD FOR validity (valid_from, valid_to),
                PRIMARY KEY (case_id, valid_from)
            ) ENGINE=InnoDB WITH SYSTEM VERSIONING""")
            created = True
            query(f"INSERT INTO {qtable} VALUES (1, 'Original', "
                  "'2020-01-01', '2020-07-01')")
            columns = ("case_id, label, valid_from, valid_to, "
                       "ROW_START AS system_from, ROW_END AS system_to")
            before = query(f"SELECT {columns} FROM {qtable}")
            require(len(before) == 1, "Expected one original interval")
            before_time = before[0]["system_from"]
            # Separate the two transactions on the database clock.
            query("SELECT SLEEP(0.05)")
            query(f"""UPDATE {qtable} FOR PORTION OF validity
                FROM '2020-03-01' TO '2020-05-01'
                SET label = 'Corrected' WHERE case_id = 1""")
            current = query(f"SELECT {columns} FROM {qtable} ORDER BY valid_from")
            history = query(f"SELECT {columns} FROM {qtable} FOR SYSTEM_TIME ALL "
                            "ORDER BY system_from, valid_from, system_to")
            def intervals(rows):
                return [(str(r["valid_from"]), str(r["valid_to"]), r["label"])
                        for r in rows]
            expected = [("2020-01-01", "2020-03-01", "Original"),
                        ("2020-03-01", "2020-05-01", "Corrected"),
                        ("2020-05-01", "2020-07-01", "Original")]
            require(intervals(current) == expected, "Unexpected interval splitting")
            require(len(history) >= 4, "Missing preserved system history")
            after_time = max(r["system_from"] for r in current)
            require(before_time < after_time, "System time did not advance")
            def at_system(t):
                return query(f"SELECT {columns} FROM {qtable} "
                             "FOR SYSTEM_TIME AS OF TIMESTAMP %s "
                             "ORDER BY valid_from", (t,))
            earlier = at_system(before_time)
            later = at_system(after_time)
            require(intervals(earlier) == intervals(before),
                    "Original state not retrievable")
            require(intervals(later) == expected, "Later system state mismatch")
            boundaries = []
            for day, old_label, new_label in [
                ("2019-12-31", None, None), ("2020-01-01", "Original", "Original"),
                ("2020-02-29", "Original", "Original"),
                ("2020-03-01", "Original", "Corrected"),
                ("2020-04-30", "Original", "Corrected"),
                ("2020-05-01", "Original", "Original"),
                ("2020-06-30", "Original", "Original"),
                ("2020-07-01", None, None),
            ]:
                observed = []
                for t, expected_label in [(before_time, old_label),
                                          (after_time, new_label)]:
                    rows = query(f"SELECT label FROM {qtable} "
                                 "FOR SYSTEM_TIME AS OF TIMESTAMP %s "
                                 "WHERE case_id = 1 AND valid_from <= %s "
                                 "AND valid_to > %s", (t, day, day))
                    labels = [r["label"] for r in rows]
                    require(labels == ([] if expected_label is None else
                                       [expected_label]), f"Boundary mismatch: {day}")
                    observed.append(labels)
                boundaries.append({"valid_date": day, "before": observed[0],
                                   "after": observed[1]})
            evidence = {"server": server, "port": port, "synthetic": True, "database": args.database,
                        "system_before": before_time, "system_after": after_time,
                        "before": before, "current": current, "all_history": history,
                        "as_of_before": earlier, "as_of_after": later,
                        "boundary_checks": boundaries, "status": "PASS"}
    finally:
        try:
            if created:
                with conn.cursor() as cur:
                    cur.execute(f"DROP TABLE {qtable}")
        finally:
            conn.close()
    # Never overwrite previously saved evidence.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(evidence, out, indent=2, default=str)
        out.write("\n")
    print(f"PASS: MariaDB {server}; port {port}")
    print(f"Current intervals: {len(current)}; all system versions: {len(history)}")
    print("PASS: before/after AS OF and 16 validity boundary checks")
    print(f"Scratch table removed; evidence saved to {args.output}")


if __name__ == "__main__":
    main()
