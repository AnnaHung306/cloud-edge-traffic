"""Inspect the saved real process-outage run through normal UI controls."""

import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    folder = ROOT / "results" / "browser-verification"
    records = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, reduced_motion="reduce")
        page.goto("http://127.0.0.1:8080")
        row = page.locator("#runs tr").filter(has_text="中斷").first
        expect(row).to_be_visible(timeout=20000)
        row.get_by_role("button", name="回放").click()
        slider = page.locator("#replay-range")
        expect(slider).to_be_visible()
        for seconds, label, source in [
            (100, "before", "city-cloud-pressure"),
            (150, "outage", "edge-safe-degraded"),
            (185, "restored", "city-cloud-pressure"),
        ]:
            slider.focus()
            slider.press("Home")
            for _ in range(seconds // 5):
                slider.press("ArrowRight")
            expect(page.locator("#sim-time")).to_have_text(str(seconds), timeout=10000)
            expect(page.locator("#junctions")).to_contain_text(source)
            page.screenshot(path=str(folder / f"cloud-{label}.png"), full_page=True)
            records.append(
                {
                    "simulation_time": seconds,
                    "source": source,
                    "run_id": page.locator("#replay-name").inner_text(),
                }
            )
        browser.close()
    (folder / "fault-replay.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    print(json.dumps(records), flush=True)


if __name__ == "__main__":
    main()
