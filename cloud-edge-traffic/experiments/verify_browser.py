"""Use isolated headless Chrome, normal product entry and real persisted SUMO data."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--start",
        action="store_true",
        help="Also execute a real 1000-car experiment through the form",
    )
    args = parser.parse_args()
    evidence = ROOT / "results" / "browser-verification"
    evidence.mkdir(exist_ok=True)
    report = {"entry": "http://127.0.0.1:8080", "desktop": {}, "mobile": {}, "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000}, reduced_motion="reduce"
        )
        page = context.new_page()
        page.on("pageerror", lambda e: report["errors"].append(str(e)))
        page.goto(report["entry"])
        expect(page.locator("#status")).not_to_have_text("讀取服務中", timeout=20000)
        expect(page.locator("#runs tr").first).to_be_visible(timeout=20000)
        page.locator("#runs tr").first.get_by_role("button", name="回放").click()
        expect(page.locator("#replay")).to_be_visible()
        expect(page.locator("#map-caption")).to_contain_text("保存結果回放")
        run_id = page.locator("#replay-name").inner_text()
        slider = page.locator("#replay-range")
        slider.focus()
        slider.press("Home")
        for _ in range(60):
            slider.press("ArrowRight")
        expect(slider).to_have_value("60")
        expect(page.locator("#sim-time")).to_have_text("300", timeout=10000)
        options = page.locator("#vehicle option").all_text_contents()
        if len(options) > 1:
            value = page.locator("#vehicle option").nth(1).get_attribute("value")
            page.locator("#vehicle").select_option(value)
            expect(page.locator("#selected")).to_contain_text(value)
        before = page.locator("#map").screenshot()
        page.get_by_role("button", name="放大地圖").click()
        after = page.locator("#map").screenshot()
        assert before != after, "Zoom control did not change map"
        page.get_by_role("button", name="重設", exact=True).click()
        page.locator("#refresh-services").click()
        expect(page.locator("#services")).to_contain_text("cloud")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
            "Desktop overflow"
        )
        report["desktop"] = {
            "replay": run_id,
            "selected_vehicle": options[1] if len(options) > 1 else None,
            "zoom_changed_canvas": True,
            "saved_frames": int(slider.get_attribute("max")) + 1,
            "reduced_motion": page.evaluate(
                "matchMedia('(prefers-reduced-motion: reduce)').matches"
            ),
        }
        page.screenshot(path=str(evidence / "desktop-replay.png"), full_page=True)
        print(
            "Verified desktop replay, slider, vehicle selection, zoom and service readback",
            flush=True,
        )
        mobile = browser.new_context(
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            reduced_motion="reduce",
        )
        mp = mobile.new_page()
        mp.goto(report["entry"])
        expect(mp.locator("#status")).not_to_have_text("讀取服務中", timeout=20000)
        expect(mp.locator("#runs tr").first).to_be_visible()
        mp.locator("#runs tr").first.get_by_role("button", name="回放").click()
        expect(mp.locator("#map-caption")).to_contain_text("保存結果回放")
        mobile_slider = mp.locator("#replay-range")
        mobile_slider.focus()
        mobile_slider.press("Home")
        for _ in range(20):
            mobile_slider.press("ArrowRight")
        expect(mp.locator("#sim-time")).to_have_text("100", timeout=10000)
        assert mp.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Mobile overflow"
        mp.screenshot(path=str(evidence / "mobile-replay.png"), full_page=True)
        report["mobile"] = {
            "width": 390,
            "no_page_overflow": True,
            "replay_visible": True,
            "touch": True,
        }
        print("Verified 390px mobile normal entry and replay", flush=True)
        if args.start:
            page.get_by_role("button", name="返回即時畫面").click()
            expect(page.locator("#start")).to_be_enabled(timeout=10000)
            page.get_by_label("累計需求車輛").fill("1000")
            page.get_by_label("亂數種子").fill("45")
            page.get_by_label("控制方法").select_option("cloud")
            page.get_by_label("畫面速度").select_option("0")
            page.get_by_label("120–180 秒停止城市雲程序，觀察恢復").uncheck()
            page.get_by_label("模擬上限（秒）").fill("60")
            with page.expect_response(
                lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
            ) as invalid_response:
                page.locator("#start").click()
            assert invalid_response.value.status == 400
            expect(page.locator("#action-status")).to_contain_text("invalid experiment range")
            expect(page.locator("#start")).to_be_enabled()
            page.get_by_label("模擬上限（秒）").fill("1800")
            with page.expect_response(
                lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
            ) as response:
                page.locator("#start").click()
            assert response.value.status == 202
            new_run = response.value.json()["run_id"]
            expect(page.locator("#status")).to_have_text("實驗執行中", timeout=15000)
            expect(page.locator("#sim-time")).not_to_have_text("—", timeout=20000)
            expect(page.locator("#start")).to_be_disabled()
            print("Started real 1000-car SUMO through normal browser form: " + new_run, flush=True)
            page.wait_for_function(
                "Number(document.querySelector('#sim-time').textContent.replace(/,/g,''))>=100",
                timeout=60000,
            )
            page.screenshot(path=str(evidence / "desktop-live.png"), full_page=True)
            expect(page.locator("#status")).to_have_text("實驗已保存", timeout=240000)
            page.reload()
            expect(page.locator("#runs tr").first).to_contain_text("1000", timeout=20000)
            with page.expect_response(lambda r: "/api/replay?" in r.url) as replay_response:
                page.locator("#runs tr").first.get_by_role("button", name="回放").click()
            assert replay_response.value.status == 200
            expect(page.locator("#replay-name")).to_have_text(new_run)
            report["form_experiment"] = {
                "run_id": new_run,
                "request_status": 202,
                "invalid_range_rejected": True,
                "completed": True,
                "refresh_and_readback": True,
            }
            print(
                "Verified SUMO completion, persisted summary and readback after reload", flush=True
            )
        assert not report["errors"], report["errors"]
        browser.close()
    (evidence / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
