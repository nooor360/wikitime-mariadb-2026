"""Prepare WikiTime from its pinned Wikipedia snapshot.

Run after ``docker compose up -d --wait`` with a private .env configured:
    python scripts/bootstrap_wikitime.py

The process is designed to be repeatable. It never drops tables or
deletes old history, and it does not overwrite differing revision data.
"""

import os
import subprocess
import sys
from pathlib import Path

import pymysql
from dotenv import load_dotenv
from pymysql.constants import CLIENT


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

EXPECTED_ARTICLES = 6
EXPECTED_REVISIONS = 72
INCORRECT_EDITOR = "GreenC bto (SIMULATED IMPORT ERROR)"
CORRECT_EDITOR = "GreenC bot"


def db_connection():
    """Use the same restricted-to-wikitime account as the app."""
    return pymysql.connect(
        host="127.0.0.1",
        port=int(os.getenv("WIKITIME_DB_PORT", "3307")),
        user="wikitime_loader",
        password=os.environ["WIKITIME_DB_PASSWORD"],
        database="wikitime",
        charset="utf8mb4",
        autocommit=True,
        client_flag=CLIENT.MULTI_STATEMENTS,
        connect_timeout=8,
    )


def query_one(connection, sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def run_sql_file(connection, filename):
    """Run trusted local project SQL, consuming every result set."""
    source = (ROOT / "sql" / filename).read_text(encoding="utf-8")
    with connection.cursor() as cursor:
        cursor.execute(source)
        while cursor.nextset():
            pass


def table_exists(connection, name):
    return query_one(
        connection,
        "SELECT COUNT(*) FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = 'wikitime' AND TABLE_NAME = %s",
        (name,),
    )[0] == 1


def ensure_schema(connection):
    names = ("wiki_articles", "wiki_revisions")
    if all(table_exists(connection, name) for name in names):
        print("Schema: both Wikipedia tables already exist; keeping them.")
        return

    print("Schema: creating missing Wikipedia tables...")
    run_sql_file(connection, "02_bitemporal_schema.sql")
    if not all(table_exists(connection, name) for name in names):
        raise RuntimeError("Wikipedia tables were not created as expected")


def import_snapshot():
    """Use the canonical importer, which checks existing rows for changes."""
    print("Snapshot: importing or checking the 72 pinned revisions...")
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "load_wikipedia.py")],
        cwd=ROOT,
        env=os.environ.copy(),
        check=True,
    )


def verify_snapshot(connection):
    articles = query_one(connection, "SELECT COUNT(*) FROM wiki_articles")[0]
    revisions = query_one(connection, "SELECT COUNT(*) FROM wiki_revisions")[0]
    print(f"Snapshot: {articles} articles, {revisions} revisions.")
    if (articles, revisions) != (EXPECTED_ARTICLES, EXPECTED_REVISIONS):
        raise RuntimeError("Snapshot counts differ from the expected 6 / 72")


def ensure_correction_lab(connection):
    """Create and correct a demo typo only when it is still needed."""
    if not table_exists(connection, "wiki_correction_lab"):
        print("Correction lab: creating controlled simulated mistake...")
        run_sql_file(connection, "04_bitemporal_correction_lab.sql")

    current = query_one(
        connection,
        "SELECT imported_editor FROM wiki_correction_lab WHERE lab_id = 1",
    )

    if current is None:
        print("Correction lab: seeding missing record...")
        run_sql_file(connection, "04_bitemporal_correction_lab.sql")
        current = query_one(
            connection,
            "SELECT imported_editor FROM wiki_correction_lab WHERE lab_id = 1",
        )

    if current is None:
        raise RuntimeError("Correction lab could not find source revision 1386178565")

    if current[0] == INCORRECT_EDITOR:
        print("Correction lab: applying the recorded correction...")
        run_sql_file(connection, "05_bitemporal_correction_results.sql")
    elif current[0] == CORRECT_EDITOR:
        print("Correction lab: already corrected; preserving system history.")
    else:
        raise RuntimeError("Unexpected lab editor; refusing to overwrite it")

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT imported_editor, valid_from, valid_to "
            "FROM wiki_correction_lab FOR SYSTEM_TIME ALL "
            "WHERE lab_id = 1 ORDER BY ROW_START"
        )
        versions = cursor.fetchall()

    if len(versions) != 2 or [row[0] for row in versions] != [
        INCORRECT_EDITOR, CORRECT_EDITOR
    ]:
        raise RuntimeError("Correction lab does not contain exactly two versions")

    if versions[0][1:] != versions[1][1:]:
        raise RuntimeError("Wikipedia validity changed during the correction")

    original = query_one(
        connection,
        "SELECT editor_name FROM wiki_revisions WHERE revision_id = 1386178565",
    )
    if original is None or original[0] != CORRECT_EDITOR:
        raise RuntimeError("Original Wikipedia editor was changed unexpectedly")

    print("Correction lab: two versions; source untouched. PASS")


def ensure_portion_lab(connection):
    """Keep the completed synthetic interval experiment unchanged."""
    if not table_exists(connection, "wiki_portion_lab"):
        run_sql_file(connection, "10_native_portion_lab.sql")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT label, valid_from, valid_to FROM wiki_portion_lab "
            "WHERE case_id = 1 ORDER BY valid_from"
        )
        rows = [(label, str(start), str(end))
                for label, start, end in cursor.fetchall()]
        expected = [
            ("Original", "2020-01-01", "2020-03-01"),
            ("Corrected", "2020-03-01", "2020-05-01"),
            ("Original", "2020-05-01", "2020-07-01"),
        ]
        if rows != expected:
            raise RuntimeError("Unexpected portion lab; refusing to overwrite it")
        cursor.execute(
            "SELECT COUNT(*) FROM wiki_portion_lab FOR SYSTEM_TIME ALL "
            "WHERE case_id = 1"
        )
        if cursor.fetchone()[0] != 4:
            raise RuntimeError("Portion lab should contain four system versions")
    print("Portion lab: three current intervals, four versions. PASS")


def main():
    password = os.getenv("WIKITIME_DB_PASSWORD")
    if not password or password == "replace_with_your_loader_password":
        raise SystemExit(
            "Configure WIKITIME_DB_PASSWORD in the private .env file first."
        )

    print("WikiTime fresh-install bootstrap")
    print("No existing tables or history will be deleted.")
    print(f"Database: 127.0.0.1:{os.getenv('WIKITIME_DB_PORT', '3307')}")

    connection = db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET time_zone = '+00:00'")
        ensure_schema(connection)
    finally:
        connection.close()

    import_snapshot()

    connection = db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET time_zone = '+00:00'")
        verify_snapshot(connection)
        ensure_correction_lab(connection)
        ensure_portion_lab(connection)
    finally:
        connection.close()

    print("\nBootstrap PASS: WikiTime is ready for automated verification.")


if __name__ == "__main__":
    main()
