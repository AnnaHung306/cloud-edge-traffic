"""Keep the exact local code required to rerun a recorded random experiment."""

import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def archive(run_id):
    config = json.loads((ROOT / "results" / run_id / "config.json").read_text(encoding="utf-8"))
    sources = {}
    for name, digest in config["source_sha256"].items():
        relative = name.replace("\\", "/")
        content = (ROOT / relative).read_bytes()
        assert hashlib.sha256(content).hexdigest() == digest, relative
        sources[relative] = content
    folder = ROOT / "results/source"
    folder.mkdir(exist_ok=True)
    path = folder / (config["implementation_hash"] + ".zip")
    if not path.exists():
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as output:
            for name, content in sources.items():
                output.writestr(name, content)
            for name in ("requirements.txt", "requirements-dev.txt"):
                output.write(ROOT / name, name)
            output.writestr("source-manifest.json", json.dumps(config["source_sha256"], indent=2))
    with zipfile.ZipFile(path) as saved:
        assert saved.testzip() is None
        for name, content in sources.items():
            assert saved.read(name) == content
    with zipfile.ZipFile(path, "a", compression=zipfile.ZIP_DEFLATED) as saved:
        if "web/vendor/LICENSE" not in saved.namelist():
            saved.write(ROOT / "web/vendor/LICENSE", "web/vendor/LICENSE")
    print(path, flush=True)
    return path


if __name__ == "__main__":
    for name in sys.argv[1:]:
        archive(name)
