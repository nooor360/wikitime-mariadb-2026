"""Application-level Streamlit tests against the bootstrapped MariaDB.

These exercise actual widgets and SQL-backed pages, not browser CSS/layout.
They require the same configured database as test_mariadb_integration.py.
"""

import unittest
from datetime import date, time
from pathlib import Path

from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        self.assert_healthy()

    def assert_healthy(self):
        self.assertFalse(self.app.exception, [e.message for e in self.app.exception])
        self.assertFalse(self.app.error, [e.value for e in self.app.error])

    def navigate(self, page):
        self.app.button(key=f"nav_{page}").click().run()
        self.assert_healthy()

    def select_time(self, day, clock):
        self.app.date_input(key="workspace_date_input").set_value(day)
        self.app.time_input(key="workspace_clock_input").set_value(clock)
        self.app.run()
        self.assert_healthy()

    def text(self):
        return "\n".join(str(item.value) for item in self.app.markdown)

    def test_article_lookup_changes_with_validity_time(self):
        self.app.selectbox(key="workspace_article_input").set_value("MariaDB").run()
        for day, revision_id in ((16, 1385998240), (20, 1386178565),
                                 (29, 1388606098)):
            with self.subTest(day=day):
                self.select_time(date(2026, 11, day), time(12))
                self.assertIn(f"Revision #{revision_id}", self.text())

    def test_selection_persists_across_workspace_pages(self):
        self.app.selectbox(key="workspace_article_input").set_value("Bremen").run()
        self.select_time(date(2026, 11, 25), time(12))
        self.assertIn("Revision #1387288108", self.text())
        self.navigate("Timeline")
        self.assertEqual(self.app.selectbox(key="workspace_article_input").value,
                         "Bremen")
        self.assertEqual(len(self.app.dataframe[0].value), 12)
        self.navigate("System History")
        self.assertEqual(self.app.date_input(key="workspace_date_input").value,
                         date(2026, 11, 25))
        self.assertEqual(self.app.time_input(key="workspace_clock_input").value,
                         time(12))
        self.assertIn("Revision #1387288108", self.text())
        self.assertEqual(int(self.app.dataframe[0].value.iloc[0]["revision_id"]),
                         1387288108)
        self.navigate("SQL Explained")
        self.assertIn("Matched revision #1387288108", self.text())

    def test_missing_revision_does_not_block_independent_pages(self):
        self.app.selectbox(key="workspace_article_input").set_value("MariaDB").run()
        self.select_time(date(2026, 11, 16), time(0))
        self.assertTrue(any("No revision matches" in w.value for w in self.app.warning))
        self.navigate("Timeline")
        self.assertEqual(len(self.app.dataframe[0].value), 12)
        self.navigate("System History")
        self.assertTrue(any("matching revision" in i.value for i in self.app.info))
        self.navigate("SQL Explained")
        self.assertTrue(any("no matching revision" in i.value for i in self.app.info))
        self.navigate("Correction Lab")
        self.assertIn("GreenC bto", self.text())
        self.assertIn("Corrected record", self.text())
        self.navigate("Article")
        self.assertTrue(any("No revision matches" in w.value for w in self.app.warning))

    def test_correction_lab_boundary_and_sql_viewpoint(self):
        self.navigate("Correction Lab")
        self.app.date_input(key="lab_wikipedia_date").set_value(date(2026, 11, 20))
        self.app.time_input(key="lab_wikipedia_clock").set_value(time(12))
        self.app.run()
        self.assert_healthy()
        self.assertIn("Simulated import error", self.text())
        self.assertIn("Corrected record", self.text())
        self.assertEqual(len(self.app.dataframe[0].value), 2)
        before = next(c.value for c in self.app.code if "FOR SYSTEM_TIME" in c.value)
        self.app.radio(key="lab_perspective").set_value("After correction").run()
        self.assert_healthy()
        after = next(c.value for c in self.app.code if "FOR SYSTEM_TIME" in c.value)
        self.assertNotEqual(before, after)
        self.app.date_input(key="lab_wikipedia_date").set_value(date(2026, 11, 16)).run()
        self.assert_healthy()
        self.assertEqual(sum("was not valid" in w.value for w in self.app.warning), 2)
        self.assertEqual(len(self.app.dataframe[0].value), 2)

    def test_native_portion_history_and_date_selection(self):
        self.navigate("System History")
        self.assertEqual(len(self.app.dataframe[-1].value), 4)
        self.assertIn("Before interval correction", self.text())
        self.assertIn("After interval correction", self.text())
        self.assertIn("Corrected", self.text())
        self.app.date_input(key="portion_valid_date").set_value(date(2020, 7, 1)).run()
        self.assert_healthy()
        self.assertEqual(self.text().count("No matching interval"), 2)


    def compare_selectors(self):
        earlier = next(w for w in self.app.selectbox if w.key.startswith("compare_earlier_"))
        later = next(w for w in self.app.selectbox if w.key.startswith("compare_later_"))
        return earlier, later

    def test_compare_two_saved_revisions(self):
        self.app.selectbox(key="workspace_article_input").set_value("MariaDB").run()
        self.navigate("Compare revisions")
        earlier, later = self.compare_selectors()
        earlier.set_value(1386178565)
        later.set_value(1388606098)
        self.app.radio(key="compare_format").set_value("Original wikitext")
        self.app.run()
        self.assert_healthy()
        self.assertIn("Earlier · Revision #1386178565", self.text())
        self.assertIn("Later · Revision #1388606098", self.text())
        metrics = {m.label: m.value for m in self.app.metric}
        self.assertEqual(metrics["Added lines"], "29")
        self.assertEqual(metrics["Removed lines"], "22")
        self.assertTrue(any("--- revision-1386178565" in c.value
                            and "+++ revision-1388606098" in c.value
                            for c in self.app.code))
        self.app.radio(key="compare_format").set_value("Readable text").run()
        self.assert_healthy()
        self.assertFalse(any("thumb|Logo" in c.value for c in self.app.code))
        self.assertFalse(any("[[User:" in t.value for t in self.app.text))
        self.navigate("Article")
        self.select_time(date(2026, 11, 17), time(12))
        self.assertFalse(any("thumb|Kaj" in t.value for t in self.app.text))

    def test_compare_same_revision_and_reverse_order(self):
        self.app.selectbox(key="workspace_article_input").set_value("MariaDB").run()
        self.navigate("Compare revisions")
        earlier, later = self.compare_selectors()
        earlier.set_value(1386178565)
        later.set_value(1386178565)
        self.app.run()
        self.assert_healthy()
        self.assertTrue(any("No line-level differences" in i.value for i in self.app.info))
        earlier, later = self.compare_selectors()
        earlier.set_value(1388606098)
        self.app.run()
        self.assert_healthy()
        self.assertTrue(any("Choose an earlier revision" in w.value for w in self.app.warning))
        self.app.selectbox(key="workspace_article_input").set_value("Bremen").run()
        self.assert_healthy()
        self.assertNotEqual(self.compare_selectors()[0].value, 1388606098)
        self.navigate("Article")
        self.assertEqual(self.app.selectbox(key="workspace_article_input").value, "Bremen")


if __name__ == "__main__":
    unittest.main()
