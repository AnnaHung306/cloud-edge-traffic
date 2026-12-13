"""Verify the requested planning illustration; this is separate from SUMO acceptance."""

import json
from collections import Counter
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

OUT = Path(__file__).resolve().parent
PREVIEW = Path(
    "C:/Users/HP/.codex/visualizations/2026/09/22/"
    "01a0c83d-8502-7c72-87ef-5cf785e99ae6/city-coordination-preview.html"
)


def main():
    report = {"kind": "planning-illustration-only", "errors": [], "cases": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 900, "height": 1500}, reduced_motion="reduce")
        page.on("pageerror", lambda e: report["errors"].append(str(e)))
        page.goto(PREVIEW.as_uri())
        frame = page.frame_locator("iframe")
        root = frame.locator("#city-coordination-plan")
        expect(root.locator("[data-node]")).to_have_count(32, timeout=30000)
        model = root.evaluate("e=>e.cityPlanningModel")
        junctions = [n for n in model["nodes"] if not n.get("gate")]
        assert len(junctions) == 24 and len(model["edges"]) == 46
        assert Counter(n["lanes"] for n in junctions) == {1: 8, 2: 12, 3: 4}
        assert Counter(n["region"] for n in junctions) == {r: 6 for r in ("RA", "RB", "RC", "RD")}
        (OUT / "city-24-network.json").write_text(
            json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        def state():
            return json.loads(root.get_attribute("data-result"))

        def choose(a, b, incident):
            root.locator('[data-cp="origin"]').select_option(a)
            root.locator('[data-cp="destination"]').select_option(b)
            root.locator('[data-cp="incident"]').select_option(incident)
            r = state()
            assert r["routes"]
            disabled = {"boundary": {"J09", "J10"}, "south": {"J15", "J16"}}.get(incident)
            for route in r["routes"]:
                assert route["ids"][0] == a and route["ids"][-1] == b
                assert len(route["ids"]) == len(set(route["ids"]))
                total = 0
                for x, y in zip(route["ids"], route["ids"][1:]):
                    assert not disabled or {x, y} != disabled
                    edge = next(e for e in model["edges"] if {e["a"], e["b"]} == {x, y})
                    total += edge["time"]
                assert abs(total - route["seconds"]) < 1e-6
            report["cases"].append(r)

        choose("W1", "E2", "none")
        root.screenshot(path=str(OUT / "city-24-overview.png"))
        choose("W1", "E1", "boundary")
        choose("J14", "E2", "south")
        choose("N1", "J23", "none")
        choose("J01", "J06", "none")
        root.locator('[data-cp="pick-origin"]').click()
        root.locator('[data-node="J08"]').click()
        assert state()["state"]["origin"] == "J08"
        root.locator('[data-node="S2"]').click()
        assert state()["state"]["destination"] == "S2"
        # Native selects retain keyboard access to every city gate and junction.
        origin = root.locator('[data-cp="origin"]')
        origin.focus()
        origin.press("Home")
        origin.press("ArrowDown")
        assert state()["state"]["origin"] == "J02"
        for width in (736, 360, 320):
            page.set_viewport_size({"width": width, "height": 1600})
            page.wait_for_timeout(250)
            assert root.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            overlap = root.locator(".cp-node button").evaluate_all(
                """els=>{const r=els.map(e=>e.getBoundingClientRect());
                return r.some((a,i)=>r.some((b,j)=>j>i&&
                Math.min(a.right,b.right)-Math.max(a.left,b.left)>1&&
                Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1));}"""
            )
            assert not overlap, f"Overlapping road junction controls at {width}"
        root.screenshot(path=str(OUT / "city-24-mobile.png"))
        page.emulate_media(color_scheme="dark", reduced_motion="reduce")
        page.set_viewport_size({"width": 900, "height": 1500})
        choose("W1", "E2", "none")
        page.wait_for_timeout(250)
        root.screenshot(path=str(OUT / "city-24-dark.png"))
        report.update(
            node_counts=True,
            desktop_and_mobile=True,
            keyboard_and_map_selection=True,
            light_and_dark=True,
            reduced_motion=True,
        )
        browser.close()
    assert not report["errors"], report["errors"]
    (OUT / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("24-node plan, OD selection, closures, route costs, keyboard and mobile verified")


if __name__ == "__main__":
    main()
