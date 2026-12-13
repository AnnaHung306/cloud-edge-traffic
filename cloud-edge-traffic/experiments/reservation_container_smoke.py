"""Exercise the normal form and real Linux worker after the startup migration."""

import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from experiments.archive_source import archive
from experiments.peak_storage import atomic_json
from experiments.peak_worker_evidence import worker_plan_evidence
from simulation.runner import IMPLEMENTATION_HASH

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement/browser"
BASE = "http://127.0.0.1:8080"


def main():
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE)
        expect(page.locator("#start")).to_be_enabled()
        for field, value in {
            "network": "city24",
            "mode": "reservation",
            "planner_location": "container",
            "reservation_policy": "convoy",
            "receiving_policy": "physical",
            "safety_profile": "merge_safe",
            "lane_recovery": "legal_detour",
            "demand_profile": "commute_day",
            "incident_mode": "off",
        }.items():
            page.locator(f'[name="{field}"]').select_option(value)
        for field, value in {
            "vehicles": "48",
            "seed": "76",
            "demand_seconds": "300",
            "max_seconds": "1800",
            "incident_seed": "777",
        }.items():
            page.locator(f'[name="{field}"]').fill(value)
        page.locator('[name="outage"]').set_checked(False)
        with page.expect_response(
            lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
        ) as response:
            page.locator("#start").click()
        assert response.value.status == 202
        rid = response.value.json()["run_id"]
        print("Normal container-worker form " + rid, flush=True)
        for _ in range(1200):
            state = page.request.get(BASE + "/api/live").json()
            assert state["run_id"] == rid and state["status"] != "failed", state.get("error")
            if state["status"] == "completed":
                break
            page.wait_for_timeout(500)
        else:
            raise AssertionError("Container native run did not complete")
        summary = json.loads((ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8"))
        assert summary["implementation_hash"] == IMPLEMENTATION_HASH
        assert summary["completed"] == 48 and summary["unfinished"] == summary["not_inserted"] == 0
        assert summary["signal_lights"] == 0
        for key in (
            "colliding_vehicle_events",
            "body_overlap_events",
            "teleports",
            "acceleration_violations",
            "unauthorized_entries",
            "control_failures",
            "region_failures",
            "cloud_failures",
        ):
            assert summary.get(key, 0) == 0, key
        assert summary["physical_metrics"]["all_road_body_overlaps"] == 0
        assert summary["physical_metrics"]["braking_limit_violations"] == 0
        assert "could not finish continuous lane change" not in (
            ROOT / "results" / rid / "sumo.log"
        ).read_text(encoding="utf-8")
        expect(page.locator("#eta-summary")).to_contain_text("48/48")
        page.locator("#read-cloud-history").click()
        expect(page.locator("#cloud-history-status")).to_contain_text("24 個路口", timeout=15000)
        page.reload()
        saved = page.locator(f'#runs tr[data-run="{rid}"]')
        expect(saved).to_contain_text("容器worker")
        saved.get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(rid)
        browser.close()
    assert not errors
    worker = worker_plan_evidence(
        {"run_id": rid, "summary": summary}, OUT / "container-worker-plan.json"
    )
    archive(rid)
    atomic_json(
        OUT / "container-verification.json",
        {
            "status": "passed",
            "source_hash": IMPLEMENTATION_HASH,
            "run_id": rid,
            "completed": 48,
            "signal_lights": 0,
            "normal_form_and_saved_replay": True,
            "container_cloud_history_reread": True,
            "page_errors": errors,
            "worker": worker,
        },
    )
    print(
        "Actual container worker output equals all48 native SUMO routes; normal replay verified",
        flush=True,
    )


if __name__ == "__main__":
    main()
