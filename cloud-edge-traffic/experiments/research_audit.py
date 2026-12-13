"""Independent native-journey joins, provenance and durable-worker result readback."""

import hashlib
import json
import tarfile
import zipfile
from pathlib import Path

from experiments.archive_source import archive
from experiments.audit_city import audit
from experiments.research_compute import CONTAINER, credentials, digest, get

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/research"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    native, compute = read(OUT / "native.json"), read(OUT / "compute.json")
    assert native["status"] == compute["status"] == "complete"
    assert len(native["runs"]) == 13
    checks = []
    for row in native["runs"]:
        s = row["summary"]
        assert s["cloud_failures"] == s["region_failures"] == 0
        assert s["completed"] == 160 and not s["unfinished"] and not s["not_inserted"]
        report = audit(row["run_id"])
        assert (
            hashlib.sha256(
                (ROOT / "results" / row["run_id"] / "od-requests.json").read_bytes()
            ).hexdigest()
            == row["demand_sha256"]
        )
        checks.append({k: report[k] for k in ("run_id", "completed", "all_checks_passed")})
        print("Native independent audit " + row["run_id"], flush=True)
    assert len({r["summary"]["implementation_hash"] for r in native["runs"]}) == 1
    first = native["runs"][0]
    config = read(ROOT / "results" / first["run_id"] / "config.json")
    source = ROOT / "results/source" / (config["implementation_hash"] + ".zip")
    if not source.exists():
        source = archive(first["run_id"])
    with zipfile.ZipFile(source) as snapshot:
        saved = json.loads(snapshot.read("source-manifest.json"))
        assert saved == config["source_sha256"]
        for name, digest_value in saved.items():
            assert (
                hashlib.sha256(snapshot.read(name.replace("\\", "/"))).hexdigest() == digest_value
            )
    placement = next(r for r in native["runs"] if r["group"] == "q2-worker-configured")
    assert all(placement["placement_checks"].values())
    assert len(compute["component"]) == 60 and len(compute["update_replay"]) == 45
    assert len(compute["scaling"]) == 15
    records = [item for batch in compute["scaling"] for item in batch["records"]]
    assert len(records) == len({r["job_id"] for r in records}) == 180
    key = credentials()["CLOUD_API_KEY"]
    for row in records:
        stored = get(CONTAINER, "/compute/job?id=" + row["job_id"], key)
        assert stored["status"] == "completed" and stored["attempts"] == 1
        assert stored["worker"] == row["worker"]
        assert digest(stored["result"]) == row["output_hash"]
    package = read(OUT / "release/manifest.json")
    release = OUT / "release" / package["file"]
    assert hashlib.sha256(release.read_bytes()).hexdigest() == package["sha256"]
    with tarfile.open(release) as tar:
        assert set(tar.getnames()) == set(package["files"])
        assert all(
            hashlib.sha256(tar.extractfile(n).read()).hexdigest() == h
            for n, h in package["files"].items()
        )
    result = {
        "status": "passed",
        "native": checks,
        "source_archive": source.name,
        "placement_same_assignments_and_arrivals": True,
        "durable_compute_results_reread": len(records),
        "compute_retries": 0,
        "component_samples": 60,
        "update_samples": 45,
        "release_sha256": package["sha256"],
        "remote_cloud_verified": False,
    }
    (OUT / "audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("All research evidence joins and durable readback passed", flush=True)


if __name__ == "__main__":
    main()
