"""Single-writer durable broker with atomic leases for independently scalable workers."""

import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import closing


class JobConflict(ValueError):
    pass


class JobStore:
    def __init__(self, database, lease_seconds=60):
        self.database, self.lease_seconds = database, lease_seconds
        with closing(self.connect()) as c, c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
                CREATE TABLE IF NOT EXISTS compute_jobs (
                  job_id TEXT PRIMARY KEY, digest TEXT NOT NULL, task TEXT NOT NULL,
                  payload TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
                  started REAL, finished REAL, worker TEXT, lease_token TEXT,
                  lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0,
                  result TEXT, metrics TEXT, error TEXT);
                CREATE INDEX IF NOT EXISTS compute_queue ON compute_jobs(status, created);
                CREATE TABLE IF NOT EXISTS compute_workers (
                  worker_id TEXT PRIMARY KEY, seen REAL NOT NULL, metadata TEXT NOT NULL);
            """)

    def connect(self):
        c = sqlite3.connect(self.database, timeout=20)
        c.row_factory = sqlite3.Row
        return c

    def submit(self, body):
        job_id = str(body["job_id"])
        if not job_id or len(job_id) > 160 or body["task"] != "initial_route_plan":
            raise ValueError("invalid compute task")
        payload = json.dumps(body["input"], sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256((body["task"] + payload).encode()).hexdigest()
        with closing(self.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            previous = c.execute(
                "SELECT digest FROM compute_jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if previous:
                if previous["digest"] != digest:
                    raise JobConflict("job id already has different input")
            else:
                c.execute(
                    "INSERT INTO compute_jobs(job_id,digest,task,payload,status,created) VALUES (?,?,?,?,?,?)",
                    (job_id, digest, body["task"], payload, "queued", time.time()),
                )
        return self.get(job_id)

    def get(self, job_id):
        with closing(self.connect()) as c:
            row = c.execute(
                "SELECT job_id,digest,task,status,created,started,finished,worker,lease_until,attempts,result,metrics,error FROM compute_jobs WHERE job_id=?",
                (job_id,),
            ).fetchone()
        if row is None:
            raise KeyError("job not found")
        item = dict(row)
        for field in ("result", "metrics"):
            item[field] = json.loads(item[field]) if item[field] else None
        return item

    def claim(self, body):
        worker = str(body["worker_id"])
        now = time.time()
        with closing(self.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            c.execute(
                "INSERT INTO compute_workers VALUES (?,?,?) ON CONFLICT(worker_id) DO UPDATE SET seen=excluded.seen,metadata=excluded.metadata",
                (worker, now, json.dumps(body.get("metadata", {}))),
            )
            c.execute(
                "UPDATE compute_jobs SET status=CASE WHEN attempts<3 THEN 'queued' ELSE 'failed' END, error='worker lease expired' WHERE status='running' AND lease_until<?",
                (now,),
            )
            row = c.execute(
                "SELECT * FROM compute_jobs WHERE status='queued' ORDER BY created,job_id LIMIT 1"
            ).fetchone()
            if row is None:
                return {"job": None}
            token = secrets.token_hex(16)
            c.execute(
                "UPDATE compute_jobs SET status='running',worker=?,lease_token=?,lease_until=?,started=?,attempts=attempts+1 WHERE job_id=?",
                (worker, token, now + self.lease_seconds, now, row["job_id"]),
            )
        return {
            "job": {
                "job_id": row["job_id"],
                "task": row["task"],
                "input": json.loads(row["payload"]),
                "lease_token": token,
                "lease_seconds": self.lease_seconds,
            }
        }

    def complete(self, body):
        now = time.time()
        with closing(self.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                "SELECT status,lease_token,lease_until FROM compute_jobs WHERE job_id=?",
                (body["job_id"],),
            ).fetchone()
            if row is None or row["lease_token"] != body["lease_token"]:
                raise JobConflict("invalid or replaced worker lease")
            if row["status"] == "completed":
                return {"accepted": True, "duplicate": True}
            if row["status"] != "running" or row["lease_until"] < now:
                raise JobConflict("worker lease expired")
            c.execute(
                "UPDATE compute_jobs SET status=?,finished=?,result=?,metrics=?,error=? WHERE job_id=?",
                (
                    "failed" if body.get("error") else "completed",
                    now,
                    json.dumps(body.get("result"), separators=(",", ":")),
                    json.dumps(body.get("metrics", {})),
                    body.get("error"),
                    body["job_id"],
                ),
            )
        return {"accepted": True, "duplicate": False}

    def status(self):
        with closing(self.connect()) as c:
            counts = {
                r["status"]: r["n"]
                for r in c.execute("SELECT status,COUNT(*) n FROM compute_jobs GROUP BY status")
            }
            workers = [
                dict(r)
                for r in c.execute(
                    "SELECT worker_id,seen,metadata FROM compute_workers WHERE seen>?",
                    (time.time() - 10,),
                )
            ]
        for w in workers:
            w["metadata"] = json.loads(w["metadata"])
        return {"counts": counts, "workers": workers, "broker": "single-writer-sqlite-leases"}
