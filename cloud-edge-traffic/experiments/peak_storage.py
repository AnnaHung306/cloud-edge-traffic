"""Atomic research checkpoints with bounded Windows sharing-violation retries."""

import json
import time
from pathlib import Path


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    for attempt in range(30):
        try:
            temporary.replace(path)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33) or attempt == 29:
                error.add_note(
                    "Atomic checkpoint was preserved; inspect the existing target and .tmp before resuming."
                )
                raise
            time.sleep(min(0.05 * (attempt + 1), 0.5))
