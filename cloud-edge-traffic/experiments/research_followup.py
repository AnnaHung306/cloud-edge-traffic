"""Continue this experiment run after native traffic finishes, without concurrent load."""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    deadline = time.monotonic() + 7200
    print("Waiting for native experiment suite before performance measurements", flush=True)
    while True:
        try:
            data = json.loads((ROOT / "results/research/native.json").read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            time.sleep(0.1)
            continue
        if data.get("errors"):
            raise RuntimeError("Native suite contains an error; performance suite stopped")
        if data["status"] == "complete":
            break
        assert time.monotonic() < deadline, "native suite deadline exceeded"
        time.sleep(5)
    if not any(r["group"] == "q2-worker-configured" for r in data["runs"]):
        subprocess.run(
            [sys.executable, "-B", "experiments/research_placement.py"], cwd=ROOT, check=True
        )
    subprocess.run([sys.executable, "-B", "experiments/research_compute.py"], cwd=ROOT, check=True)
    subprocess.run(["python", "-B", "experiments/research_report.py"], cwd=ROOT, check=True)
    print("Native placement, compute scaling and measured report completed", flush=True)


if __name__ == "__main__":
    main()
