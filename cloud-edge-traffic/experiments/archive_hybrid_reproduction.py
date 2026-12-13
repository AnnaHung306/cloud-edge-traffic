"""Archive the exact implementation plus analysis and tests, excluding secrets/raw GB logs."""

import hashlib
import json
import zipfile

from experiments.advance_matrix import ROOT, read
from experiments.hybrid_matrix import OUT
from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH, SOURCE_HASHES


def main():
    study = read(OUT / "study.json")
    assert study["status"] == "complete" and study["source_hash"] == IMPLEMENTATION_HASH
    files = {ROOT / name for name in SOURCE_HASHES}
    for folder in ("experiments", "tests"):
        files.update((ROOT / folder).rglob("*.py"))
    for pattern in ("requirements*.txt", "Dockerfile*", "Start-*.ps1"):
        files.update(ROOT.glob(pattern))
    files.update(
        [
            ROOT / "README.md",
            ROOT / "docs/HYBRID_PROTOCOL.md",
            ROOT / "deploy/compose.research.yaml",
            ROOT / "docker-compose.yml",
        ]
    )
    # Explicit code/config allowlist: never include work/research.env or cloud data.
    files.update(
        p
        for p in (ROOT / "deploy").rglob("*")
        if p.is_file()
        and (p.suffix in (".yaml", ".yml", ".toml", ".md") or p.name.startswith("Dockerfile"))
    )
    hashes = {
        str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(files)
    }
    manifest = {
        "source_hash": IMPLEMENTATION_HASH,
        "files": hashes,
        "native_runs": [r["run_id"] for r in study["cases"]],
        "raw_data": "Native results/<run_id>/ remain alongside the workspace; excluded from this code archive.",
    }
    dest = OUT / "reproduction.zip"
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in hashes:
            archive.write(ROOT / name, name)
        archive.writestr(
            "REPRODUCTION-MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2)
        )
    with zipfile.ZipFile(dest) as archive:
        assert archive.testzip() is None
        assert all(hashlib.sha256(archive.read(n)).hexdigest() == h for n, h in hashes.items())
    atomic_json(
        OUT / "reproduction.json",
        {
            "status": "passed",
            **manifest,
            "archive": dest.name,
            "archive_sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
        },
    )
    print("Verified reproduction archive", len(hashes), "files", dest.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
