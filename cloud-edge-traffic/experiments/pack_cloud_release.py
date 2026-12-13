"""Create an upload-ready, credential-free control/worker release without publishing."""

import argparse
import hashlib
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/research/release"


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="results/research/release")
    args = parser.parse_args()
    OUT = (ROOT / args.output).resolve()
    if not OUT.is_relative_to((ROOT / "results").resolve()) or OUT == ROOT / "results":
        parser.error("--output must be a dedicated subfolder under results")
    OUT.mkdir(parents=True, exist_ok=True)
    files = [p for part in ("services", "shared") for p in (ROOT / part).rglob("*.py")]
    files.extend(
        ROOT / "deploy" / name
        for name in (
            "Dockerfile.control",
            "Dockerfile.worker",
            "compose.cloud.yaml",
            "Caddyfile",
            "init_cloud_env.py",
        )
    )
    files.append(ROOT / ".dockerignore")
    sources = {
        str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(files)
    }
    path = OUT / "cloud-edge-control.tar.gz"
    with tarfile.open(path, "w:gz") as archive:
        for p in sorted(files):
            archive.add(p, arcname=str(p.relative_to(ROOT)).replace("\\", "/"), recursive=False)
    with tarfile.open(path, "r:gz") as archive:
        assert set(archive.getnames()) == set(sources)
        for member in archive:
            assert (
                member.isfile()
                and not member.name.startswith("/")
                and ".." not in Path(member.name).parts
            )
            assert (
                hashlib.sha256(archive.extractfile(member).read()).hexdigest()
                == sources[member.name]
            )
    manifest = {
        "file": path.name,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "files": sources,
        "scope": "control, worker and deploy files only; no credentials, datasets, report images or local environment",
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"Packaged {len(files)} files, {path.stat().st_size} bytes, SHA256 {manifest['sha256']}",
        flush=True,
    )


if __name__ == "__main__":
    main()
