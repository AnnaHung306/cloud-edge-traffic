"""Exercise the actual homepage: map OD, real 24-node SUMO run, rescue and readback."""

import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/city-browser"


def main():
    OUT.mkdir(exist_ok=True)
    report = {"entry": "http://127.0.0.1:8080", "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: report["errors"].append(str(e)))
        page.goto(report["entry"])
        expect(page.locator('[name="origin"] option')).to_have_count(32)
        expect(page.locator("#start")).to_be_enabled(timeout=30000)
        expect(page.locator('[name="network"]')).to_have_value("city24")
        expect(page.locator("#od-detail")).to_contain_text("合法候選")
        page.locator("#pick-origin").click()
        bounds = page.locator("#map").bounding_box()
        scale = min(bounds["width"] / 2820, bounds["height"] / 2020)
        page.locator("#map").click(
            position={
                "x": bounds["width"] / 2 + (700 - 1300) * scale,
                "y": bounds["height"] / 2 - (1500 - 900) * scale,
            }
        )
        expect(page.locator('[name="origin"]')).to_have_value("J02")
        page.locator("#city-gates").get_by_role("button", name="E2 出入口").click()
        expect(page.locator('[name="destination"]')).to_have_value("E2")
        expect(page.locator("#od-detail")).to_contain_text("J02 → E2")
        page.locator(".map-panel").screenshot(path=str(OUT / "map-od.png"))
        page.locator('[name="origin"]').select_option("W1")
        page.get_by_label("累計需求車輛").fill("80")
        page.get_by_label("亂數種子").fill("56")
        page.get_by_label("需求期間（秒）").fill("120")
        page.get_by_label("模擬上限（秒）").fill("3600")
        page.get_by_label("故障情境").select_option("random")
        page.locator('[name="max_incidents"]').fill("1")
        page.locator('[name="incident_seed"]').fill("497935475")
        page.get_by_label("畫面速度").select_option("0.05")
        with page.expect_response(
            lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
        ) as response:
            page.locator("#start").click()
        assert response.value.status == 202
        data = response.value.json()
        rid = report["run_id"] = data["run_id"]
        assert data["config"]["origin"] == "W1" and data["config"]["destination"] == "E2"
        assert data["config"]["network"] == "city24"
        (OUT / "verification.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("Browser started real city run " + rid, flush=True)
        expect(page.locator("#status")).to_have_text("實驗執行中", timeout=30000)
        captured = set()
        deadline = time.monotonic() + 1500
        while page.locator("#status").inner_text() == "實驗執行中":
            assert time.monotonic() < deadline
            if page.locator("#region-list article").count() == 4 and "regions" not in captured:
                page.locator("#city-coordination").screenshot(path=str(OUT / "regions.png"))
                captured.add("regions")
            if page.locator("#reservation-slots button").count() and "ticket" not in captured:
                page.locator("#reservation-slots button").first.click()
                expect(page.locator("#command-detail")).to_contain_text("資源時窗")
                page.locator("#command-detail").screenshot(path=str(OUT / "vehicle-ticket.png"))
                captured.add("ticket")
            text = page.locator("#incident-list").inner_text()
            for stage, label in (
                ("dispatched", "維修車前往中"),
                ("on_scene", "到場維修中"),
                ("cleared", "已清障恢復"),
            ):
                if label in text and stage not in captured:
                    page.locator(".workspace").screenshot(path=str(OUT / f"rescue-{stage}.png"))
                    captured.add(stage)
                    print("Observed actual rescue " + stage, flush=True)
            page.wait_for_timeout(300)
        expect(page.locator("#status")).to_have_text("實驗已保存", timeout=15000)
        expect(page.locator("#eta-summary")).to_contain_text("實際抵達 80/80", timeout=15000)
        expect(page.locator("#cohort-list li").first).to_be_visible()
        summary = json.loads((ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8"))
        assert summary["junctions"] == 24 and summary["completed"] == 80
        assert summary["incident_summary"]["cleared"] == 1
        assert (
            summary["colliding_vehicle_events"]
            == summary["body_overlap_events"]
            == summary["unauthorized_entries"]
            == summary["acceleration_violations"]
            == 0
        )
        assert summary["physical_metrics"].get("all_road_body_overlaps", 0) == 0
        assert summary["physical_metrics"]["merge_passages"] > 0
        assert {"regions", "ticket", "dispatched", "on_scene", "cleared"} <= captured
        page.locator("#journey-results").screenshot(path=str(OUT / "actual-arrivals.png"))
        page.locator("#read-cloud-history").click()
        expect(page.locator("#cloud-history-status")).to_contain_text("24 個路口", timeout=15000)
        page.locator("#city-coordination").screenshot(path=str(OUT / "cloud-readback.png"))
        page.reload()
        row = page.locator(f'#runs tr[data-run="{rid}"]')
        expect(row).to_be_visible()
        row.get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(rid)
        slider = page.locator("#replay-range")
        slider.focus()
        slider.press("Home")
        for _ in range(40):
            slider.press("ArrowRight")
        expect(page.locator("#sim-time")).to_have_text("200", timeout=15000)
        page.locator("#zoom-reset").click()
        page.locator(".workspace").screenshot(path=str(OUT / "normal-replay.png"))
        expect(page.locator("#eta-summary")).to_contain_text("實際抵達 80/80", timeout=15000)
        page.locator("#read-cloud-history").click()
        expect(page.locator("#cloud-history-status")).to_contain_text("24 個路口")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        mobile = browser.new_context(
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            reduced_motion="reduce",
        )
        mp = mobile.new_page()
        mp.on("pageerror", lambda e: report["errors"].append(str(e)))
        mp.goto(report["entry"])
        mrow = mp.locator(f'#runs tr[data-run="{rid}"]')
        expect(mrow).to_be_visible()
        mrow.get_by_role("button", name="回放").click()
        expect(mp.locator("#replay-name")).to_have_text(rid)
        expect(mp.locator("#eta-summary")).to_contain_text("實際抵達 80/80", timeout=15000)
        assert mp.evaluate("document.documentElement.scrollWidth<=innerWidth")
        mp.locator(".map-panel").screenshot(path=str(OUT / "mobile.png"))
        report.update(
            map_origin_selection=True,
            city_exit_destination=True,
            real_form_submission=True,
            regional_services=4,
            persisted_journey_readback=True,
            persisted_cloud_congestion_readback=True,
            actual_rescue_stages=sorted(captured),
            desktop_mobile_no_overflow=True,
            reduced_motion=True,
        )
        browser.close()
    assert not report["errors"], report["errors"]
    (OUT / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "Verified normal homepage OD, 24-junction SUMO, rescue, arrivals and mobile replay",
        flush=True,
    )


if __name__ == "__main__":
    main()
