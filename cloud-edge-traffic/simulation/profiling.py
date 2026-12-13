"""Exclusive top-level wall-clock stages, separate from parallel request-duration sums."""

import time
from collections import Counter
from contextlib import contextmanager


class StageProfile:
    def __init__(self):
        self.seconds, self.calls = Counter(), Counter()

    @contextmanager
    def measure(self, name):
        start = time.perf_counter()
        try:
            yield
        finally:
            self.seconds[name] += time.perf_counter() - start
            self.calls[name] += 1

    def summary(self, wall):
        return {
            "wall_seconds": {k: round(v, 6) for k, v in self.seconds.items()},
            "calls": dict(self.calls),
            "other_wall_seconds": round(wall - sum(self.seconds.values()), 6),
            "scope": "non-overlapping simulation-loop stages; setup reported separately",
        }
