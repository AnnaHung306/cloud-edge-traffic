"""Normal homepage -> genuine capped Linux worker -> SUMO -> saved history."""

import hashlib
import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from experiments.research_compute import CONTAINER, credentials, digest, get

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/research/final-browser"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"entry": "http://127.0.0.1:8080", "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: report["errors"].append(str(e)))
        page.goto(report["entry"])
        expect(page.locator("#start")).to_be_enabled(timeout=30000)
        comparison = page.request.get(report["entry"] + "/api/research").json()
        assert comparison["status"] == "complete" and not comparison["remote_cloud_measured"]
        page.locator("#read-research").click()
        for section in comparison["answers"]:
            expect(page.locator("#research-data")).to_contain_text(section["title"])
            for line in section["lines"]:
                expect(page.locator("#research-data")).to_contain_text(line)
        assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
        page.locator("#research-results").screenshot(path=str(OUT / "three-questions.png"))
        report["research_readback_sha256"] = digest(comparison)
        page.locator('[name="planner_location"]').select_option("container")
        page.locator('[name="incident_mode"]').select_option("off")
        for field, value in {
            "vehicles": "160",
            "seed": "57",
            "demand_seconds": "180",
            "max_seconds": "5400",
            "incident_seed": "777",
        }.items():
            page.locator(f'[name="{field}"]').fill(value)
        with page.expect_response(
            lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
        ) as response:
            page.locator("#start").click()
        assert response.value.status == 202
        rid = report["run_id"] = response.value.json()["run_id"]
        print("Started normal-page container-worker SUMO " + rid, flush=True)
        deadline = time.monotonic() + 1200
        while True:
            assert time.monotonic() < deadline
            state = page.request.get(report["entry"] + "/api/live").json()
            if state["status"] == "failed":
                raise RuntimeError(state["error"])
            if state["status"] == "completed":
                break
            page.wait_for_timeout(500)
        summary = json.loads((ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8"))
        assert summary["completed"] == 160
        assert (
            summary["physical_metrics"]["all_road_body_overlaps"]
            == summary["colliding_vehicle_events"]
            == 0
        )
        expect(page.locator("#eta-summary")).to_contain_text("160/160", timeout=15000)
        page.reload()
        row = page.locator(f'#runs tr[data-run="{rid}"]')
        expect(row).to_contain_text("容器worker")
        row.get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(rid)
        page.locator("#replay-range").press("End")
        page.locator("#read-cloud-history").click()
        expect(page.locator("#cloud-history-status")).to_contain_text("24 個路口", timeout=15000)
        page.locator("#city-coordination").screenshot(path=str(OUT / "container-native.png"))
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        stored = get(CONTAINER, "/compute/job?id=city-plan:" + rid, credentials()["CLOUD_API_KEY"])
        assert stored["status"] == "completed" and stored["metrics"]["cpu_quota_vcpu"] == 1
        report["worker_readback"] = {
            k: stored[k] for k in ("job_id", "worker", "metrics", "attempts")
        }
        native = json.loads((ROOT / "results/research/native.json").read_text(encoding="utf-8"))
        reference = next(r for r in native["runs"] if r["group"] == "q2-worker-configured")
        folder = ROOT / "results" / rid
        other = ROOT / "results" / reference["run_id"]
        assert (
            hashlib.sha256((folder / "od-requests.json").read_bytes()).hexdigest()
            == reference["demand_sha256"]
        )
        arrivals = lambda path: {
            v["vehicle_id"]: v["actual_arrival"]
            for v in json.loads((path / "journeys.json").read_text(encoding="utf-8"))["trips"]
        }
        assert arrivals(folder) == arrivals(other)
        report["same_actual_arrivals_after_monitoring_fix"] = True
        report.update(
            normal_form=True,
            container_cloud_saved_readback=True,
            mobile_no_overflow=True,
            summary=summary,
        )
        browser.close()
    assert not report["errors"]
    (OUT / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "Verified normal-page worker-backed native SUMO and saved container-cloud history",
        flush=True,
    )


if __name__ == "__main__":
    main()
