import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from watcher import process_games


class FakeConnection:
    """Small SQLite-shaped fake for testing first-run and duplicate behavior."""
    def __init__(self):
        self.rows = {}

    def execute(self, query, params=()):
        normalized = " ".join(query.split()).lower()
        if normalized.startswith("select not exists"):
            return FakeCursor(not self.rows)
        if normalized.startswith("select 1 from seen_games"):
            return FakeCursor((1,) if params[0] in self.rows else None)
        if normalized.startswith("insert or ignore into seen_games"):
            self.rows.setdefault(params[0], params[1])
            return FakeCursor(None)
        raise AssertionError(f"Unexpected SQL: {query}")

    def commit(self):
        pass


class FakeCursor:
    def __init__(self, value):
        self.value = value

    def fetchone(self):
        if isinstance(self.value, bool):
            return (int(self.value),)
        return self.value


class FilteringTests(unittest.TestCase):
    def test_quiet_first_run_records_baseline(self):
        import watcher
        original = watcher.INITIAL_NOTIFY
        watcher.INITIAL_NOTIFY = False
        try:
            db = FakeConnection()
            process_games(db, [{"id": 1, "title": "Example"}])
            self.assertIn("1", db.rows)
        finally:
            watcher.INITIAL_NOTIFY = original


if __name__ == "__main__":
    unittest.main()
