"""Sequential native measurements; stop on any real test or browser failure."""

import os
import subprocess
import sys


def main():
    steps = [
        ["experiments.hybrid_container_evidence"],
        ["experiments.verify_hybrid_browser"],
        ["experiments.verify_hybrid_browser", "--container-control"],
        ["experiments.hybrid_matrix", "--case", "surge-local"],
        ["experiments.hybrid_matrix", "--case", "surge-reservation"],
        ["experiments.hybrid_matrix"],
        ["experiments.hybrid_analysis"],
        ["experiments.verify_hybrid_browser", "--matrix-only"],
    ]
    for step in steps:
        print("VERIFY", " ".join(step), flush=True)
        subprocess.run(
            [sys.executable, "-B", "-m", *step], check=True, env={**os.environ, "PYTHONUTF8": "1"}
        )


if __name__ == "__main__":
    main()
