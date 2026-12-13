"""Read-only normal-page verification after refreshing measured figures and answers."""

import hashlib
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from experiments.peak_storage import atomic_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/peak/browser-final"
BASE = "http://127.0.0.1:8080"


def main():
    path = ROOT / "results/peak/comparison.json"
    comparison = json.loads(path.read_text(encoding="utf-8"))
    assert comparison["status"] == "complete" and comparison["runs"] == 31
    assert comparison["supplementary_runs"] == 2
    assert comparison["remote_cloud_measured"] is False
    figures = list((ROOT / "results/peak").glob("*.png"))
    assert len(figures) == 10
    evidence = {"entry": BASE, "page_errors": [], "starts_new_runs": False}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda error: evidence["page_errors"].append(str(error)))
        page.goto(BASE)
        assert page.request.get(BASE + "/api/peak-research").json() == comparison
        page.locator("#read-peak").click()
        for section in comparison["answers"]:
            expect(page.locator("#peak-data")).to_contain_text(section["title"])
            for line in section["lines"]:
                expect(page.locator("#peak-data")).to_contain_text(line)
        page.locator("#peak-research").screenshot(path=str(OUT / "final-answers.png"))
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
        browser.close()
    assert not evidence["page_errors"]
    evidence.update(
        status="passed",
        rendered_answer_sections=len(comparison["answers"]),
        supplementary_runs=2,
        mobile_no_overflow=True,
        reduced_motion=True,
        comparison_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        figure_sha256={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in figures},
    )
    atomic_json(OUT / "results-readback.json", evidence)
    print(
        "Refreshed six measured answers, two supplements, ten figures and mobile verified",
        flush=True,
    )


if __name__ == "__main__":
    main()
