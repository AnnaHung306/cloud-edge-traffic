"""After native study completion, run independent audit and normal-product verification."""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    path = ROOT / "results/reservation-improvement/study.json"
    print(
        "Waiting for frozen18-case native study before audit and browser verification", flush=True
    )
    while True:
        study = json.loads(path.read_text(encoding="utf-8"))
        if study["status"] == "complete":
            assert len(study["cases"]) == 18
            break
        assert study["status"] == "running", "Study stopped; inspect preserved diagnostics"
        time.sleep(5)
    for module in ("reservation_audit", "reservation_report", "verify_reservation_improvement"):
        subprocess.run([sys.executable, "-B", "-m", "experiments." + module], cwd=ROOT, check=True)
    evidence = json.loads((path.parent / "browser/verification.json").read_text(encoding="utf-8"))
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "experiments.archive_source",
            *[r["run_id"] for r in evidence["runs"]],
        ],
        cwd=ROOT,
        check=True,
    )
    print(
        "Native audit, report and actual normal product verified; inspect figures before delivery",
        flush=True,
    )


if __name__ == "__main__":
    main()
