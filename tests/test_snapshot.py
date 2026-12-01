"""Offline checks for WikiTime's pinned Wikipedia source snapshot.

Run with: python -m unittest discover -s tests -v
These tests never connect to or change MariaDB.
"""

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path


SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "wiki_snapshot.json"


def utc_timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(
        timezone.utc
    )


class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with SNAPSHOT.open(encoding="utf-8") as source:
            cls.dataset = json.load(source)

    def test_six_distinct_articles(self):
        articles = self.dataset["articles"]
        self.assertEqual(len(articles), 6)
        self.assertEqual(len({int(a["article_id"]) for a in articles}), 6)
        self.assertEqual(len({a["title"] for a in articles}), 6)

    def test_seventy_two_unique_real_revisions(self):
        revisions = [r for a in self.dataset["articles"] for r in a["revisions"]]
        self.assertEqual(len(revisions), 72)
        self.assertEqual(len({int(r["revision_id"]) for r in revisions}), 72)

    def test_each_article_has_ordered_positive_validity_periods(self):
        cutoff = utc_timestamp(self.dataset["cutoff_utc"])
        for article in self.dataset["articles"]:
            with self.subTest(article=article["title"]):
                revisions = sorted(
                    article["revisions"],
                    key=lambda r: (utc_timestamp(r["timestamp"]), int(r["revision_id"])),
                )
                self.assertEqual(len(revisions), 12)
                times = [utc_timestamp(r["timestamp"]) for r in revisions]
                self.assertEqual(len(set(times)), len(times))
                self.assertLess(times[-1], cutoff)
                for earlier, later in zip(times, times[1:]):
                    self.assertLess(earlier, later)

    def test_revision_text_and_metadata_are_present(self):
        for article in self.dataset["articles"]:
            for revision in article["revisions"]:
                with self.subTest(revision=revision["revision_id"]):
                    self.assertTrue(revision["content"].strip())
                    self.assertTrue(revision["timestamp"].endswith("Z"))
                    self.assertIsInstance(revision["revision_id"], int)


if __name__ == "__main__":
    unittest.main()
