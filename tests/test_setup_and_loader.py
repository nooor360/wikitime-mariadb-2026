"""Exercise setup and import safeguards without contacting MariaDB or Docker."""

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts import bootstrap_wikitime as bootstrap
from scripts import load_wikipedia as loader
from scripts import quickstart


class LoaderTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = {
            "cutoff_utc": "2020-01-03T00:00:00Z",
            "articles": [{"article_id": 1, "title": "Example / test",
                          "revisions": [self.revision(2, 2), self.revision(1, 1)]}],
        }
        self.connection = MagicMock()
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = None
        self.output = io.StringIO()
        for patcher in (
            patch.object(loader, "load_dataset", return_value=self.snapshot),
            patch.object(loader.pymysql, "connect", return_value=self.connection),
            patch.dict(os.environ, {"WIKITIME_DB_PASSWORD": "test-only",
                                    "WIKITIME_DB_PORT": "3308"}),
            redirect_stdout(self.output),
        ):
            self.enterContext(patcher)

    @staticmethod
    def revision(revision_id, day):
        return {"revision_id": revision_id,
                "timestamp": f"2020-01-{day:02d}T00:00:00Z",
                "editor_name": "editor", "edit_comment": "comment",
                "content": f"revision {revision_id}"}

    def inserted_values(self):
        return [call.args[1] for call in self.cursor.execute.call_args_list
                if "INSERT INTO wiki_revisions" in call.args[0]]

    def test_timezone_offsets_normalize_to_utc(self):
        for value in ("2020-01-01T00:00:00Z", "2020-01-01T01:00:00+01:00",
                      "2019-12-31T19:00:00-05:00"):
            with self.subTest(value=value):
                self.assertEqual(loader.parse_timestamp(value), datetime(2020, 1, 1))
        self.assertEqual(loader.parse_timestamp("2020-01-01T00:00:00.123456Z"),
                         datetime(2020, 1, 1, 0, 0, 0, 123456))

    def test_invalid_or_naive_timestamp_rejected(self):
        for value in ("2020-01-01T00:00:00", "2020-01-01", "not-a-date"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                loader.parse_timestamp(value)

    def test_import_sorts_revisions_and_uses_exclusive_cutoff(self):
        loader.main()
        values = self.inserted_values()
        self.assertEqual([row[0] for row in values], [1, 2])
        self.assertEqual(values[0][-2:], (datetime(2020, 1, 1), datetime(2020, 1, 2)))
        self.assertEqual(values[1][-2:], (datetime(2020, 1, 2), datetime(2020, 1, 3)))
        loader.pymysql.connect.assert_called_once()
        self.assertEqual(loader.pymysql.connect.call_args.kwargs["port"], 3308)
        self.assertFalse(loader.pymysql.connect.call_args.kwargs["autocommit"])
        self.cursor.execute.assert_any_call("SET time_zone = '+00:00'")
        article = next(c.args[1] for c in self.cursor.execute.call_args_list
                       if "INSERT INTO wiki_articles" in c.args[0])
        self.assertEqual(article[2], "https://en.wikipedia.org/wiki/Example_%2F_test")
        self.connection.commit.assert_called_once_with()
        self.connection.rollback.assert_not_called()
        self.connection.close.assert_called_once_with()
        self.assertIn("New revisions: 2", self.output.getvalue())

    def test_identical_existing_revisions_are_not_inserted(self):
        self.cursor.fetchone.side_effect = [
            (1, "editor", "comment", "revision 1", datetime(2020, 1, 1), datetime(2020, 1, 2)),
            (1, "editor", "comment", "revision 2", datetime(2020, 1, 2), datetime(2020, 1, 3)),
        ]
        loader.main()
        self.assertEqual(self.inserted_values(), [])
        self.assertIn("Already present: 2", self.output.getvalue())
        self.connection.commit.assert_called_once_with()
        self.connection.close.assert_called_once_with()

    def test_conflicting_existing_revision_rolls_back(self):
        self.cursor.fetchone.side_effect = [None, ("different",)]
        with self.assertRaisesRegex(ValueError, "Existing revision differs"):
            loader.main()
        self.assertEqual(len(self.inserted_values()), 1)
        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_called_once_with()
        self.connection.close.assert_called_once_with()

    def test_zero_duration_periods_are_skipped(self):
        self.snapshot["articles"][0]["revisions"] += [self.revision(3, 2), self.revision(4, 3)]
        loader.main()
        self.assertEqual([row[0] for row in self.inserted_values()], [1, 3])
        self.assertIn("Zero-length periods skipped: 2", self.output.getvalue())

    def test_future_revisions_cannot_extend_snapshot_cutoff(self):
        self.snapshot["articles"][0]["revisions"] += [
            self.revision(4, 5), self.revision(3, 4),
        ]
        loader.main()
        values = self.inserted_values()
        self.assertEqual([row[0] for row in values], [1, 2])
        self.assertEqual(values[-1][-2:],
                         (datetime(2020, 1, 2), datetime(2020, 1, 3)))
        self.connection.commit.assert_called_once_with()

    def test_no_revisions_at_or_after_exclusive_cutoff_are_inserted(self):
        self.snapshot["articles"][0]["revisions"] = [
            self.revision(3, 3), self.revision(4, 4),
        ]
        loader.main()
        self.assertEqual(self.inserted_values(), [])
        self.connection.commit.assert_called_once_with()

    def test_invalid_revision_timestamp_rolls_back(self):
        self.snapshot["articles"][0]["revisions"][0]["timestamp"] = "2020-01-02T00:00:00"
        with self.assertRaisesRegex(ValueError, "timezone"):
            loader.main()
        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_called_once_with()
        self.connection.close.assert_called_once_with()

    def test_invalid_cutoff_never_connects(self):
        self.snapshot["cutoff_utc"] = "2020-01-03T00:00:00"
        with self.assertRaisesRegex(ValueError, "timezone"):
            loader.main()
        loader.pymysql.connect.assert_not_called()

    def test_sql_failure_rolls_back_and_closes(self):
        self.cursor.execute.side_effect = RuntimeError("controlled SQL failure")
        with self.assertRaisesRegex(RuntimeError, "controlled SQL failure"):
            loader.main()
        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_called_once_with()
        self.connection.close.assert_called_once_with()

    def test_commit_failure_rolls_back_and_closes(self):
        self.connection.commit.side_effect = RuntimeError("controlled commit failure")
        with self.assertRaisesRegex(RuntimeError, "controlled commit failure"):
            loader.main()
        self.connection.rollback.assert_called_once_with()
        self.connection.close.assert_called_once_with()


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.dict(os.environ, {"WIKITIME_DB_PASSWORD": "test-only"}))

    def test_missing_password_stops_before_connecting(self):
        with patch.dict(os.environ, {"WIKITIME_DB_PASSWORD": ""}), \
                patch.object(bootstrap, "db_connection") as connect:
            with self.assertRaisesRegex(SystemExit, "Configure WIKITIME_DB_PASSWORD"):
                bootstrap.main()
            connect.assert_not_called()

    def test_existing_schema_is_preserved(self):
        with patch.object(bootstrap, "table_exists", return_value=True), \
                patch.object(bootstrap, "run_sql_file") as run_sql:
            bootstrap.ensure_schema(self.connection)
            run_sql.assert_not_called()

    def test_missing_schema_after_creation_is_rejected(self):
        with patch.object(bootstrap, "table_exists", return_value=False), \
                patch.object(bootstrap, "run_sql_file") as run_sql:
            with self.assertRaisesRegex(RuntimeError, "not created"):
                bootstrap.ensure_schema(self.connection)
            run_sql.assert_called_once_with(self.connection, "02_bitemporal_schema.sql")

    def test_snapshot_count_mismatch_is_rejected(self):
        with patch.object(bootstrap, "query_one", side_effect=[(6,), (71,)]):
            with self.assertRaisesRegex(RuntimeError, "Snapshot counts differ"):
                bootstrap.verify_snapshot(self.connection)

    def test_unexpected_lab_editor_is_not_overwritten(self):
        with patch.object(bootstrap, "table_exists", return_value=True), \
                patch.object(bootstrap, "query_one", return_value=("unexpected",)), \
                patch.object(bootstrap, "run_sql_file") as run_sql:
            with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                bootstrap.ensure_correction_lab(self.connection)
            run_sql.assert_not_called()

    def test_schema_failure_closes_connection_and_stops_import(self):
        with patch.object(bootstrap, "db_connection", return_value=self.connection), \
                patch.object(bootstrap, "ensure_schema", side_effect=RuntimeError("schema failure")), \
                patch.object(bootstrap, "import_snapshot") as import_snapshot:
            with self.assertRaisesRegex(RuntimeError, "schema failure"):
                bootstrap.main()
            self.connection.close.assert_called_once_with()
            import_snapshot.assert_not_called()

    def test_post_import_failure_closes_both_connections(self):
        second = MagicMock()
        with patch.object(bootstrap, "db_connection", side_effect=[self.connection, second]), \
                patch.object(bootstrap, "ensure_schema"), \
                patch.object(bootstrap, "import_snapshot"), \
                patch.object(bootstrap, "verify_snapshot", side_effect=RuntimeError("count failure")), \
                patch.object(bootstrap, "ensure_correction_lab") as lab:
            with self.assertRaisesRegex(RuntimeError, "count failure"):
                bootstrap.main()
            self.connection.close.assert_called_once_with()
            second.close.assert_called_once_with()
            lab.assert_not_called()


class QuickstartTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(quickstart, "ROOT", self.root))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_private_env_created_and_existing_file_preserved(self):
        quickstart.ensure_private_env()
        path = self.root / ".env"
        original = path.read_text()
        values = dict(line.split("=", 1) for line in original.splitlines())
        self.assertEqual(len(values["MARIADB_ROOT_PASSWORD"]), 48)
        self.assertEqual(len(values["WIKITIME_DB_PASSWORD"]), 48)
        self.assertNotEqual(values["MARIADB_ROOT_PASSWORD"], values["WIKITIME_DB_PASSWORD"])
        self.assertEqual(values["WIKITIME_DB_PORT"], "3307")
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        quickstart.ensure_private_env()
        self.assertEqual(path.read_text(), original)

    def test_invalid_app_port_stops_before_docker(self):
        with patch("sys.argv", ["quickstart.py", "--app-port", "0"]), \
                patch.object(quickstart, "run") as run, redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as failure:
                quickstart.main()
            self.assertEqual(failure.exception.code, 2)
            run.assert_not_called()

    def test_docker_failure_stops_before_credentials_creation(self):
        with patch("sys.argv", ["quickstart.py", "--check"]), \
                patch.object(quickstart, "run", side_effect=subprocess.CalledProcessError(1, "docker")):
            with self.assertRaises(subprocess.CalledProcessError):
                quickstart.main()
            self.assertFalse((self.root / ".env").exists())

    def test_check_mode_bootstraps_twice_without_launch(self):
        python = self.root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        python.parent.mkdir(parents=True)
        python.touch()
        with patch("sys.argv", ["quickstart.py", "--check"]), \
                patch.object(quickstart, "run") as run:
            quickstart.main()
            commands = [c.args for c in run.call_args_list]
            self.assertEqual(commands.count((str(python), "scripts/bootstrap_wikitime.py")), 2)
            self.assertIn((str(python), "-m", "unittest", "discover", "-s", "tests", "-v"), commands)
            self.assertFalse(any("streamlit" in command for command in commands))

    def test_failed_setup_command_does_not_continue(self):
        with patch.object(quickstart.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "docker")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                quickstart.run("docker", "info")
            run.assert_called_once_with(("docker", "info"), cwd=self.root, check=True)


if __name__ == "__main__":
    unittest.main()
