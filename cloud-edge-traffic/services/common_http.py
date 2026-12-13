from __future__ import annotations

import json
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class ServiceHTTPServer(ThreadingHTTPServer):
    request_queue_size = 256
    daemon_threads = True

    def get_request(self):
        connection, address = super().get_request()
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return connection, address


class JsonHandler(BaseHTTPRequestHandler):
    server_version = "CloudEdgeTraffic/0.1"
    protocol_version = "HTTP/1.1"

    def parse_request(self):
        # A keep-alive connection can sit idle before its next request line arrives.
        # Measure active request processing, excluding that idle interval.
        self._request_start = time.perf_counter()
        return super().parse_request()

    def read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        if length > getattr(self, "max_body_bytes", 2_000_000):
            raise ValueError("request too large")
        value = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(value, dict):
            raise TypeError("JSON object required")
        return value

    def handle_one_request(self):
        self._request_start = time.perf_counter()
        self._response_status = None
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            # A browser may cancel a persistent connection while the next header is read.
            self.close_connection = True
        finally:
            metrics = getattr(self.server, "metrics", None)
            if (
                metrics is not None
                and self._response_status is not None
                and getattr(self, "path", "") != "/metrics"
            ):
                metrics.observe(time.perf_counter() - self._request_start, self._response_status)

    def send_response(self, code, message=None):
        self._response_status = code
        super().send_response(code, message)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_json(self, status: int, value: Any) -> None:
        body = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.write_body(body)

    def send_text(
        self, status: int, value: str, content_type: str = "text/plain; charset=utf-8"
    ) -> None:
        body = value.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.write_body(body)

    def write_body(self, body: bytes) -> None:
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # A refreshed/closed browser no longer consumes this response.
            self._response_status = 499

    def log_message(self, format: str, *args: object) -> None:
        return
