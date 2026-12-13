"""Validate local release/configuration without creating remote resources."""

import argparse
import hashlib
import json
import os
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/research"


def command(args):
    run = subprocess.run(
        args,
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "TRAFFIC_CLOUD_HOST": "traffic.example.edu"},
    )
    assert run.returncode == 0, run.stderr
    return {"exit_code": run.returncode, "output": run.stdout + run.stderr}


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="results/research")
    args = parser.parse_args()
    OUT = (ROOT / args.output).resolve()
    if not OUT.is_relative_to((ROOT / "results").resolve()) or OUT == ROOT / "results":
        parser.error("--output must be a dedicated subfolder under results")
    manifest = json.loads((OUT / "release/manifest.json").read_text(encoding="utf-8"))
    path = OUT / "release" / manifest["file"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest["sha256"]
    with tarfile.open(path) as tar:
        assert set(tar.getnames()) == set(manifest["files"])
        for name, digest in manifest["files"].items():
            assert hashlib.sha256(tar.extractfile(name).read()).hexdigest() == digest
            assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest
    results = {"release_sha256": manifest["sha256"], "members_verified": len(manifest["files"])}
    results["compose"] = command(
        [
            "docker",
            "compose",
            "--env-file",
            "work/research.env",
            "-f",
            "deploy/compose.cloud.yaml",
            "config",
            "--quiet",
        ]
    )
    results["gateway"] = command(
        [
            "docker",
            "run",
            "--rm",
            "--name",
            "flowlab-cloud-config-check",
            "--network",
            "none",
            "--cpus",
            "0.5",
            "--memory",
            "128m",
            "-e",
            "TRAFFIC_CLOUD_HOST=traffic.example.edu",
            "-v",
            str(ROOT / "deploy/Caddyfile") + ":/etc/caddy/Caddyfile:ro",
            "caddy:2@sha256:4851e54a46b206517c574821bb5cc67f170d2156041e9fbc4c9193b45e84a75b",
            "caddy",
            "validate",
            "--config",
            "/etc/caddy/Caddyfile",
            "--adapter",
            "caddyfile",
        ]
    )
    results.update(
        remote_cloud_deployed=False,
        public_dns_and_tls_verified=False,
        scope="local release hashes, Compose schema and offline Caddy configuration",
    )
    (OUT / "release-verification.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("Verified package, Compose and offline gateway; remote resources unchanged", flush=True)


if __name__ == "__main__":
    main()
