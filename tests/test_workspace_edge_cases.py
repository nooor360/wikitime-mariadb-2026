"""Exercise workspace failure handling without changing the real database.

The fake connection supplies synthetic rows or raises a controlled SQL error.
Real MariaDB semantics are covered separately by the integration tests.
"""

import os
import unittest
from datetime import date, datetime, time
from pathlib import Path
from unittest.mock import patch

import pymysql
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 11, 1)
MID = datetime(2026, 11, 15)
END = datetime(2026, 11, 30)


class FakeConnection:
    def __init__(self, respond):
        self.respond = respond
        self.rows = []
        self.closed = False

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, parameters=()):
        sql = " ".join(sql.split()).lower()
        self.rows = [] if sql.startswith("set time_zone") else self.respond(
            sql, parameters)

    def fetchall(self):
        return self.rows

    def close(self):
        self.closed = True


class WorkspaceEdgeCases(unittest.TestCase):
    def setUp(self):
        # Never use the actual loader password or connect to a real server.
        st.cache_data.clear()
        self.addCleanup(st.cache_data.clear)
        self.addCleanup(self.assert_connections_closed)
        self.connections = []
        self.articles = [
            dict(article_id=1, title="MariaDB", revision_count=2,
                 first_revision=START, coverage_end=END),
            dict(article_id=2, title="Short coverage", revision_count=1,
                 first_revision=MID, coverage_end=END),
        ]
        self.revisions = [
            dict(article_id=1, revision_id=101, editor_name="Example",
                 edit_comment="", content="A short article.",
                 valid_from=START, valid_to=MID),
            dict(article_id=1, revision_id=102, editor_name="Example",
                 edit_comment="/* History */ Updated text",
                 content="Another short article.", valid_from=MID, valid_to=END),
            dict(article_id=2, revision_id=201, editor_name="Example",
                 edit_comment="/* History */", content="Short coverage.",
                 valid_from=MID, valid_to=END),
        ]
        self.fail_kind = None
        self.no_match = False
        self.empty_timeline = False
        self.lab_versions = []
        self.original_editor_rows = [dict(editor_name="Example")]
        self.start_patch(patch.dict(os.environ, {"WIKITIME_DB_PASSWORD": "test-only"}))
        self.start_patch(patch("dotenv.load_dotenv", return_value=False))
        self.start_patch(patch("pymysql.connect", side_effect=self.connect))

    def start_patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def assert_connections_closed(self):
        self.assertTrue(all(c.closed for c in self.connections))

    def connect(self, **kwargs):
        if self.fail_kind == "connect":
            raise pymysql.OperationalError(2003, "controlled connection failure")
        conn = FakeConnection(self.respond)
        self.connections.append(conn)
        return conn

    def respond(self, sql, params):
        if "from wiki_articles as a" in sql:
            kind, rows = "articles", self.articles
        elif "from wiki_portion_lab" in sql:
            kind, rows = "portion", []
        elif "from wiki_correction_lab" in sql:
            if "for system_time as of" in sql:
                kind = "lab_lookup"
                rows = [r for r in self.lab_versions
                        if r["system_from"] <= params[0] < r["system_to"]
                        and r["valid_from"] <= params[1] < r["valid_to"]]
            else:
                kind, rows = "correction", self.lab_versions
        elif "select editor_name from wiki_revisions" in sql:
            kind, rows = "original_editor", self.original_editor_rows
        elif "from wiki_revisions for system_time all" in sql:
            kind, rows = "system", []
        elif "and valid_from <=" in sql:
            kind = "revision"
            rows = [] if self.no_match else [
                r for r in self.revisions
                if r["article_id"] == params[0]
                and r["valid_from"] <= params[1] < r["valid_to"]
            ]
        elif "from wiki_revisions" in sql and "order by valid_from desc" in sql:
            kind = "timeline"
            rows = [] if self.empty_timeline else [
                r for r in reversed(self.revisions) if r["article_id"] == params[0]
            ]
        else:
            raise AssertionError(f"Unexpected SQL in fake database: {sql}")
        if kind == self.fail_kind:
            raise pymysql.OperationalError(2013, "controlled query failure")
        return rows

    def run_page(self, page="Article"):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30)
        app.session_state["workspace_page"] = page
        app.run()
        self.assertFalse(app.exception, [e.message for e in app.exception])
        return app

    def assert_message(self, elements, expected):
        self.assertTrue(any(expected in str(e.value) for e in elements),
                        [e.value for e in elements])

    def test_missing_credentials(self):
        os.environ.pop("WIKITIME_DB_PASSWORD", None)
        app = self.run_page()
        self.assert_message(app.error, "Missing WIKITIME_DB_PASSWORD")
        self.assertEqual(self.connections, [])

    def test_connection_failure(self):
        self.fail_kind = "connect"
        app = self.run_page()
        self.assert_message(app.error, "Database connection failed")
        self.assert_message(app.info, "Check Docker Desktop")

    def test_empty_database(self):
        self.articles = []
        app = self.run_page()
        self.assert_message(app.warning, "No Wikipedia articles found")

    def test_article_date_is_clamped_after_switch(self):
        app = self.run_page()
        app.date_input(key="workspace_date_input").set_value(date(2026, 11, 2))
        app.time_input(key="workspace_clock_input").set_value(time(12))
        app.run()
        app.selectbox(key="workspace_article_input").set_value("Short coverage").run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertEqual(app.date_input(key="workspace_date_input").value,
                         date(2026, 11, 29))
        self.assert_message(app.markdown, "Revision #201")
        app.run()
        self.assertFalse(app.exception)
        self.assertEqual(app.date_input(key="workspace_date_input").value,
                         date(2026, 11, 29))

    def test_query_failures_display_actionable_errors(self):
        cases = [
            ("Article", "revision", "Revision query failed"),
            ("Timeline", "timeline", "Timeline query failed"),
            ("Compare revisions", "timeline", "Revision list query failed"),
            ("Compare revisions", "revision", "Comparison query failed"),
            ("System History", "system", "System-history query failed"),
            ("System History", "portion", "Native interval lab query failed"),
        ]
        for page, kind, message in cases:
            with self.subTest(page=page, kind=kind):
                st.cache_data.clear()
                self.fail_kind = kind
                self.assert_message(self.run_page(page).error, message)

    def test_empty_comparison_timeline(self):
        self.empty_timeline = True
        self.assert_message(self.run_page("Compare revisions").info,
                            "No saved revisions")

    def test_comparison_revision_no_longer_matches(self):
        self.no_match = True
        self.assert_message(self.run_page("Compare revisions").warning,
                            "no longer matches its saved validity time")

    def test_unavailable_native_interval_lab(self):
        self.assert_message(self.run_page("System History").info,
                            "Run the bootstrap to prepare")

    def test_unavailable_correction_lab(self):
        self.fail_kind = "correction"
        self.assert_message(self.run_page("Correction Lab").warning,
                            "The bitemporal lab is not ready")

    def test_incomplete_correction_lab(self):
        self.lab_versions = [dict(imported_editor="GreenC bot")]
        app = self.run_page("Correction Lab")
        self.assert_message(app.warning, "Both the incorrect and corrected versions")
        self.assertEqual(len(app.dataframe[0].value), 1)

    def prepare_complete_correction_lab(self):
        first = datetime(2026, 12, 1)
        corrected = datetime(2026, 12, 2)
        common = dict(lab_id=1, source_revision_id=101,
                      valid_from=START, valid_to=MID)
        self.lab_versions = [
            dict(common, imported_editor="Example typo (SIMULATED IMPORT ERROR)",
                 system_from=first, system_to=corrected),
            dict(common, imported_editor="Example", system_from=corrected,
                 system_to=datetime(2106, 2, 7)),
        ]

    def test_empty_correction_lab(self):
        app = self.run_page("Correction Lab")
        self.assert_message(app.warning, "Both the incorrect and corrected versions")
        self.assertFalse(app.dataframe)

    def test_correction_lab_fallback_date_and_missing_original(self):
        self.prepare_complete_correction_lab()
        self.original_editor_rows = []
        app = self.run_page("Correction Lab")
        self.assertFalse(app.error)
        self.assertEqual(app.date_input(key="lab_wikipedia_date").value,
                         date(2026, 11, 8))
        self.assert_message(app.markdown, "Simulated import error")
        self.assert_message(app.markdown, "Corrected record")
        self.assertFalse(any("Actual Wikipedia editor" in c.value
                             for c in app.caption))

    def test_correction_lab_viewpoint_query_failure(self):
        self.prepare_complete_correction_lab()
        self.fail_kind = "lab_lookup"
        app = self.run_page("Correction Lab")
        self.assert_message(app.error, "Bitemporal query failed")

    def test_empty_readable_article(self):
        self.revisions[1]["content"] = "{{Example}} [[Category:Example]]"
        self.assert_message(self.run_page().info, "No readable text could be extracted")

    def test_long_article_preview_fallbacks(self):
        cases = (
            ("word " * 250 + "last sentence. " + "next " * 300,
             "word " * 250 + "last sentence."),
            ("word " * 400, ("word " * 240).rstrip()),
            ("x" * 1700, "x" * 1200),
        )
        for content, expected in cases:
            with self.subTest(length=len(content)):
                self.revisions[1]["content"] = content
                app = self.run_page()
                self.assertFalse(app.error)
                self.assertIn(expected, [m.value for m in app.markdown])

    def test_edit_summary_rendering(self):
        app = self.run_page("Compare revisions")
        self.assert_message(app.text, "Edit summary: None")
        self.assert_message(app.text, "Edit summary: History — Updated text")

    def test_large_comparison_is_labelled_as_preview(self):
        self.revisions[0]["content"] = "\n".join(f"old {i}" for i in range(300))
        self.revisions[1]["content"] = "\n".join(f"new {i}" for i in range(300))
        app = self.run_page("Compare revisions")
        self.assertFalse(app.error)
        self.assert_message(app.caption, "Preview limited to 250 lines")
        metrics = {m.label: str(m.value) for m in app.metric}
        self.assertEqual(metrics["Added lines"], "300")
        self.assertEqual(metrics["Removed lines"], "300")


if __name__ == "__main__":
    unittest.main()
