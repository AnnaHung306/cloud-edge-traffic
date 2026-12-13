"""Package frozen code, exact baseline inputs and measurement scripts without secrets."""

import hashlib
import json
import zipfile
from pathlib import Path

from experiments.reservation_sources import verify_sources

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"


def main():
    read = lambda p: json.loads(p.read_text(encoding="utf-8"))
    study, browser = read(OUT / "study.json"), read(OUT / "browser/verification.json")
    assert study["status"] == "complete" and browser["status"] == "passed"
    formal, final = study["source_hash"], browser["source_hash"]
    source_checks = verify_sources(study)
    paths = [
        ROOT / "results/source" / (s + ".zip")
        for s in {
            formal,
            final,
            "c6d291d8e751806b016272d1b922cd6666bf36fefd9b979a45ff6f333b44a12c",
            read(OUT / "native-retry-counterexample.json")["source_hash"],
            *[r["summary"]["implementation_hash"] for r in study["cases"]],
        }
    ]
    paths += list((ROOT / "experiments").glob("reservation_*.py"))
    paths += [
        ROOT / "experiments" / name
        for name in (
            "verify_reservation_improvement.py",
            "pack_reservation_study.py",
            "archive_source.py",
            "audit_city.py",
            "peak_audit.py",
            "peak_sources.py",
            "peak_storage.py",
            "peak_study.py",
            "peak_worker_evidence.py",
            "research_native.py",
            "run_experiment.py",
        )
    ]
    paths += list((ROOT / "tests").glob("*.py"))
    paths += [
        OUT / name
        for name in (
            "native-retry-counterexample.json",
            "development-v7-native-retry.json",
            "development-v8-host-interruption.json",
            "development-v8-runtime-interruption.json",
            "development-v8-cloud-deadline.json",
        )
    ]
    paths += [
        OUT / name
        for name in (
            "paired-commute.png",
            "bottleneck-ablation.png",
            "heavy-backlog.png",
            "metrics.csv",
            "paired-arrivals.csv",
            "cloud-766-fixture.json",
        )
    ]
    paths += [
        OUT / "browser" / name
        for name in (
            "normal-form.png",
            "measured-comparison.png",
            "improved-city.png",
            "vehicle-command.png",
            "actual-flow.png",
            "merge-command.png",
            "safe-merge.png",
        )
    ]
    paths += [
        ROOT / name
        for name in (
            "requirements.txt",
            "requirements-dev.txt",
            "requirements-analysis.txt",
            "pyproject.toml",
            "Start-ResearchCloud.ps1",
            "Start-FlowLab.ps1",
            ".dockerignore",
            "docs/RESERVATION_IMPROVEMENT.md",
            "docs/RESERVATION_EXPERIMENT_PROTOCOL.md",
            "docs/RESERVATION_VALIDATION.md",
            "results/peak/study.json",
        )
    ]
    paths += [
        ROOT / "deploy" / name
        for name in (
            "Dockerfile.control",
            "Dockerfile.worker",
            "compose.cloud.yaml",
            "compose.research.yaml",
            "Caddyfile",
            "init_cloud_env.py",
            "prepare_research_db.py",
            "migrations/001_city_history_index.sql",
        )
    ]
    baseline_ids = {r["paired_original_run"] for r in study["cases"]}
    old = read(ROOT / "results/peak/study.json")["cases"]
    baseline_ids.update(
        r["run_id"] for r in old if r["group"] == "commute" and r["config"]["mode"] == "reservation"
    )
    baseline_ids.add(next(r["run_id"] for r in old if r["case_id"] == "20-capacity"))
    for rid in baseline_ids:
        paths += [
            ROOT / "results" / rid / name
            for name in ("od-requests.json", "demand.rou.xml", "journeys.json")
        ]
    heavy_id = next(r["run_id"] for r in old if r["case_id"] == "20-capacity")
    paths.append(ROOT / "results" / heavy_id / "flow-series.ndjson")
    missing = [str(p.relative_to(ROOT)) for p in paths if not p.is_file()]
    assert not missing, ("Reproduction inputs must be complete", missing)
    files = {str(p.relative_to(ROOT)).replace("\\", "/"): p.read_bytes() for p in paths}
    files["REPRODUCING.md"] = (
        "# 重跑逐車預約瓶頸比較\n\n"
        f"在新的獨立資料夾解開本套件，再解開results/source/{formal}.zip到同一根目錄。"
        "建立Python環境並安裝requirements-analysis.txt，執行Start-ResearchCloud.ps1啟動本機正常入口。"
        "執行python -B -m experiments.reservation_study，完成後依序執行experiments.reservation_audit及experiments.reservation_report。"
        "這會執行18場真實SUMO；原始基準需求與路線已附，新增場次會產生自己的原始資料。\n\n"
        "原版study.json保持於results/peak供逐筆配對；本輪完成索引存於records，避免新重跑直接跳過場次。"
        "原始大檔仍在原專案results/<run_id>，本套件不重複打包所有原生輸出。\n\n"
        f"最終網頁驗證版本為results/source/{final}.zip，各場來源列於records/study.json。"
        "v8與v9只有城市雲未採用的搜尋計算不同；車端、路側與安全檔逐位元核對，17場完整雲端回應等價證據保存在records/cloud-equivalence.json。"
        "圖表使用Windows微軟正黑體，Chrome正常入口驗證另需本機Chrome。\n"
    ).encode()
    for name in (
        "study.json",
        "audit.json",
        "bottleneck-evidence.json",
        "comparison.json",
        "unit-tests.json",
        "unit-tests-v8.json",
        "unit-tests-v9-before-index.json",
        "environment.json",
        "visual-review.json",
        "cloud-equivalence.json",
        "cloud-deadline-profile.txt",
        "cloud-history-query.json",
        "cloud-indexed-http-load.json",
        "browser/verification-before-history-index.json",
        "browser/verification.json",
        "browser/container-verification.json",
        "browser/container-worker-plan.json",
    ):
        files["records/" + name] = (OUT / name).read_bytes()
    with (
        zipfile.ZipFile(ROOT / "results/source" / (formal + ".zip")) as a,
        zipfile.ZipFile(ROOT / "results/source" / (final + ".zip")) as b,
    ):
        for name in a.namelist():
            if name.startswith(("services/", "shared/", "simulation/")):
                assert a.read(name) == b.read(name), name
    manifest = {
        "delivery_source": formal,
        "browser_source": final,
        "delivery_and_browser_core_files_identical": True,
        "formal_source_hashes": source_checks["source_hashes"],
        "source_checks": source_checks,
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    }
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    target = OUT / ("reproduction-" + digest[:16] + ".zip")
    if not target.exists():
        with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as z:
            for name, data in files.items():
                z.writestr(name, data)
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
    with zipfile.ZipFile(target) as z:
        assert z.testzip() is None
        for name, data in files.items():
            assert z.read(name) == data
    receipt = {
        "archive": str(target.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        **manifest,
    }
    (OUT / "reproduction.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    index_path = OUT / "README.md"
    index = index_path.read_text(encoding="utf-8").split("\n## 本機重跑套件\n")[0]
    index_path.write_text(
        index
        + "\n## 本機重跑套件\n\n"
        + f"[下載本機ZIP]({target.name})・[檔案SHA-256與清單](reproduction.json)\n\n"
        + "套件包含凍結來源、原始配對需求、測試／分析程式、部署遷移與操作證據；原生大檔保留在原專案results/<run_id>。\n",
        encoding="utf-8",
    )
    print(receipt["archive"], flush=True)


if __name__ == "__main__":
    main()
