"""Verify km/hr through the normal application and real saved/new SUMO runs."""

import json
import time

from playwright.sync_api import expect, sync_playwright

from experiments.advance_matrix import ROOT, validate
from experiments.verify_hybrid_browser import replay, stopped_hold
from simulation.runner import IMPLEMENTATION_HASH

BASE = "http://127.0.0.1:8080"
OUT = ROOT / "results/speed-unit/browser"


def native_command(frame, vid):
    return next(
        c
        for j in frame["junctions"]
        for c in j["decision"].get("vehicle_commands", [])
        if c["vehicle_id"] == vid
    )


def verify_saved_modes():
    """Exercise non-reservation commands and merge guidance on normal saved replays."""
    checks = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, timeout=20000)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE)
        matrix = page.request.get(BASE + "/api/hybrid-matrix").json()
        for mode in ("fixed", "local"):
            rid = next(
                r["run_id"]
                for r in matrix["runs"]
                if r["scenario"] == "commute" and r["mode"] == mode
            )
            frame, vehicle = replay(
                page,
                rid,
                lambda f: next(
                    (v for v in f["vehicles"] if v["speed"] > 0),
                    None,
                ),
            )
            page.locator("#vehicle").select_option(vehicle["id"])
            expect(page.locator("#selected")).to_contain_text("km/hr")
            expect(page.locator("#command-detail")).not_to_contain_text("m/s")
            checks.append(
                {
                    "mode": mode,
                    "run_id": rid,
                    "time_s": frame["time"],
                    "text": page.locator("#selected").inner_text(),
                }
            )
        rid = next(
            r["run_id"]
            for r in matrix["runs"]
            if r["scenario"] == "random" and r["mode"] == "reservation"
        )
        frame, pair = replay(
            page,
            rid,
            lambda f: next(
                (
                    (vid, g)
                    for vid, g in f.get("merge_guidance", {}).items()
                    if isinstance(g.get("speed_ceiling_mps"), (int, float))
                ),
                None,
            ),
        )
        page.locator("#vehicle").select_option(pair[0])
        expect(page.locator("#command-detail")).to_contain_text("km/hr")
        page.locator("#command-detail").screenshot(path=str(OUT / "merge-command.png"))
        checks.append(
            {
                "mode": "merge",
                "run_id": rid,
                "time_s": frame["time"],
                "text": page.locator("#command-detail").inner_text(),
            }
        )
        assert not errors, errors
        browser.close()
    (OUT / "saved-mode-verification.json").write_text(
        json.dumps({"status": "passed", "checks": checks}, ensure_ascii=False, indent=2), "utf-8"
    )
    print(json.dumps(checks, ensure_ascii=False, indent=2))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    evidence = {"entry": BASE, "display_source_hash": IMPLEMENTATION_HASH, "page_errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, timeout=20000)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: evidence["page_errors"].append(str(e)))
        page.goto(BASE)
        result = page.evaluate("""async()=>{
          const u=await import('/speed-units.js');
          return [u.formatSpeed(10.8),u.formatSpeed(11.084),u.formatSpeed(0)];
        }""")
        assert result == ["38.88 km/hr", "39.90 km/hr", "0.00 km/hr"], result
        assert page.request.get(BASE + "/api/live").json()["status"] != "running"
        for name, value in {
            "demand_profile": "offpeak",
            "incident_mode": "off",
            "demand_plan": "arterial_city",
        }.items():
            page.locator(f"[name={name}]").select_option(value)
        for name, value in {
            "vehicles": "24",
            "seed": "77",
            "demand_seconds": "120",
            "max_seconds": "1800",
            "incident_seed": "777",
        }.items():
            page.locator(f"[name={name}]").fill(value)
        with page.expect_response(
            lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
        ) as response:
            page.locator("#start").click()
        accepted = response.value.json()
        assert response.value.status == 202, accepted
        rid = accepted["run_id"]
        print("Normal form SUMO run " + rid, flush=True)
        deadline = time.monotonic() + 900
        while True:
            state = page.request.get(BASE + "/api/live").json()
            assert state["status"] != "failed", state
            if state["status"] == "completed":
                break
            assert time.monotonic() < deadline
            page.wait_for_timeout(750)
        row = {"run_id": rid, "case_id": "speed-display", "config": accepted["config"]}
        validate(row, IMPLEMENTATION_HASH)
        assert row["summary"]["completed"] == 24, row["summary"]
        expect(page.locator("#eta-summary")).to_contain_text("24/24", timeout=15000)
        evidence["new_run"] = {"run_id": rid, "completed": 24, "validation": "passed"}
        page.reload()
        old = "20261209-143118-reservation-62300"
        frame, _ = replay(page, old, lambda f: f["time"] == 15)
        vid = "v000016"
        page.locator("#vehicle").select_option(vid)
        command = native_command(frame, vid)
        detail = page.locator("#command-detail")
        expect(detail).to_contain_text("39.90 km/hr")
        expect(detail).to_contain_text("38.88 km/hr")
        expect(detail).not_to_contain_text("m/s")
        detail.screenshot(path=str(OUT / "advance-command.png"))
        page.locator("#selected").screenshot(path=str(OUT / "selected-speed.png"))
        page.locator(".reservation-panel").screenshot(path=str(OUT / "advance-calendar.png"))
        page.screenshot(path=str(OUT / "normal-replay.png"), full_page=True)
        evidence["saved_replay"] = {
            "run_id": old,
            "time_s": frame["time"],
            "vehicle_id": vid,
            "speed_ceiling_native_mps": command["speed_ceiling_mps"],
            "speed_ceiling_km_hr": command["speed_ceiling_mps"] * 3.6,
            "text": detail.inner_text(),
        }
        matrix = page.request.get(BASE + "/api/hybrid-matrix").json()
        evidence["measurement_source_hash"] = matrix["source_hash"]
        random_run = next(
            r["run_id"]
            for r in matrix["runs"]
            if r["scenario"] == "random" and r["mode"] == "reservation"
        )
        frame, hold = replay(page, random_run, stopped_hold)
        page.locator("#vehicle").select_option(hold["vehicle_id"])
        expect(page.locator("#selected")).to_contain_text("0.00 km/hr")
        page.locator("#command-detail").screenshot(path=str(OUT / "stopped-command.png"))
        evidence["stopped_speed"] = page.locator("#selected").inner_text()
        frame, _match = replay(
            page,
            random_run,
            lambda f: next(
                (i for i in f.get("incidents", []) if i.get("rescue_access") == "park_and_walk"),
                None,
            ),
        )
        expect(page.locator("body")).to_contain_text("5.04 km/hr")
        evidence["rescue_walk_speed_km_hr"] = 5.04
        assert not evidence["page_errors"], evidence["page_errors"]
        browser.close()
    evidence["status"] = "passed"
    (OUT / "verification.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(evidence, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
