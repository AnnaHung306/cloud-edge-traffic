"""Normal web form, real SUMO, durable reload/replay and the measured 36-cell UI."""

import argparse
import json
import math
import time

from playwright.sync_api import expect, sync_playwright

from experiments.advance_matrix import ROOT, validate
from experiments.archive_source import archive
from experiments.hybrid_matrix import OUT
from experiments.peak_storage import atomic_json
from experiments.peak_worker_evidence import worker_plan_evidence
from simulation.runner import IMPLEMENTATION_HASH

BASE = "http://127.0.0.1:8080"
BROWSER = OUT / "browser"


def stopped_hold(frame):
    if frame["time"] < 100:
        return None
    stopped = {v["id"] for v in frame["vehicles"] if v["speed"] == 0}
    return next(
        (
            c
            for j in frame["junctions"]
            for c in j["decision"].get("vehicle_commands", [])
            if c["action"] == "HOLD"
            and c["vehicle_id"] in stopped
            and 0 <= c["distance"] <= 45
            and c["reason"] != "approach_at_road_limit"
        ),
        None,
    )


def replay(page, run_id, predicate):
    chosen = None
    for index, line in enumerate(
        (ROOT / "results" / run_id / "frames.ndjson").open(encoding="utf-8")
    ):
        frame = json.loads(line)
        match = predicate(frame)
        if match:
            chosen = index, frame, match
            break
    assert chosen is not None, ("No native frame matches", run_id)
    index, frame, match = chosen
    page.locator("#refresh-runs").click()
    page.locator(f'#runs tr[data-run="{run_id}"]').get_by_role("button", name="回放").click()
    expect(page.locator("#replay-name")).to_have_text(run_id)
    with page.expect_response(lambda r: "/api/replay?" in r.url and f"index={index}" in r.url):
        page.locator("#replay-range").fill(str(index))
        page.locator("#replay-range").dispatch_event("input")
    expect(page.locator("#sim-time")).to_have_text(f"{frame['time']:g}")
    return frame, match


