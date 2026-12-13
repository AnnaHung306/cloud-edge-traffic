"""Use the normal homepage for two independent random SUMO incident experiments."""

import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/random-incidents"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay-seed", type=int)
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    report = {"entry": "http://127.0.0.1:8080", "errors": [], "runs": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: report["errors"].append(str(e)))
        page.goto(report["entry"])
        expect(page.locator('[name="network"]')).to_have_value("city24")
        assert page.locator('[name="incident_mode"] option[value="demo"]').count() == 0
        for number in (0, 1, 2) if args.replay_seed is not None else (1, 2):
            expect(page.locator("#start")).to_be_enabled(timeout=30000)
            for field, value in {
                "vehicles": "160",
                "seed": "57",
                "demand_seconds": "180",
                "max_seconds": "5400",
                "incident_seed": "",
                "max_incidents": "3",
            }.items():
                page.locator(f'[name="{field}"]').fill(value)
            page.locator('[name="incident_mode"]').select_option("random")
            if number == 0:
                page.locator('[name="incident_seed"]').fill(str(args.replay_seed))
            page.locator('[name="pace"]').select_option("0")
            with page.expect_response(
                lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
            ) as response:
                page.locator("#start").click()
            assert response.value.status == 202
            data = response.value.json()
            rid = data["run_id"]
            assert data["config"]["incident_seed_source"] == (
                "specified" if number == 0 else "automatic"
            )
            row = {
                "run_id": rid,
                "incident_seed": data["config"]["incident_seed"],
                "observed_stages": {},
            }
            report["runs"].append(row)
            (OUT / "verification.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(
                f"Started random run {number}: {rid}, event seed {row['incident_seed']}", flush=True
            )
            deadline = time.monotonic() + 1800
            captured = set()
            while True:
                assert time.monotonic() < deadline, "Random SUMO case timed out"
                state = page.request.get(report["entry"] + "/api/live").json()
                assert state["run_id"] == rid
                if state["status"] == "failed":
                    raise RuntimeError(state["error"])
                frame = state.get("frame") or {}
                for item in frame.get("incidents", []):
                    assert item["trigger"] == "random_probability"
                    stages = row["observed_stages"].setdefault(item["incident_id"], [])
                    if item["status"] not in stages:
                        stages.append(item["status"])
                        print(
                            f"{rid}: {frame['time']}s {item['incident_id']} {item['lane']} {item['status']}",
                            flush=True,
                        )
                    if item["status"] not in captured:
                        expect(page.locator("#incident-list")).to_contain_text(
                            "隨機故障", timeout=15000
                        )
                        page.locator("#incident-list").screenshot(
                            path=str(OUT / f"run-{number}-{item['status']}.png")
                        )
                        captured.add(item["status"])
                if state["status"] == "completed":
                    break
                page.wait_for_timeout(600)
            summary = json.loads(
                (ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8")
            )
            assert summary["completed"] == summary["vehicles"] == 160, summary
            assert summary["incident_summary"]["breakdowns"] > 0
            assert (
                summary["incident_summary"]["breakdowns"] == summary["incident_summary"]["cleared"]
            )
            for key in (
                "signal_lights",
                "colliding_vehicle_events",
                "teleports",
                "body_overlap_events",
                "acceleration_violations",
                "unauthorized_entries",
            ):
                assert summary[key] == 0, (key, summary[key])
            assert summary["physical_metrics"]["all_road_body_overlaps"] == 0
            row["summary"] = summary
            row["timeline"] = [
                (i["created_at"], i["vehicle_id"], i["lane"])
                for i in summary["incident_summary"]["incidents"]
            ]
            expect(page.locator("#status")).to_have_text("實驗已保存", timeout=15000)
            page.reload()
            saved = page.locator(f'#runs tr[data-run="{rid}"]')
            expect(saved).to_contain_text("隨機故障")
            saved.get_by_role("button", name="回放").click()
            expect(page.locator("#replay-name")).to_have_text(rid)
            page.locator("#replay-range").press("End")
            expect(page.locator("#incident-list")).to_contain_text(
                str(row["incident_seed"]), timeout=15000
            )
            expect(page.locator("#incident-list")).to_contain_text("已清障恢復")
            page.locator("#incident-list").screenshot(path=str(OUT / f"run-{number}-saved.png"))
            page.locator("#read-cloud-history").click()
            expect(page.locator("#cloud-history-status")).to_contain_text("24 個路口")
            row["normal_page_saved_readback"] = True
            (OUT / "verification.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        assert report["runs"][-2]["incident_seed"] != report["runs"][-1]["incident_seed"]
        assert report["runs"][-2]["timeline"] != report["runs"][-1]["timeline"]
        assert not report["errors"], report["errors"]
        report["independent_event_seeds"] = report["different_random_timelines"] = True
        rejected = page.request.post(report["entry"] + "/api/run", data={"incident_mode": "demo"})
        assert rejected.status == 400
        report["fixed_incident_api_rejected"] = True
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#incident-list").screenshot(path=str(OUT / "mobile-random-events.png"))
        report["mobile_no_overflow"] = True
        browser.close()
    (OUT / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "Verified two independent random SUMO cases, multi-level responses and saved browser readback",
        flush=True,
    )


if __name__ == "__main__":
    main()
