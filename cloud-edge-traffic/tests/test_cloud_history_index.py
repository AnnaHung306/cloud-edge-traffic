import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from deploy.prepare_research_db import prepare
from services.cloud.app import CloudState


class CloudHistoryIndexTests(unittest.TestCase):
    def test_index_preserves_saved_history_and_uses_bounded_lookup(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cloud.db"
            state = CloudState(str(path), "test")
            for n in range(40):
                state.record_event(
                    {
                        "event_type": "city_global_plan",
                        "run_id": str(n % 2),
                        "version": n,
                        "junctions": {"J01": {"queue": n}},
                    }
                )
            expected = state.city_history("1")
            migration = prepare(path)
            self.assertEqual(migration["events_preserved"], 40)
            self.assertEqual(state.city_history("1"), expected)
            self.assertEqual(expected["stored_updates"], 20)
            self.assertEqual([row["version"] for row in expected["items"]], list(range(39, 20, -2)))
            with closing(sqlite3.connect(path)) as connection:
                plan = connection.execute(
                    "EXPLAIN QUERY PLAN SELECT COUNT(*) FROM events WHERE event_type='city_global_plan' AND json_extract(payload, '$.run_id')=?",
                    ("1",),
                ).fetchall()
            self.assertIn("events_type_run_id", str(plan))
            self.assertNotIn("SCAN events", str(plan))

    def test_fresh_database_migration_is_idempotent_and_durable(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested/cloud.db"
            self.assertEqual(prepare(path)["events_preserved"], 0)
            state = CloudState(str(path), "test")
            state.record_event({"event_type": "city_global_plan", "run_id": "r", "version": 7})
            self.assertEqual(prepare(path)["events_preserved"], 1)
            self.assertEqual(
                CloudState(str(path), "test").city_history("r")["items"][0]["version"], 7
            )
