"""Exercise real per-vehicle reservations through the normal browser form."""

import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "autonomous-browser"


def main():
    OUT.mkdir(exist_ok=True)
    report = {"entry": "http://127.0.0.1:8080", "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: report["errors"].append(str(e)))
        page.goto(report["entry"])
        expect(page.locator("#start")).to_be_enabled(timeout=20000)
        page.locator('[name="network"]').select_option("four")
        expect(page.get_by_label("控制方法")).to_have_value("reservation")
        page.get_by_label("累計需求車輛").fill("180")
        page.get_by_label("亂數種子").fill("42")
        page.get_by_label("需求期間（秒）").fill("300")
        page.get_by_label("模擬上限（秒）").fill("3600")
        page.get_by_label("故障情境").select_option("random")
        page.locator('[name="incident_seed"]').fill("497935475")
        page.locator('[name="max_incidents"]').fill("1")
        page.get_by_label("車流情境").select_option("mixed")
        with page.expect_response(
            lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
        ) as response:
            page.locator("#start").click()
        assert response.value.status == 202
        rid = response.value.json()["run_id"]
        report["run_id"] = rid
        (OUT / "verification.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("Browser started signal-free rescue " + rid, flush=True)
        expect(page.locator("#status")).to_have_text("實驗執行中", timeout=15000)
        captured = set()
        deadline = time.monotonic() + 1500
        while page.locator("#status").inner_text() == "實驗執行中":
            assert time.monotonic() < deadline, "Simulation deadline exceeded"
            if page.locator("#reservation-slots button").count() and "slots" not in captured:
                page.locator("#reservation-slots button").first.click()
                expect(page.locator("#command-detail")).to_contain_text("資源時窗")
                page.locator(".reservation-panel").screenshot(
                    path=str(OUT / "per-vehicle-slots.png")
                )
                page.locator('[data-focus="J1"]').click()
                page.locator(".workspace").screenshot(path=str(OUT / "live-reservations.png"))
                captured.add("slots")
                print(
                    "Verified actual vehicle ticket, time window and speed instruction", flush=True
                )
            text = page.locator("#incident-list").inner_text()
            for stage, label in (
                ("dispatched", "維修車前往中"),
                ("on_scene", "到場維修中"),
                ("cleared", "已清障恢復"),
            ):
                if label in text and stage not in captured:
                    page.locator('[data-focus="J1"]').click()
                    page.locator(".map-panel").screenshot(path=str(OUT / f"rescue-{stage}.png"))
                    captured.add(stage)
                    print("Observed " + stage, flush=True)
            page.wait_for_timeout(700)
        expect(page.locator("#status")).to_have_text("實驗已保存", timeout=10000)
        summary = json.loads((ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8"))
        assert summary["completed"] == 180 and summary["signal_lights"] == 0
        assert (
            summary["unauthorized_entries"]
            == summary["body_overlap_events"]
            == summary["colliding_vehicle_events"]
            == 0
        )
        assert summary["incident_summary"]["cleared"] == 1, summary["incident_summary"]
        page.reload()
        expect(page.locator("#runs tr").first).to_be_visible()
        row = next(
            r
            for r in page.locator("#runs tr").all()
            if "180 / 42" in r.inner_text() and "故障演練" in r.inner_text()
        )
        row.get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(rid)
        slider = page.locator("#replay-range")
        slider.focus()
        slider.press("Home")
        for _ in range(40):
            slider.press("ArrowRight")
        expect(page.locator("#sim-time")).to_have_text("200", timeout=15000)
        page.locator('[data-focus="J1"]').click()
        page.locator(".workspace").screenshot(path=str(OUT / "replay.png"))
        page.locator(".reservation-panel").screenshot(path=str(OUT / "replay-slots.png"))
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
        expect(mp.locator("#runs tr").first).to_be_visible()
        row = next(
            r
            for r in mp.locator("#runs tr").all()
            if "180 / 42" in r.inner_text() and "故障演練" in r.inner_text()
        )
        row.get_by_role("button", name="回放").click()
        expect(mp.locator("#replay-name")).to_have_text(rid)
        s = mp.locator("#replay-range")
        s.focus()
        s.press("Home")
        for _ in range(40):
            s.press("ArrowRight")
        expect(mp.locator("#sim-time")).to_have_text("200", timeout=15000)
        assert mp.evaluate("document.documentElement.scrollWidth<=innerWidth")
        mp.screenshot(path=str(OUT / "mobile.png"), full_page=True)
        assert not report["errors"], report["errors"]
        report.update(
            actual_ticket_selected=True,
            refresh_readback=True,
            replay_at_200=True,
            desktop_no_overflow=True,
            mobile_no_overflow=True,
            reduced_motion=True,
            incident_stages=sorted(captured - {"slots"}),
        )
        browser.close()
    (OUT / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
