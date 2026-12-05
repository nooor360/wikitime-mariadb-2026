"""Read-only integration tests of WikiTime's MariaDB temporal behavior.

Run with: python -m unittest discover -s tests -v
Requires Docker/MariaDB running, an imported snapshot, and .env configured.
No SQL INSERT, UPDATE, DELETE, DROP, or CREATE statements are executed here.
"""

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymysql
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def as_utc_datetime(value):
    """Convert Wikipedia's Z timestamp to a naive UTC MariaDB DATETIME."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(
        timezone.utc
    ).replace(tzinfo=None)


class MariaDBIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (ROOT / "data" / "wiki_snapshot.json").open(encoding="utf-8") as source:
            cls.snapshot = json.load(source)

        password = os.getenv("WIKITIME_DB_PASSWORD")
        if not password or password == "replace_with_your_loader_password":
            raise RuntimeError(
                "Set WIKITIME_DB_PASSWORD in the local .env file before running "
                "MariaDB integration tests. Never commit your .env file."
            )

        cls.connection = pymysql.connect(
            host="127.0.0.1",
            port=int(os.getenv("WIKITIME_DB_PORT", "3307")),
            user="wikitime_loader",
            password=password,
            database="wikitime",
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=True,
            connect_timeout=8,
        )
        with cls.connection.cursor() as cursor:
            cursor.execute("SET time_zone = '+00:00'")

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "connection"):
            cls.connection.close()

    def query(self, sql, params=()):
        with self.connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()

    def test_exact_article_and_revision_counts(self):
        article_count = self.query("SELECT COUNT(*) AS n FROM wiki_articles")[0]["n"]
        revision_count = self.query("SELECT COUNT(*) AS n FROM wiki_revisions")[0]["n"]
        self.assertEqual(article_count, 6)
        self.assertEqual(revision_count, 72)

    def test_all_imported_revisions_match_snapshot(self):
        stored = self.query(
            "SELECT revision_id, article_id, editor_name, edit_comment, "
            "content, valid_from, valid_to FROM wiki_revisions"
        )
        by_id = {int(row["revision_id"]): row for row in stored}
        self.assertEqual(len(by_id), 72)
        cutoff = as_utc_datetime(self.snapshot["cutoff_utc"])

        for article in self.snapshot["articles"]:
            revisions = sorted(
                article["revisions"],
                key=lambda r: (as_utc_datetime(r["timestamp"]), int(r["revision_id"])),
            )
            for index, revision in enumerate(revisions):
                revision_id = int(revision["revision_id"])
                with self.subTest(article=article["title"], revision=revision_id):
                    self.assertIn(revision_id, by_id)
                    row = by_id[revision_id]
                    self.assertEqual(int(row["article_id"]), int(article["article_id"]))
                    self.assertEqual(row["editor_name"], revision.get("editor_name"))
                    self.assertEqual(row["edit_comment"], revision.get("edit_comment"))
                    self.assertEqual(row["content"], revision["content"])
                    self.assertEqual(row["valid_from"], as_utc_datetime(revision["timestamp"]))
                    next_time = (
                        as_utc_datetime(revisions[index + 1]["timestamp"])
                        if index + 1 < len(revisions) else cutoff
                    )
                    self.assertEqual(row["valid_to"], next_time)

    def test_temporal_columns_and_mariadb_versioning_exist(self):
        for table_name in ("wiki_revisions", "wiki_correction_lab"):
            with self.subTest(table=table_name):
                ddl = self.query(f"SHOW CREATE TABLE `{table_name}`")[0]["Create Table"].upper()
                self.assertIn("WITH SYSTEM VERSIONING", ddl)
                self.assertIn("PERIOD FOR", ddl)

    def test_validity_periods_are_contiguous_and_nonoverlapping(self):
        rows = self.query(
            "SELECT article_id, valid_from, valid_to FROM wiki_revisions "
            "ORDER BY article_id, valid_from"
        )
        by_article = {}
        for row in rows:
            self.assertLess(row["valid_from"], row["valid_to"])
            by_article.setdefault(row["article_id"], []).append(row)

        self.assertEqual(len(by_article), 6)
        for article_id, revisions in by_article.items():
            with self.subTest(article_id=article_id):
                self.assertEqual(len(revisions), 12)
                for earlier, later in zip(revisions, revisions[1:]):
                    self.assertEqual(earlier["valid_to"], later["valid_from"])

    def test_as_of_lookup_obeys_inclusive_start_exclusive_end(self):
        rows = self.query(
            "SELECT revision_id, article_id, valid_from, valid_to "
            "FROM wiki_revisions ORDER BY article_id, valid_from"
        )
        for row in rows:
            with self.subTest(revision=row["revision_id"]):
                matches = self.query(
                    "SELECT revision_id FROM wiki_revisions "
                    "WHERE article_id = %s AND valid_from <= %s AND valid_to > %s",
                    (row["article_id"], row["valid_from"], row["valid_from"]),
                )
                self.assertEqual([x["revision_id"] for x in matches], [row["revision_id"]])

        for article in self.snapshot["articles"]:
            article_id = int(article["article_id"])
            first = min(as_utc_datetime(r["timestamp"]) for r in article["revisions"])
            cutoff = as_utc_datetime(self.snapshot["cutoff_utc"])
            for outside in (first - timedelta(microseconds=1), cutoff):
                with self.subTest(article=article["title"], outside=outside):
                    matches = self.query(
                        "SELECT revision_id FROM wiki_revisions "
                        "WHERE article_id = %s AND valid_from <= %s AND valid_to > %s",
                        (article_id, outside, outside),
                    )
                    self.assertEqual(len(matches), 0)

    def test_real_wikipedia_record_was_not_changed_by_lab(self):
        rows = self.query(
            "SELECT editor_name FROM wiki_revisions WHERE revision_id = %s",
            (1386178565,),
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["editor_name"], "GreenC bot")

    def test_bitemporal_before_and_after_correction(self):
        versions = self.query(
            "SELECT imported_editor, source_revision_id, valid_from, valid_to, "
            "ROW_START AS system_from, ROW_END AS system_to "
            "FROM wiki_correction_lab FOR SYSTEM_TIME ALL "
            "WHERE lab_id = 1 ORDER BY ROW_START"
        )
        self.assertEqual(len(versions), 2)
        old, corrected = versions
        self.assertEqual(old["imported_editor"], "GreenC bto (SIMULATED IMPORT ERROR)")
        self.assertEqual(corrected["imported_editor"], "GreenC bot")
        self.assertEqual(old["source_revision_id"], 1386178565)
        self.assertEqual(corrected["source_revision_id"], 1386178565)
        self.assertEqual((old["valid_from"], old["valid_to"]),
                         (corrected["valid_from"], corrected["valid_to"]))
        self.assertEqual(old["system_to"], corrected["system_from"])

        wikipedia_time = datetime(2026, 11, 20, 12, 0, 0)
        for version in versions:
            system_time = version["system_from"] + timedelta(microseconds=1)
            with self.subTest(editor=version["imported_editor"]):
                rows = self.query(
                    "SELECT imported_editor FROM wiki_correction_lab "
                    "FOR SYSTEM_TIME AS OF TIMESTAMP %s "
                    "WHERE lab_id = 1 AND valid_from <= %s AND valid_to > %s",
                    (system_time, wikipedia_time, wikipedia_time),
                )
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["imported_editor"], version["imported_editor"])

    def test_lab_has_no_match_outside_wikipedia_validity(self):
        for date in (datetime(2026, 11, 16, 12), datetime(2026, 11, 23, 12)):
            with self.subTest(wikipedia_date=date):
                rows = self.query(
                    "SELECT lab_id FROM wiki_correction_lab "
                    "WHERE lab_id = 1 AND valid_from <= %s AND valid_to > %s",
                    (date, date),
                )
                self.assertEqual(len(rows), 0)

    def test_native_portion_current_intervals(self):
        rows = self.query(
            "SELECT label, valid_from, valid_to FROM wiki_portion_lab "
            "WHERE case_id = 1 ORDER BY valid_from"
        )
        self.assertEqual([(r["label"], str(r["valid_from"]), str(r["valid_to"]))
                          for r in rows], [
            ("Original", "2020-01-01", "2020-03-01"),
            ("Corrected", "2020-03-01", "2020-05-01"),
            ("Original", "2020-05-01", "2020-07-01"),
        ])

    def test_native_portion_system_history_and_boundaries(self):
        rows = self.query(
            "SELECT label, valid_from, valid_to, ROW_START AS s, ROW_END AS e "
            "FROM wiki_portion_lab FOR SYSTEM_TIME ALL "
            "WHERE case_id = 1 ORDER BY s, valid_from"
        )
        self.assertEqual(len(rows), 4)
        before, after = rows[0]["s"], rows[-1]["s"]
        self.assertLess(before, after)
        self.assertEqual(rows[0]["e"], after)
        self.assertEqual((rows[0]["label"], str(rows[0]["valid_from"]),
                          str(rows[0]["valid_to"])),
                         ("Original", "2020-01-01", "2020-07-01"))
        for day, old, new in (
            ("2019-12-31", None, None), ("2020-01-01", "Original", "Original"),
            ("2020-02-29", "Original", "Original"),
            ("2020-03-01", "Original", "Corrected"),
            ("2020-04-30", "Original", "Corrected"),
            ("2020-05-01", "Original", "Original"),
            ("2020-06-30", "Original", "Original"),
            ("2020-07-01", None, None),
        ):
            for checkpoint, expected in ((before, old), (after, new)):
                with self.subTest(day=day, checkpoint=checkpoint):
                    matches = self.query(
                        "SELECT label FROM wiki_portion_lab "
                        "FOR SYSTEM_TIME AS OF TIMESTAMP %s "
                        "WHERE case_id = 1 AND valid_from <= %s AND valid_to > %s",
                        (checkpoint, day, day),
                    )
                    self.assertEqual([r["label"] for r in matches],
                                     [] if expected is None else [expected])


    def test_native_system_time_range_boundaries(self):
        rows = self.query(
            "SELECT ROW_START AS s FROM wiki_portion_lab FOR SYSTEM_TIME ALL "
            "WHERE case_id = 1 ORDER BY s"
        )
        self.assertEqual(len(rows), 4)
        before, after = rows[0]["s"], rows[-1]["s"]
        self.assertLess(before, after)
        for window, expected, april in (
            ("FROM %s TO %s", 1, ["Original"]),
            ("BETWEEN %s AND %s", 4, ["Original", "Corrected"]),
        ):
            with self.subTest(window=window):
                sql = ("SELECT label FROM wiki_portion_lab FOR SYSTEM_TIME "
                       + window + " WHERE case_id = 1")
                self.assertEqual(len(self.query(sql, (before, after))), expected)
                filtered = self.query(
                    sql + " AND valid_from <= '2020-04-01' "
                    "AND valid_to > '2020-04-01' ORDER BY ROW_START",
                    (before, after),
                )
                self.assertEqual([r["label"] for r in filtered], april)


if __name__ == "__main__":
    unittest.main()
