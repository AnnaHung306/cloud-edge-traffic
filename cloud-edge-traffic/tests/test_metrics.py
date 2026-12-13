import http.client
import threading
import time
import unittest

from services.common_http import JsonHandler, ServiceHTTPServer
from services.metrics import HttpMetrics


class HttpTimingTests(unittest.TestCase):
    def test_keepalive_idle_time_is_excluded_from_server_duration(self):
        class Handler(JsonHandler):
            def do_GET(self):
                self.send_json(200, {"ok": True})

        server = ServiceHTTPServer(("127.0.0.1", 0), Handler)
        server.metrics = HttpMetrics()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        try:
            client.request("GET", "/")
            client.getresponse().read()
            # Same persistent connection, with a clear idle interval between requests.
            time.sleep(0.3)
            client.request("GET", "/")
            client.getresponse().read()
            deadline = time.monotonic() + 1
            while server.metrics.total < 2 and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertEqual(server.metrics.total, 2)
            self.assertLess(server.metrics.snapshot()["p95_ms"], 150)
        finally:
            client.close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
