"""Archive the frozen engine and the exact measurement/analysis protocol separately."""

import hashlib
import json
import zipfile
from pathlib import Path

from experiments.peak_sources import normalise_cloud_transport

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/peak"


def main():
    study = json.loads((OUT / "study.json").read_text(encoding="utf-8"))
    assert study["status"] == "complete", "Wait for the original native study"
    sources = {r["summary"]["implementation_hash"] for r in study["cases"]}
    assert len({r["calculation_fingerprint"] for r in study["cases"]}) == 1
    source = study["cases"][0]["summary"]["implementation_hash"]
    browser = json.loads((OUT / "browser-final/verification.json").read_text(encoding="utf-8"))
    validation_sources = {r["source_hash"] for r in browser["runs"]}
    assert len(validation_sources) == 1
    validation_source = next(iter(validation_sources))
    paths = [
        *(ROOT / "results/source" / (item + ".zip") for item in sorted(sources | validation_sources)),
        *sorted((ROOT / "experiments").glob("peak_*.py")),
        *sorted((ROOT / "experiments").glob("verify_peak_*.py")),
        ROOT / "experiments/pack_peak_protocol.py",
        ROOT / "experiments/research_native.py",
        ROOT / "experiments/audit_city.py",
        ROOT / "experiments/archive_source.py",
        ROOT / "experiments/pack_cloud_release.py",
        ROOT / "experiments/verify_cloud_release.py",
        ROOT / "requirements.txt",
        ROOT / "requirements-dev.txt",
        ROOT / "requirements-analysis.txt",
        ROOT / "docs/PEAK_EXPERIMENT_PROTOCOL.md",
        ROOT / "docs/PEAK_RESULTS.md",
        ROOT / "docs/PEAK_VALIDATION.md",
        ROOT / "docs/CLOUD_DEPLOYMENT.md",
        ROOT / "README.md",
        ROOT / "results/peak/development/capacity-boundary-plan.json",
        ROOT / "Start-ResearchCloud.ps1",
        ROOT / "Start-FlowLab.ps1",
        ROOT / "Start-RemoteCloud.ps1",
        ROOT / ".dockerignore",
        *sorted((ROOT / "tests").glob("*.py")),
        *(
            ROOT / "deploy" / name
            for name in (
                "Dockerfile.control",
                "Dockerfile.worker",
                "compose.cloud.yaml",
                "compose.research.yaml",
                "Caddyfile",
                "init_cloud_env.py",
            )
        ),
    ]
    contents = {str(p.relative_to(ROOT)).replace("\\", "/"): p.read_bytes() for p in paths}
    contents["REPRODUCING.md"] = (
        "# 重跑版本選擇\n\n"
        f"正式31場計算核心：results/source/{source}.zip。\n\n"
        f"最終正常網頁驗證版本：results/source/{validation_source}.zip。\n\n"
        "先解開本套件，再在新目錄解開所選來源ZIP。正式來源保留原31場計算；"
        "v5正式版本已包含回放、輸入檢查、16MB初始規劃入口及高密度物理修正；"
        "services、shared、simulation計算程式逐檔核對一致，來源ZIP保存完整檔案雜湊。"
        "tests目錄對應最終驗證版本，含新輸入檢查測試。\n\n"
        "Windows建立.venv並安裝requirements-analysis.txt，執行Start-ResearchCloud.ps1啟動本機服務。"
        "在另一個專案終端執行.venv/Scripts/python.exe -B -m experiments.peak_study，接著執行"
        "experiments.peak_audit、experiments.peak_boundary及experiments.peak_report。主實驗31場與登記的低負載補測需要實際運算時間。"
        "既有study.json會接續進度；新資料集使用--output results/peak-rerun-01。"
        "圖表工具目前使用Windows微軟正黑體。\n\n"
        "原始場次資料另存原專案results/<run_id>/，本套件只包含程式與協議；"
        "CPU與HTTP耗時依執行硬體量測，配對需求、路網與來源雜湊由工具核對。\n"
    ).encode()
    with (
        zipfile.ZipFile(ROOT / "results/source" / (source + ".zip")) as formal,
        zipfile.ZipFile(ROOT / "results/source" / (validation_source + ".zip")) as final,
    ):
        for name in formal.namelist():
            if name.startswith(("services/", "shared/", "simulation/")):
                before, after = formal.read(name), final.read(name)
                if name == "services/cloud/app.py":
                    before, after = normalise_cloud_transport(before), normalise_cloud_transport(after)
                assert before == after, name
    manifest = {
        "engine_source_hash": source,
        "formal_source_hashes": sorted(sources),
        "validation_source_hash": validation_source,
        "protocol": study["protocol"],
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()},
        "raw_results": "Original run folders remain outside this source-only archive",
    }
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    target = OUT / ("reproduction-" + digest[:16] + ".zip")
    if target.exists():
        with zipfile.ZipFile(target) as archive:
            assert json.loads(archive.read("protocol-manifest.json")) == manifest
    else:
        with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in contents.items():
                archive.writestr(name, data)
            archive.writestr("protocol-manifest.json", json.dumps(manifest, indent=2))
    with zipfile.ZipFile(target) as archive:
        for name, expected in manifest["files"].items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == expected
    receipt = {
        "archive": str(target.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        **manifest,
    }
    (OUT / "reproduction.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(receipt["archive"], flush=True)


if __name__ == "__main__":
    main()
