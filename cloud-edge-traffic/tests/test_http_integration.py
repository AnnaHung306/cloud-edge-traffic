import json
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from services.cloud.app import CloudState
from services.cloud.app import build_handler as build_cloud_handler
from services.edge.app import EdgeState
from services.edge.app import build_handler as build_edge_handler


class HttpIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.cloud_state = CloudState(str(Path(cls.temp_dir.name) / "cloud.db"), "test-secret")
        cls.cloud_server = ThreadingHTTPServer(
            ("127.0.0.1", 0), build_cloud_handler(cls.cloud_state)
        )
        cls.cloud_url = f"http://127.0.0.1:{cls.cloud_server.server_port}"
        cls.edge_state = EdgeState("I-HTTP", cls.cloud_url, "test-secret")
        cls.edge_server = ThreadingHTTPServer(("127.0.0.1", 0), build_edge_handler(cls.edge_state))
        cls.edge_url = f"http://127.0.0.1:{cls.edge_server.server_port}"
        cls.threads = [
            threading.Thread(target=cls.cloud_server.serve_forever, daemon=True),
            threading.Thread(target=cls.edge_server.serve_forever, daemon=True),
        ]
        for thread in cls.threads:
            thread.start()
        cls.edge_state.heartbeat()

    @classmethod
    def tearDownClass(cls):
        cls.edge_server.shutdown()
        cls.cloud_server.shutdown()
        cls.edge_server.server_close()
        cls.cloud_server.server_close()
        cls.temp_dir.cleanup()

    def get_json(self, url):
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status, json.loads(response.read())

    def post_json(self, url, value):
        request = urllib.request.Request(
            url,
            data=json.dumps(value).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status, json.loads(response.read())

    def test_cloud_and_edge_health_and_registration(self):
        _, cloud = self.get_json(f"{self.cloud_url}/health")
        _, edge = self.get_json(f"{self.edge_url}/health")
        _, intersections = self.get_json(f"{self.cloud_url}/intersections")
        self.assertEqual(cloud["status"], "healthy")
        self.assertEqual(edge["intersection_id"], "I-HTTP")
        self.assertTrue(edge["cloud_connected"])
        self.assertEqual(intersections["items"][0]["intersection_id"], "I-HTTP")

    def test_vehicle_can_reserve_over_http(self):
        now = int(time.time() * 1000)
        status, decision = self.post_json(
            f"{self.edge_url}/reserve",
            {
                "message_id": "http-message-1",
                "vehicle_id": "http-vehicle-1",
                "intersection_id": "I-HTTP",
                "movement": "N_S",
                "earliest_arrival_ms": now + 500,
                "latest_arrival_ms": now + 5000,
                "duration_ms": 900,
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(decision["accepted"])
        self.assertEqual(decision["mode"], "cloud-edge")
        _, snapshot = self.get_json(f"{self.edge_url}/state")
        self.assertTrue(snapshot["active_slots"])
        self.assertIsInstance(snapshot["active_slots"][0]["zones"], list)

    def test_invalid_json_body_returns_400(self):
        request = urllib.request.Request(
            self.edge_url + "/reserve", data=b"[]", headers={"Content-Type": "application/json"}
        )
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request)
        self.assertEqual(error.exception.code, 400)

    def test_token_issuer_requires_server_authorization(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post_json(
                self.cloud_url + "/emergency/token",
                {"vehicle_id": "any", "intersection_ids": ["I-HTTP"]},
            )
        self.assertEqual(error.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
