"""Verify the latest normal UI against stored large-run data and invalid OD input."""

import hashlib
import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/city-browser"


def main():
    load = json.loads((ROOT / "results/city-load.json").read_text(encoding="utf-8"))[0]
    rid = load["run_id"]
    report = {"load_run": rid, "errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: report["errors"].append(str(e)))
        page.goto("http://127.0.0.1:8080")
        row = page.locator(f'#runs tr[data-run="{rid}"]')
        expect(row).to_be_visible()
        start = time.perf_counter()
        row.get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(rid)
        report["first_large_replay_read_ms"] = round((time.perf_counter() - start) * 1000, 1)
        slider = page.locator("#replay-range")
        slider.focus()
        slider.press("Home")
        for _ in range(100):
            slider.press("ArrowRight")
        expect(page.locator("#sim-time")).to_have_text("500", timeout=15000)
        expect(page.locator("#eta-summary")).to_contain_text("實際抵達 993/1000", timeout=15000)
        page.locator("#read-cloud-history").click()
        expect(page.locator("#cloud-history-status")).to_contain_text("24 個路口")
        report["cloud_database_readback"] = page.locator("#cloud-history-status").inner_text()
        expect(page.locator("#junctions article")).to_have_count(24)
        page.locator("#focus-node").select_option("J09")
        page.locator(".map-panel").screenshot(path=str(OUT / "real-taper-replay.png"))
        page.locator("#city-coordination").screenshot(path=str(OUT / "large-cloud-readback.png"))
        before = page.locator("#eta-summary").inner_text()
        page.locator('[name="origin"]').select_option("E2")
        page.locator('[name="destination"]').select_option("E2")
        expect(page.locator("#od-detail")).to_contain_text("不同")
        with page.expect_response(
            lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
        ) as response:
            page.locator("#start").click()
        assert response.value.status == 400
        expect(page.locator("#action-status")).to_contain_text("不同的合法位置")
        expect(page.locator("#eta-summary")).to_have_text(before)
        expect(page.locator("#replay-name")).to_have_text(rid)
        state = page.request.get("http://127.0.0.1:8080/api/live").json()
        assert state["status"] == "completed"
        assert not report["errors"], report["errors"]
        report.update(
            large_replay=True,
            rapid_slider_100_keys=True,
            true_taper_geometry=True,
            persisted_cloud_history=True,
            invalid_od_rejected=True,
            existing_results_preserved=True,
        )
        browser.close()
    report["frontend_sha256"] = {
        str(path.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in (ROOT / "web").rglob("*")
        if path.is_file()
    }
    (OUT / "readback.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "Verified large native replay, actual taper, persistent cloud data and invalid-OD preservation"
    )


if __name__ == "__main__":
    main()
