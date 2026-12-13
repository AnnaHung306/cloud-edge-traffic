"""Wait for audited results, then exercise the normal app and package local evidence."""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/peak"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(module, *args):
    subprocess.run([sys.executable, "-B", "-m", module, *args], cwd=ROOT, check=True)


def main():
    print("Waiting for audited 31-case report; normal browser acceptance follows", flush=True)
    deadline = time.monotonic() + 48 * 3600
    while True:
        study = read(OUT / "study.json")
        boundary = OUT / "capacity-boundary.json"
        if boundary.exists() and read(boundary)["status"] == "interrupted":
            raise RuntimeError("Capacity supplement stopped; inspect preserved diagnostics")
        if study["status"] == "interrupted":
            raise RuntimeError("Native study stopped; inspect preserved diagnostics")
        if study["status"] == "complete" and (OUT / "comparison.json").exists():
            assert read(OUT / "audit.json")["status"] == "passed"
            assert read(OUT / "comparison.json")["status"] == "complete"
            break
        assert time.monotonic() < deadline, "Observe the same native job before taking action"
        time.sleep(5)
    run("experiments.verify_peak_final")
    browser = read(OUT / "browser-final/verification.json")
    run("experiments.archive_source", *[item["run_id"] for item in browser["runs"]])
    run("experiments.pack_peak_protocol")
    run("experiments.pack_cloud_release", "--output", "results/peak/release")
    run("experiments.verify_cloud_release", "--output", "results/peak")
    print(
        "Normal browser and local release checks passed; inspect figures before delivery",
        flush=True,
    )


if __name__ == "__main__":
    main()
