import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from services.cloud.app import CloudState, build_handler
from services.cloud.city import CityPlanner
from services.cloud.jobs import JobConflict, JobStore
from services.common_http import ServiceHTTPServer
from services.compute.tasks import execute
from simulation.city.link import PlanLink


def demand():
    return {
        "run_id": "compute-test",
        "edge_model": {
            "e": {
                "length": 100,
                "speed": 10,
                "lanes": 1,
                "target": "D",
                "next": [],
                "region": "RA",
                "to_region": None,
            }
        },
        "regions": {},
        "coordination": "global",
        "trips": [
            {
                "vehicle_id": "v1",
                "requested_departure": 0,
                "candidates": [{"edges": ["e"], "nodes": ["S", "D"]}],
            }
        ],
    }


class ComputeTests(unittest.TestCase):
    def test_worker_result_equals_inline_and_can_restore_real_city_state(self):
        body = demand()
        direct = CityPlanner().initialise(body)
        result = execute("initial_route_plan", body)
        restored = CityPlanner()
        self.assertEqual(direct, result)
        self.assertEqual(restored.install_initial(body, result), direct)
        self.assertEqual(restored.trips["v1"]["first_eta"], direct["assignments"][0]["first_eta"])

    def test_city_batch_is_one_commit_and_saves_latest_rescue_state(self):
        initial = demand()
        reports = {
            str(i): {
                "run_id": initial["run_id"],
                "intersection_id": str(i),
                "simulation_time": 10,
                "incidents": [{"incident_id": "i", "status": "repairing", "edge": "e"}],
            }
            for i in range(24)
        }
        body = {
            "run_id": initial["run_id"],
            "simulation_time": 10,
            "roads": {},
            "junctions": reports,
            "vehicles": [],
            "incidents": [{"incident_id": "i", "status": "cleared", "edge": "e"}],
        }
        with tempfile.TemporaryDirectory() as folder:
            state = CloudState(str(Path(folder) / "cloud.db"), "test")
            state.city.initialise(initial)
            expected = CityPlanner()
            expected.initialise(initial)
            statements = []
            connect = state._connect

            def traced_connect():
                connection = connect()
                connection.set_trace_callback(statements.append)
                return connection

            with patch.object(state, "_connect", traced_connect):
                result = state.city_report(body)
            self.assertEqual(result, expected.update(body))
            self.assertEqual(sum(s == "COMMIT" for s in statements), 1)
            self.assertEqual(len(state.intersections()), 24)
            self.assertEqual(state.rescue_requests(initial["run_id"])[0]["status"], "cleared")
            self.assertEqual(state.city_history(initial["run_id"])["stored_updates"], 1)
            with closing(state._connect()) as connection:
                self.assertEqual(
                    connection.execute(
                        "SELECT count(*) FROM events WHERE event_type='junction_congestion'"
                    ).fetchone()[0],
                    24,
                )

    def test_durable_idempotency_and_exactly_one_concurrent_claim(self):
        with tempfile.TemporaryDirectory() as folder:
            database = str(Path(folder) / "jobs.db")
            store = JobStore(database)
            job = {"job_id": "one", "task": "initial_route_plan", "input": demand()}
            store.submit(job)
            store.submit(job)
            with self.assertRaises(JobConflict):
                store.submit({**job, "input": {**demand(), "run_id": "different"}})
            with ThreadPoolExecutor(max_workers=8) as pool:
                claims = list(
                    pool.map(lambda i: store.claim({"worker_id": str(i)})["job"], range(8))
                )
            claimed = [c for c in claims if c]
            self.assertEqual(len(claimed), 1)
            completion = {
                "job_id": "one",
                "lease_token": claimed[0]["lease_token"],
                "result": {"ok": True},
            }
            self.assertFalse(store.complete(completion)["duplicate"])
            self.assertTrue(store.complete(completion)["duplicate"])
            self.assertEqual(JobStore(database).get("one")["result"], {"ok": True})

    def test_lost_worker_is_requeued_and_old_result_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            store = JobStore(str(Path(folder) / "jobs.db"), lease_seconds=0.01)
            store.submit({"job_id": "lost", "task": "initial_route_plan", "input": demand()})
            first = store.claim({"worker_id": "first"})["job"]
            time.sleep(0.02)
            second = store.claim({"worker_id": "second"})["job"]
            self.assertEqual(first["job_id"], second["job_id"])
            with self.assertRaises(JobConflict):
                store.complete({"job_id": "lost", "lease_token": first["lease_token"]})

    def test_delayed_plan_waits_and_expired_plan_never_becomes_active(self):
        link = PlanLink(2)
        link.send(10, {"version": 1, "valid_until": 25})
        self.assertEqual(link.receive(11.5), ([], []))
        self.assertEqual(link.receive(12)[0][0]["version"], 1)
        link = PlanLink(20)
        link.send(10, {"version": 1, "valid_until": 25})
        ready, expired = link.receive(30)
        self.assertEqual(ready, [])
        self.assertEqual(len(expired), 1)
        measured = PlanLink(0)
        measured.send(10, {"version": 2, "valid_until": 25}, measured_seconds=0.12)
        self.assertEqual(measured.receive(10.49), ([], []))
        self.assertEqual(measured.receive(10.5)[0][0]["version"], 2)

    def test_cloud_and_worker_http_roles_are_separate(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(
                os.environ,
                {
                    "CLOUD_API_KEY": "test-client",
                    "WORKER_API_KEY": "test-worker",
                    "PLANNING_BACKEND": "inline",
                },
            ),
        ):
            state = CloudState(str(Path(folder) / "cloud.db"), "test")
            server = ServiceHTTPServer(("127.0.0.1", 0), build_handler(state))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"

            def post(path, value, key):
                req = urllib.request.Request(
                    base + path,
                    data=json.dumps(value).encode(),
                    headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req) as response:
                    return json.load(response)

            try:
                large_initial = {**demand(), "transport_padding": "x" * 2_010_000}
                self.assertGreater(len(json.dumps(large_initial).encode()), 2_000_000)
                self.assertEqual(
                    post("/city/plan", large_initial, "test-client"),
                    CityPlanner().initialise(demand()),
                )
                with self.assertRaises(urllib.error.HTTPError) as error:
                    post("/compute/jobs", {}, "test-worker")
                self.assertEqual(error.exception.code, 401)
                post(
                    "/compute/jobs",
                    {"job_id": "http", "task": "initial_route_plan", "input": demand()},
                    "test-client",
                )
                with self.assertRaises(urllib.error.HTTPError) as error:
                    post("/compute/claim", {"worker_id": "w"}, "test-client")
                self.assertEqual(error.exception.code, 401)
                claim = post("/compute/claim", {"worker_id": "w"}, "test-worker")["job"]
                post(
                    "/compute/complete",
                    {
                        "job_id": "http",
                        "lease_token": claim["lease_token"],
                        "result": execute(claim["task"], claim["input"]),
                    },
                    "test-worker",
                )
                self.assertEqual(state.jobs.get("http")["status"], "completed")
            finally:
                server.shutdown()
                server.server_close()
                thread.join()
