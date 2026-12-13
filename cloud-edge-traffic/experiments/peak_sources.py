"""Verify paired calculation code while recording the bounded HTTP ingress fix."""

import ast
import hashlib
import json
import zipfile
from pathlib import Path

from experiments.archive_source import archive

ROOT = Path(__file__).resolve().parents[1]


def normalise_cloud_transport(content):
    tree = ast.parse(content)
    assignments = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Attribute) and target.attr == "max_body_bytes"
            for target in node.targets
        )
    ]
    assert len(assignments) == 1
    node = assignments[0]
    allowed = [
        '16_000_000 if self.path.startswith("/compute/") else 2_000_000',
        '16_000_000 if self.path.startswith("/compute/") or self.path == "/city/plan" else 2_000_000',
    ]
    assert ast.dump(node.value) in [
        ast.dump(ast.parse(value, mode="eval").body) for value in allowed
    ]
    node.value = ast.Constant(value="RECORDED_CITY_PLAN_INGRESS_BOUND")
    return ast.dump(tree, include_attributes=False).encode()


def verify_source(row):
    config = json.loads(
        (ROOT / "results" / row["run_id"] / "config.json").read_text(encoding="utf-8")
    )
    source = config["implementation_hash"]
    path = ROOT / "results/source" / (source + ".zip")
    if not path.exists():
        archive(row["run_id"])
    core = {}
    with zipfile.ZipFile(path) as snapshot:
        hashes = config["source_sha256"]
        assert hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest() == source
        assert json.loads(snapshot.read("source-manifest.json")) == hashes
        for name, digest in hashes.items():
            name = name.replace("\\", "/")
            content = snapshot.read(name)
            assert hashlib.sha256(content).hexdigest() == digest, name
            if name.startswith(("services/", "shared/", "simulation/")):
                if name == "services/cloud/app.py":
                    content = normalise_cloud_transport(content)
                core[name] = hashlib.sha256(content).hexdigest()
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()
