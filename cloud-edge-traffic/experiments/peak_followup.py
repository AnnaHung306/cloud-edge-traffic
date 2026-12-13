"""Wait for the same resumable study, then audit and analyse without competing SUMO."""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    print(
        "Waiting for the 31-case study; audit and analysis begin after native runs finish",
        flush=True,
    )
    deadline = time.monotonic() + 48 * 3600
    while True:
        path = ROOT / "results/peak/study.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["status"] == "interrupted":
            raise RuntimeError("Study contains a failed run; inspect the preserved diagnostic")
        if data["status"] == "complete":
            break
        assert time.monotonic() < deadline, (
            "Observe the same study process before taking further action"
        )
        time.sleep(5)
    subprocess.run([sys.executable, "-B", "-m", "experiments.peak_audit"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "-B", "-m", "experiments.peak_boundary"], cwd=ROOT, check=True)
    subprocess.run(["python", "-B", "-m", "experiments.peak_report"], cwd=ROOT, check=True)
    print("31-case audit and report completed; final normal-browser acceptance remains", flush=True)


if __name__ == "__main__":
    main()
