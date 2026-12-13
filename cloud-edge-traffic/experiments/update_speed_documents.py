"""Convert active human-readable material without rewriting native SUMO observations."""

import json
import shutil
from pathlib import Path

from experiments.presentation_units import speed_text

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work/speed-unit"
DELIVERY = ROOT / "deliverables/雲邊交通專題_簡報與報告"


def main():
    candidates = [ROOT / "README.md"]
    candidates += list((ROOT / "docs").rglob("*.md"))
    candidates += list((ROOT / "results").rglob("*.md"))
    candidates += [p for p in DELIVERY.iterdir() if p.suffix in (".md", ".html", ".json")]
    candidates += [
        ROOT / "experiments" / name
        for name in (
            "advance_report.py",
            "audit_random_incidents.py",
            "peak_report.py",
            "report_autonomous.py",
            "report_city.py",
            "reservation_report.py",
            "build_academic_deliverables.py",
            "build_academic_report.py",
            "report_realism.py",
            "incident_review_report.py",
        )
    ]
    changes = []
    for path in candidates:
        before = path.read_text(encoding="utf-8")
        after = speed_text(before)
        if after == before:
            continue
        rel = path.relative_to(ROOT)
        backup = WORK / "originals" / rel
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            shutil.copy2(path, backup)
        path.write_text(after, encoding="utf-8", newline="")
        changes.append(str(rel))
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "document-conversions.json").write_text(
        json.dumps(
            {
                "unit": "km/hr",
                "native_factor": 3.6,
                "files": sorted(
                    str(p.relative_to(WORK / "originals"))
                    for p in (WORK / "originals").rglob("*")
                    if p.is_file()
                ),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps(changes, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
