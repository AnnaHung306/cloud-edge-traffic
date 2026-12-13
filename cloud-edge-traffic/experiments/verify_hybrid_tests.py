"""Run the complete tests before native comparison and keep the exact source proof."""

import os
import re
import subprocess
import sys

from experiments.hybrid_matrix import OUT
from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH


def main():
    args = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-q"]
    result = subprocess.run(
        args,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    log = result.stdout + result.stderr
    (OUT / "unit-tests.log").write_text(log, encoding="utf-8")
    assert result.returncode == 0, log
    count = int(re.search(r"Ran (\d+) tests", log).group(1))
    atomic_json(
        OUT / "unit-tests.json",
        {
            "status": "passed",
            "source_hash": IMPLEMENTATION_HASH,
            "tests": count,
            "command": "python -B -m unittest discover -s tests -q",
            "log": "unit-tests.log",
        },
    )
    print("Full test suite passed", count, IMPLEMENTATION_HASH, flush=True)


if __name__ == "__main__":
    main()
