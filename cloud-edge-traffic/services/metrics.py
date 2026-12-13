"""Bounded, thread-safe HTTP measurements, with Prometheus histogram export."""

import math
from collections import deque
from threading import RLock


class HttpMetrics:
    def __init__(self):
        self.lock = RLock()
        self.samples = deque(maxlen=20000)
        self.total = self.errors = 0
        self.sum_seconds = 0.0
        self.bounds = (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 5)
        self.buckets = [0] * len(self.bounds)

    def observe(self, seconds, status):
        with self.lock:
            self.total += 1
            self.errors += int(status >= 500)
            self.sum_seconds += seconds
            self.samples.append(seconds * 1000)
            for i, bound in enumerate(self.bounds):
                self.buckets[i] += int(seconds <= bound)

    def snapshot(self):
        with self.lock:
            values = sorted(self.samples)

            def q(p):
                return round(values[max(0, math.ceil(len(values) * p) - 1)], 3) if values else None

            return {
                "requests": self.total,
                "server_errors": self.errors,
                "p50_ms": q(0.5),
                "p95_ms": q(0.95),
                "p99_ms": q(0.99),
                "sample_count": len(values),
            }

    def prometheus(self):
        with self.lock:
            lines = ["# TYPE http_request_duration_seconds histogram"]
            lines += [
                f'http_request_duration_seconds_bucket{{le="{b}"}} {v}'
                for b, v in zip(self.bounds, self.buckets)
            ]
            lines += [
                f'http_request_duration_seconds_bucket{{le="+Inf"}} {self.total}',
                f"http_request_duration_seconds_sum {self.sum_seconds}",
                f"http_request_duration_seconds_count {self.total}",
                f"http_server_errors_total {self.errors}",
            ]
            return "\n".join(lines) + "\n"