def main():
    parser = argparse.ArgumentParser()
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--matrix-only", action="store_true")
    options.add_argument("--container-control", action="store_true")
    args = parser.parse_args()
    BROWSER.mkdir(exist_ok=True)
    target = BROWSER / (
        "matrix-verification.json"
        if args.matrix_only
        else "container-verification.json"
        if args.container_control
        else "verification.json"
    )
    prefix = "container-" if args.container_control else ""
    evidence = {"entry": BASE, "source_hash": IMPLEMENTATION_HASH, "page_errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: evidence["page_errors"].append(str(e)))
        page.goto(BASE)
        expect(page.locator("[name=reservation_policy]")).to_have_value("hybrid")
        if not args.matrix_only:
            assert page.request.get(BASE + "/api/live").json()["status"] != "running"
            page.locator("[name=demand_profile]").select_option("offpeak")
            expect(page.locator("#demand-scope")).to_contain_text("固定幹道起終點")
            page.locator("[name=demand_profile]").select_option("legacy")
            expect(page.locator("[name=traffic_pattern]")).to_be_enabled()
            expect(page.locator("#demand-scope")).to_contain_text("地圖起終點")
            evidence["fixed_arterial_and_custom_od_explained"] = True
            page.locator("[name=demand_profile]").select_option("offpeak")
            page.locator("[name=incident_mode]").select_option("off")
            page.locator("[name=demand_plan]").select_option("arterial_city")
            if args.container_control:
                page.locator("[name=planner_location]").select_option("container")
                page.locator("[name=control_location]").select_option("cloud")
            for name, value in {
                "vehicles": "48",
                "seed": "76" if args.container_control else "75",
                "demand_seconds": "300",
                "max_seconds": "1800",
                "incident_seed": "777",
            }.items():
                page.locator(f"[name={name}]").fill(value)
            page.locator("#experiment").screenshot(path=str(BROWSER / (prefix + "normal-form.png")))
            with page.expect_response(
                lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
            ) as response:
                page.locator("#start").click()
            assert response.value.status == 202
            accepted = response.value.json()
            run_id = accepted["run_id"]
            assert accepted["config"]["demand_plan"] == "arterial_city"
            assert accepted["config"]["reservation_policy"] == "hybrid"
            evidence["run_id"] = run_id
            atomic_json(target, evidence)
            print("Normal form native run", run_id, flush=True)
            deadline = time.monotonic() + 1200
            while True:
                state = page.request.get(BASE + "/api/live").json()
                assert state["run_id"] == run_id and state["status"] != "failed", state.get("error")
                if state["status"] == "completed":
                    break
                assert time.monotonic() < deadline
                page.wait_for_timeout(750)
            row = {"run_id": run_id, "case_id": "browser-form", "config": accepted["config"]}
            validate(row, IMPLEMENTATION_HASH)
            assert row["summary"]["completed"] == 48
            archive(run_id)
            if args.container_control:
                assert row["summary"]["control_location"] == "cloud"
                assert row["summary"]["control_requests"] > 0
                evidence["worker"] = worker_plan_evidence(
                    row, BROWSER / "container-worker-plan.json"
                )
                evidence["control_location"] = row["summary"]["control_location"]
                evidence["actual_control_requests"] = row["summary"]["control_requests"]
            expect(page.locator("#eta-summary")).to_contain_text("48/48", timeout=15000)
            page.reload()
            frame, command = replay(
                page,
                run_id,
                lambda f: next(
                    (
                        c
                        for j in f["junctions"]
                        for c in j["decision"].get("vehicle_commands", [])
                        if c.get("appointment")
                        and c["distance"] >= 100
                        and c["action"] == "GUIDE"
                        and next(
                            (v["speed"] for v in f["vehicles"] if v["id"] == c["vehicle_id"]), 0
                        )
                        > 0.1
                    ),
                    None,
                ),
            )
            page.locator("#vehicle").select_option(command["vehicle_id"])
            expect(page.locator("#command-detail")).to_contain_text("遠處預約")
            expect(page.locator("#command-detail")).to_contain_text("另驗安全放行")
            page.locator(".map-wrap").screenshot(path=str(BROWSER / (prefix + "native-city.png")))
            page.locator("#command-detail").screenshot(
                path=str(BROWSER / (prefix + "advance-command.png"))
            )
            page.locator(".reservation-panel").screenshot(
                path=str(BROWSER / (prefix + "advance-calendar.png"))
            )
            evidence["reloaded_native_appointment"] = {
                "time": frame["time"],
                "vehicle_id": command["vehicle_id"],
                "distance": command["distance"],
                "speed_ceiling_mps": command["speed_ceiling_mps"],
                "appointment": command["appointment"],
                "action": command["action"],
            }
            page.locator("#read-cloud-history").click()
            expect(page.locator("#cloud-history-status")).to_contain_text("24", timeout=15000)
            evidence["cloud_history_reloaded"] = True
        else:
            data = page.request.get(BASE + "/api/hybrid-matrix").json()
            assert data["status"] == "complete" and data["source_hash"] == IMPLEMENTATION_HASH
            assert len(data["cells"]) == 36 and len(data["runs"]) == 12
            page.locator("#read-hybrid").click()
            expect(page.locator("#hybrid-rows tr")).to_have_count(36)
            for row in data["cells"]:
                loc = page.locator(
                    f'#hybrid-rows tr[data-run="{row["run_id"]}"][data-profile="{row["profile"]}"]'
                )
                expect(loc).to_contain_text(
                    f"{row['cohort_completed']}／{row['cohort_unfinished']}／{row['cohort_not_inserted']}"
                )

                def display(value):
                    return page.evaluate(
                        "n => n == null ? '—' : Number(n).toLocaleString('zh-TW', {maximumFractionDigits:2})",
                        value,
                    )

                expected = {
                    1: f"{row['completed_passes']}／{row['unfinished_approaches']}",
                    2: display(row["mean_approach_stop_seconds"])
                    + "／"
                    + display(row["p95_approach_stop_seconds"]),
                    3: display(row["stop_free_percent"]),
                    5: display(row["restricted_mean_elapsed_seconds"]),
                    6: display(row["pending_vehicle_seconds"]),
                    7: display(row["exterior_pending_vehicle_seconds"]),
                }
                for column, value in expected.items():
                    expect(loc.locator("td").nth(column)).to_have_text(value)
            section = page.locator("#hybrid-matrix")
            page.set_viewport_size(
                {
                    "width": 1800,
                    "height": min(8192, math.ceil(section.bounding_box()["height"]) + 100),
                }
            )
            section.scroll_into_view_if_needed()
            section.screenshot(path=str(BROWSER / "matrix-36.png"))
            for group in ("commute", "offpeak", "surge", "random"):
                page.locator("#hybrid-filter").select_option(group)
                expect(page.locator("#hybrid-rows tr")).to_have_count(9)
                section.screenshot(path=str(BROWSER / f"matrix-{group}.png"))
            page.locator("#hybrid-filter").select_option("all")
            expect(page.locator("#hybrid-rows tr")).to_have_count(36)
            incident = next(
                r for r in data["runs"] if r["scenario"] == "random" and r["mode"] == "reservation"
            )
            frame, match = replay(
                page,
                incident["run_id"],
                lambda f: next(
                    (i for i in f["incidents"] if i["status"] not in ("cleared", "braking")), None
                ),
            )
            page.locator("#incident-list").screenshot(path=str(BROWSER / "native-rescue.png"))
            evidence["random_rescue_frame"] = {"time": frame["time"], "incident": match}
            surge = next(
                r for r in data["runs"] if r["scenario"] == "surge" and r["mode"] == "reservation"
            )
            dense, selected = replay(
                page,
                surge["run_id"],
                lambda f: next(
                    (
                        j
                        for j in f["junctions"]
                        if j["decision"].get("adaptive", {}).get("strategy") == "platoon"
                        and any(c["action"] == "ENTER" for c in j["decision"]["vehicle_commands"])
                    ),
                    None,
                ),
            )
            expect(page.locator("#reservation-heading")).to_contain_text("無燈號智慧調度")
            expect(page.locator("#reservation-heading")).to_contain_text("成組放行")
            command = next(
                c for c in selected["decision"]["vehicle_commands"] if c["action"] == "ENTER"
            )
            page.locator("#vehicle").select_option(command["vehicle_id"])
            expect(page.locator("#command-detail")).to_contain_text("成組放行")
            page.locator("#focus-node").select_option(selected["intersection_id"])
            page.locator(".map-wrap").screenshot(path=str(BROWSER / "adaptive-platoon.png"))
            page.locator(".reservation-panel").screenshot(path=str(BROWSER / "adaptive-status.png"))
            evidence["native_adaptive_platoon"] = {
                "time": dense["time"],
                "run_id": surge["run_id"],
                "junction": selected["intersection_id"],
                "adaptive": selected["decision"]["adaptive"],
                "command": command,
            }
            held_frame, held_command = replay(
                page,
                surge["run_id"],
                stopped_hold,
            )
            page.locator("#vehicle").select_option(held_command["vehicle_id"])
            expect(page.locator("#command-detail")).to_contain_text("HOLD")
            expect(page.locator("#selected")).to_contain_text("0.00 km/hr")
            page.locator("#command-detail").screenshot(
                path=str(BROWSER / "native-stopped-hold.png")
            )
            evidence["native_stopped_hold"] = {
                "time": held_frame["time"],
                "command": held_command,
                "observed_car": next(
                    v for v in held_frame["vehicles"] if v["id"] == held_command["vehicle_id"]
                ),
                "run_id": surge["run_id"],
            }
            commute = next(
                r for r in data["runs"] if r["scenario"] == "commute" and r["mode"] == "reservation"
            )
            busy, _ = replay(
                page,
                commute["run_id"],
                lambda f: f["time"] >= 450 and len(f["vehicles"]) >= 80,
            )
            page.locator("#focus-node").select_option("")
            page.locator("#zoom-reset").click()
            page.locator(".map-wrap").screenshot(path=str(BROWSER / "native-commute-city.png"))
            page.locator("#focus-node").select_option("J11")
            expect(page.locator("#focus-node")).to_have_value("J11")
            page.locator(".map-wrap").screenshot(path=str(BROWSER / "native-commute-junction.png"))
            evidence["busy_native_replay"] = {
                "run_id": commute["run_id"],
                "time": busy["time"],
                "active": len(busy["vehicles"]),
                "focused_junction": "J11",
            }
            evidence["verified_cells"] = 36
            evidence["filter_each_scenario"] = 9
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
            "Mobile viewport overflow"
        )
        assert page.evaluate('matchMedia("(prefers-reduced-motion: reduce)").matches')
        evidence.update(mobile_width=390, reduced_motion=True)
        assert not evidence["page_errors"], evidence["page_errors"]
        evidence["status"] = "passed"
        atomic_json(target, evidence)
        browser.close()
    print("Normal browser verification passed", flush=True)


if __name__ == "__main__":
    main()
