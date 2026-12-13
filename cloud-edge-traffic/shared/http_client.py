"""Small measured JSON client for local service-to-service requests."""

import http.client
import io
import json
import threading
import time
import urllib.error
from urllib.parse import urlsplit

_local = threading.local()


def post_json(url, body, timeout=3, headers=None):
    start = time.perf_counter()
    parsed = urlsplit(url)
    key = (parsed.scheme, parsed.netloc)
    connections = getattr(_local, "connections", None)
    if connections is None:
        _local.connections = connections = {}
    if key not in connections:
        kind = (
            http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        )
        connections[key] = kind(parsed.netloc, timeout=timeout)
    connection = connections[key]
    connection.timeout = timeout
    if connection.sock is not None:
        connection.sock.settimeout(timeout)
    try:
        connection.request(
            "POST",
            parsed.path,
            body=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        response = connection.getresponse()
        payload = response.read()
        if response.status >= 400:
            raise urllib.error.HTTPError(
                url, response.status, response.reason, response.headers, io.BytesIO(payload)
            )
        result = json.loads(payload)
    except (OSError, http.client.HTTPException):
        connection.close()
        connections.pop(key, None)
        raise
    return result, (time.perf_counter() - start) * 1000
