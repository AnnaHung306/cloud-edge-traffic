"""Normal browser form -> real SUMO -> saved replay, without desktop control."""

import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "realism-browser"


def main():
    OUT.mkdir(exist_ok=True)
    report = {"entry": "http://127.0.0.1:8080", "errors": [], "screens": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1080}, reduced_motion="reduce")
        page.on("pageerror", lambda e: report["errors"].append(str(e)))
        page.goto(report["entry"])
        expect(page.locator("#status")).not_to_have_text("讀取服務中", timeout=15000)
        page.locator('[name="network"]').select_option("four")
        page.get_by_label("累計需求車輛").fill("500")
        page.get_by_label("亂數種子").fill("42")
        page.get_by_label("需求期間（秒）").fill("300")
        page.get_by_label("模擬上限（秒）").fill("2400")
        page.get_by_label("控制方法").select_option("cloud")
        page.get_by_label("故障情境").select_option("random")
        page.locator('[name="incident_seed"]').fill("497935475")
        page.locator('[name="max_incidents"]').fill("1")
        with page.expect_response(
            lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
        ) as response:
            page.locator("#start").click()
        assert response.value.status == 202
        rid = response.value.json()["run_id"]
        report["run_id"] = rid
        print("Browser started real mixed-junction experiment " + rid, flush=True)
        (OUT / "verification.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        expect(page.locator("#status")).to_have_text("實驗執行中", timeout=15000)
        expect(page.locator("#start")).to_be_disabled()
        deadline = time.monotonic() + 900
        captured = set()
        while page.locator("#status").inner_text() == "實驗執行中":
            assert time.monotonic() < deadline, "Browser experiment timeout"
            value = page.locator("#sim-time").inner_text().replace(",", "")
            if value.isdigit() and int(value) >= 100 and "profiles" not in captured:
                for j, name in [("J1", "large"), ("J2", "medium"), ("J3", "small")]:
                    page.locator(f'[data-focus="{j}"]').click()
                    page.locator(".map-panel").screenshot(path=str(OUT / f"{name}-junction.png"))
                    report["screens"].append(f"{name}-junction.png")
                page.get_by_role("button", name="重設", exact=True).click()
                options = page.locator("#vehicle option").all()
                if len(options) > 1:
                    page.locator("#vehicle").select_option(options[1].get_attribute("value"))
                    expect(page.locator("#selected")).to_contain_text("v")
                captured.add("profiles")
            text = page.locator("#incident-list").inner_text()
            for stage, label in (
                ("dispatched", "維修車前往中"),
                ("on_scene", "到場維修中"),
                ("cleared", "已清障恢復"),
            ):
                if label in text and stage not in captured:
                    page.locator('[data-focus="J1"]').click()
                    page.locator(".map-panel").screenshot(path=str(OUT / f"incident-{stage}.png"))
                    captured.add(stage)
                    print("Observed normal UI incident stage " + stage, flush=True)
            page.wait_for_timeout(700)
        expect(page.locator("#status")).to_have_text("實驗已保存", timeout=15000)
        summary = json.loads((ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8"))
        assert summary["completed"] == 500 and summary["incident_summary"]["cleared"] == 1, summary
        page.reload()
        expect(page.locator("#runs tr").first).to_be_visible()
        # Read the exact saved run via its normal table button, even if older legacy names sort first.
        rows = page.locator("#runs tr")
        selected = False
        for row in rows.all():
            if "500 / 42" in row.inner_text() and "故障演練" in row.inner_text():
                row.get_by_role("button", name="回放").click()
                expect(page.locator("#replay-name")).to_have_text(rid)
                selected = True
                break
        assert selected
        slider = page.locator("#replay-range")
        slider.focus()
        slider.press("Home")
        for _ in range(40):
            slider.press("ArrowRight")
        expect(page.locator("#sim-time")).to_have_text("200", timeout=15000)
        page.locator('[data-focus="J1"]').click()
        page.locator(".workspace").screenshot(path=str(OUT / "desktop-replay.png"))
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        report.update(
            refresh_readback=True,
            vehicle_selection=True,
            profiles=captured.issuperset({"profiles"}),
            incident_stages=sorted(captured - {"profiles"}),
            reduced_motion=page.evaluate("matchMedia('(prefers-reduced-motion:reduce)').matches"),
        )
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
        for row in mp.locator("#runs tr").all():
            if "500 / 42" in row.inner_text() and "故障演練" in row.inner_text():
                row.get_by_role("button", name="回放").click()
                break
        expect(mp.locator("#replay-name")).to_have_text(rid)
        mp.locator('[data-focus="J2"]').click()
        assert mp.evaluate("document.documentElement.scrollWidth<=innerWidth")
        mp.screenshot(path=str(OUT / "mobile-replay.png"), full_page=True)
        report["mobile"] = {"width": 390, "touch": True, "no_overflow": True}
        assert not report["errors"], report["errors"]
        browser.close()
    (OUT / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
