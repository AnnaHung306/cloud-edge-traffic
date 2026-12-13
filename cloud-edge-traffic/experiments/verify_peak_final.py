"""Normal form, real SUMO, saved peak replay, actual cloud endpoint and results."""

import hashlib
import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from simulation.runner import IMPLEMENTATION_HASH

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/peak/browser-final"
BASE = "http://127.0.0.1:8080"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    study = read(ROOT / "results/peak/study.json")
    assert study["status"] == "complete"
    assert read(ROOT / "results/peak/audit.json")["status"] == "passed"
    OUT.mkdir(exist_ok=True)
    evidence = {"entry": BASE, "page_errors": [], "runs": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: evidence["page_errors"].append(str(e)))
        page.goto(BASE)
        comparison = page.request.get(BASE + "/api/peak-research").json()
        assert comparison["status"] == "complete" and comparison["runs"] == 31
        page.locator("#read-peak").click()
        for section in comparison["answers"]:
            expect(page.locator("#peak-data")).to_contain_text(section["title"])
            for line in section["lines"]:
                expect(page.locator("#peak-data")).to_contain_text(line)
        page.locator("#peak-research").screenshot(path=str(OUT / "measured-answers.png"))
        for mode, location, planner in (
            ("fixed", "edge", "host"),
            ("local", "edge", "host"),
            ("reservation", "edge", "host"),
            ("reservation", "cloud", "container"),
        ):
            expect(page.locator("#start")).to_be_enabled(timeout=30000)
            page.locator('[name="mode"]').select_option(mode)
            page.locator('[name="demand_profile"]').select_option("commute_day")
            expect(page.locator('[name="traffic_pattern"]')).to_be_disabled()
            expect(page.locator("#demand-scope")).to_contain_text("住宅")
            page.locator('[name="control_location"]').select_option(location)
            page.locator('[name="planner_location"]').select_option(planner)
            page.locator('[name="scheduling"]').select_option("demand_aware")
            page.locator('[name="incident_mode"]').select_option("off")
            for field, value in {
                "vehicles": "48",
                "seed": "75",
                "demand_seconds": "300",
                "max_seconds": "1800",
                "incident_seed": "777",
            }.items():
                page.locator(f'[name="{field}"]').fill(value)
            with page.expect_response(
                lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
            ) as response:
                page.locator("#start").click()
            assert response.value.status == 202
            accepted = response.value.json()
            rid = accepted["run_id"]
            assert accepted["config"]["control_location"] == location
            print("Normal form " + mode + " " + location + " " + rid, flush=True)
            deadline = time.monotonic() + 1200
            while True:
                state = page.request.get(BASE + "/api/live").json()
                if state["status"] == "failed":
                    raise RuntimeError(state["error"])
                if state["status"] == "completed":
                    break
                assert time.monotonic() < deadline
                page.wait_for_timeout(500)
            summary = read(ROOT / "results" / rid / "summary.json")
            assert (
                summary["completed"] == 48 and summary["implementation_hash"] == IMPLEMENTATION_HASH
            ), "Restart the normal app before final verification"
            for key in (
                "colliding_vehicle_events",
                "teleports",
                "acceleration_violations",
                "unauthorized_entries",
            ):
                assert summary[key] == 0
            assert summary["physical_metrics"]["all_road_body_overlaps"] == 0
            expect(page.locator("#eta-summary")).to_contain_text("48/48", timeout=15000)
            expect(page.locator("#flow-live")).to_contain_text("空路口省略計算")
            evidence["runs"].append(
                {
                    "run_id": rid,
                    "mode": mode,
                    "control_location": location,
                    "planner_location": planner,
                    "completed": 48,
                    "source_hash": summary["implementation_hash"],
                    "control_requests": summary["control_requests"],
                }
            )
        rid = evidence["runs"][-1]["run_id"]
        page.reload()
        row = page.locator(f'#runs tr[data-run="{rid}"]')
        expect(row).to_contain_text("48 / 0 / 0")
        row.get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(rid)
        expect(page.locator("#deployment")).to_contain_text("8300", timeout=15000)
        page.locator("#read-cloud-history").click()
        expect(page.locator("#cloud-history-status")).to_contain_text("24 個路口", timeout=15000)
        with page.expect_response(lambda r: "/api/services?" in r.url) as service_response:
            page.locator("#refresh-services").click()
        assert (
            service_response.value.json()["active-city-cloud"]["endpoint"]
            == "http://127.0.0.1:8300"
        )
        candidate = None
        for item in study["cases"]:
            if item["config"]["mode"] != "reservation":
                continue
            if item["summary"]["flow_metrics"]["spillback_seconds"] <= 0:
                continue
            with (ROOT / "results" / item["run_id"] / "frames.ndjson").open(
                encoding="utf-8"
            ) as file:
                for index, line in enumerate(file):
                    frame = json.loads(line)
                    if frame.get("flow", {}).get("spillback_corridors"):
                        candidate = (item, index, frame)
                        break
            if candidate:
                break
        assert candidate, "A visible native spillback replay is required"
        item, index, frame = candidate
        page.locator(f'#runs tr[data-run="{item["run_id"]}"]').get_by_role(
            "button", name="回放"
        ).click()
        expect(page.locator("#replay-name")).to_have_text(item["run_id"])
        page.locator("#replay-range").fill(str(index))
        expect(page.locator("#flow-live")).to_contain_text(
            frame["flow"]["spillback_corridors"][0], timeout=15000
        )
        page.locator("#focus-node").select_option(
            frame["flow"]["spillback_corridors"][0].split(">")[0]
        )
        for _ in range(4):
            page.locator("#zoom-out").click()
        page.locator(".map-wrap").screenshot(path=str(OUT / "native-spillback.png"))
        page.locator("#flow-panel").screenshot(path=str(OUT / "spillback-observations.png"))
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
        evidence.update(
            spillback_replay={
                "run_id": item["run_id"],
                "time": frame["time"],
                "corridors": frame["flow"]["spillback_corridors"],
                "mode": item["config"]["mode"],
                "coordination": item["config"]["coordination"],
            },
            cloud_history_reread=True,
            actual_container_monitoring=True,
            mobile_no_overflow=True,
            reduced_motion=True,
            web_sha256={
                str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in (ROOT / "web").glob("*.js")
            },
        )
        browser.close()
    assert not evidence["page_errors"]
    (OUT / "verification.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "Final normal form, native controls, actual cloud monitoring, saved spillback and mobile verified",
        flush=True,
    )


if __name__ == "__main__":
    main()
