"""Read persisted runs through the normal UI and confirm current per-car details."""

import hashlib
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/autonomous-browser"


def main():
    previous = json.loads((OUT / "verification.json").read_text(encoding="utf-8"))
    rid = previous["run_id"]
    report = {"run_id": rid, "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        for name, viewport in (
            ("desktop", {"width": 1500, "height": 1100}),
            ("mobile", {"width": 390, "height": 844}),
        ):
            ctx = browser.new_context(
                viewport=viewport,
                reduced_motion="reduce",
                is_mobile=name == "mobile",
                has_touch=name == "mobile",
            )
            page = ctx.new_page()
            page.on("pageerror", lambda e: report["errors"].append(str(e)))
            page.goto("http://127.0.0.1:8080")
            expect(page.locator("#runs tr").first).to_be_visible(timeout=20000)
            expect(page.get_by_label("控制方法")).to_have_value("reservation")
            table = page.locator("#runs")
            expect(table).to_contain_text("相容右轉")
            expect(table).to_contain_text("交叉直行")
            row = table.locator("tr").filter(has_text="180 / 42").filter(has_text="故障演練")
            expect(row).to_have_count(1)
            row.get_by_role("button", name="回放").click()
            expect(page.locator("#replay-name")).to_have_text(rid)
            slider = page.locator("#replay-range")
            slider.focus()
            slider.press("Home")
            for _ in range(40):
                slider.press("ArrowRight")
            expect(page.locator("#sim-time")).to_have_text("200", timeout=20000)
            page.locator("#reservation-slots button").first.click()
            expect(page.locator("#command-detail")).to_contain_text("預約編號 " + rid)
            expect(page.locator("#command-detail")).to_contain_text("進入目標")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            if name == "desktop":
                page.locator("#command-detail").screenshot(path=str(OUT / "vehicle-detail.png"))
                page.locator(".reservation-panel").screenshot(path=str(OUT / "replay-slots.png"))
                rescue = page.request.get("http://127.0.0.1:8000/rescue/requests?run_id=" + rid)
                assert rescue.ok
                stored = rescue.json()["items"]
                assert len(stored) == 1 and stored[0]["status"] == "cleared"
                report["persisted_rescue"] = stored
            report[name] = {
                "normal_navigation_replay": True,
                "vehicle_ticket_id_visible": True,
                "no_overflow": True,
                "actual_command_text": page.locator("#command-detail").inner_text(),
            }
            if name == "desktop":
                outage = table.locator("tr").filter(has_text="80 / 44").filter(has_text="中斷")
                expect(outage).to_have_count(1)
                outage.get_by_role("button", name="回放").click()
                slider.focus()
                slider.press("Home")
                for _ in range(30):
                    slider.press("ArrowRight")
                expect(page.locator("#sim-time")).to_have_text("150", timeout=20000)
                expect(page.locator("#junctions .degraded")).to_have_count(4)
                expect(page.locator("#reservation-slots button").first).to_be_visible()
                page.locator("#junctions").screenshot(path=str(OUT / "outage-nodes.png"))
                page.locator(".workspace").screenshot(path=str(OUT / "outage-replay.png"))
                report["cloud_outage_replay"] = {
                    "simulation_time": 150,
                    "degraded_nodes": 4,
                    "individual_tickets_visible": True,
                }
            ctx.close()
        browser.close()
    assert not report["errors"], report["errors"]
    report["frontend_sha256"] = {
        str(path.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in sorted((ROOT / "web").rglob("*"))
        if path.is_file()
    }
    (OUT / "readback.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("Normal desktop/mobile replay, ticket details and persisted rescue verified")


if __name__ == "__main__":
    main()
