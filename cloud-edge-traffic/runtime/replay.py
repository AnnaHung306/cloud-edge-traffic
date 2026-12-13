"""Seek one native frame without loading an entire large experiment into RAM."""

import json
from threading import Lock


class ReplayStore:
    def __init__(self):
        self.indices = {}
        self.lock = Lock()

    def read(self, path, index):
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
        key = str(path)
        with self.lock:
            cached = self.indices.get(key)
            if cached is None or cached[0] != signature:
                offsets = []
                with path.open("rb") as source:
                    while True:
                        offset = source.tell()
                        if not source.readline():
                            break
                        offsets.append(offset)
                if len(self.indices) >= 8:
                    self.indices.pop(next(iter(self.indices)))
                self.indices[key] = (signature, offsets)
            offsets = self.indices[key][1]
        if not offsets:
            return None, 0
        with path.open("rb") as source:
            source.seek(offsets[min(max(0, index), len(offsets) - 1)])
            return json.loads(source.readline()), len(offsets)
