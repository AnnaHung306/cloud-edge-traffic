"""Apply durable, idempotent cloud database indexes before starting services."""

import argparse
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from services.cloud.app import CloudState


def prepare(database):
    # Reuse the application's schema initializer; no duplicate baseline schema.
    # This schema-only object never starts a server or issues credentials.
    CloudState(str(database), "")
    sql = (Path(__file__).parent / "migrations/001_city_history_index.sql").read_text(
        encoding="utf-8"
    )
    start = time.perf_counter()
    with closing(sqlite3.connect(database, timeout=30)) as connection, connection:
        before = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        connection.executescript(sql)
        after = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert before == after, "Index migration must preserve every event"
        indexes = [row[1] for row in connection.execute("PRAGMA index_list(events)")]
    assert "events_type_run_id" in indexes
    return {
        "migration": "001_city_history_index",
        "events_preserved": after,
        "seconds": time.perf_counter() - start,
        "index": "events_type_run_id",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", default=os.getenv("DATABASE_PATH", "data/cloud.db"))
    parser.add_argument("--serve", action="store_true")
    args, forwarded = parser.parse_known_args()
    if forwarded and not args.serve:
        parser.error("Unknown migration arguments: " + " ".join(forwarded))
    print(prepare(args.database), flush=True)
    if args.serve:
        os.execv(
            sys.executable,
            [
                sys.executable,
                "-B",
                "-m",
                "services.cloud.app",
                "--database",
                args.database,
                *forwarded,
            ],
        )


if __name__ == "__main__":
    main()
