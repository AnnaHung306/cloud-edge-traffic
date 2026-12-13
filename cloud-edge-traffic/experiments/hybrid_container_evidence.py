"""Check only this local compose project's running code and resource limits."""

import hashlib
import json
import subprocess

from experiments.advance_matrix import ROOT
from experiments.hybrid_matrix import OUT
from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH, SOURCE_HASHES


def output(arguments):
    return subprocess.check_output(arguments, text=True, encoding="utf-8").strip()


def main():
    evidence = {
        "scope": "Local Docker only; no remote deployment",
        "source_hash": IMPLEMENTATION_HASH,
        "services": {},
    }
    files = [
        name.replace("\\", "/")
        for name in SOURCE_HASHES
        if name.startswith(("services/", "shared/", "services\\", "shared\\"))
    ]
    expected = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in files}
    for service in ("control", "worker"):
        container = output(
            [
                "docker",
                "compose",
                "--env-file",
                "work/research.env",
                "-f",
                "deploy/compose.research.yaml",
                "-p",
                "flowlab-cloud-research",
                "ps",
                "-q",
                service,
            ]
        )
        assert container and "\n" not in container
        info = json.loads(
            output(
                [
                    "docker",
                    "inspect",
                    "--format",
                    '{"image_id":{{json .Image}},"cpus":{{.HostConfig.NanoCpus}},"memory_bytes":{{.HostConfig.Memory}},"running":{{.State.Running}}}',
                    container,
                ]
            )
        )
        code = (
            "import json,hashlib;from pathlib import Path;print(json.dumps({n:hashlib.sha256(Path(n).read_bytes()).hexdigest() for n in "
            + repr(files)
            + "}))"
        )
        actual = json.loads(output(["docker", "exec", container, "python", "-c", code]))
        assert actual == expected, (service, "stale container source")
        assert info["running"] and info["cpus"] == 1_000_000_000
        evidence["services"][service] = {**info, "code_sha256": actual}
    evidence["status"] = "passed"
    atomic_json(OUT / "local-container-source.json", evidence)
    print("Local control and worker source matches frozen implementation")


if __name__ == "__main__":
    main()
