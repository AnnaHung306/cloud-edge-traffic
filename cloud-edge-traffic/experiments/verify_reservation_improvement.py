"""Normal product form -> actual SUMO -> persisted history -> reload and replay."""

import json
import math
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement/browser"
BASE = "http://127.0.0.1:8080"


def capture_comparison(page):
    """Fit the real section in the viewport after the long history table settles."""
    section = page.locator("#reservation-improvement")
    original = page.viewport_size
    height = min(8192, math.ceil(section.bounding_box()["height"]) + 80)
    page.set_viewport_size({"width": original["width"], "height": height})
    section.evaluate("el=>el.scrollIntoView({block:'start',behavior:'instant'})")
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
    bounds = section.bounding_box()
    assert bounds["y"] >= -1 and bounds["y"] + bounds["height"] <= height + 1
    page.screenshot(path=str(OUT / "measured-comparison.png"))
    page.set_viewport_size(original)


def main():
    study = json.loads((OUT.parent / "study.json").read_text(encoding="utf-8"))
    assert study["status"] == "complete"
    assert json.loads((OUT.parent / "audit.json").read_text(encoding="utf-8"))["status"] == "passed"
    OUT.mkdir(exist_ok=True)
    evidence = {"entry": BASE, "page_errors": [], "runs": [], "source_hash": IMPLEMENTATION_HASH}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda error: evidence["page_errors"].append(str(error)))
        page.goto(BASE)
        saved_items = page.request.get(BASE + "/api/runs").json()["items"]
        expect(page.locator("#runs tr")).to_have_count(len(saved_items), timeout=30000)
        comparison = page.request.get(BASE + "/api/reservation-research").json()
        assert comparison["status"] == "complete" and comparison["runs"] == 18
        assert comparison["source_hash"] == study["source_hash"] == IMPLEMENTATION_HASH
        page.locator("#read-improvement").click()
        for item in comparison["methods"]:
            expect(page.locator("#improvement-data")).to_contain_text(item["method"])
            expect(page.locator("#improvement-data")).to_contain_text(
                f"{item['completed']}/{item['requested']}"
            )
        expect(page.locator("#improvement-data img")).to_have_count(3)
        for img in page.locator("#improvement-data img").all():
            img.scroll_into_view_if_needed()
            page.wait_for_function(
                "img=>img.complete&&img.naturalWidth>0", arg=img.element_handle()
            )
        capture_comparison(page)
        assert page.request.get(BASE + "/api/reservation-figure?name=../config.json").status == 404
        expect(page.locator('[name="reservation_policy"]')).to_have_value("convoy")
        expect(page.locator('[name="receiving_policy"]')).to_have_value("physical")
        page.locator('[name="mode"]').select_option("local")
        expect(page.locator('[name="reservation_policy"]')).to_be_disabled()
        page.locator('[name="mode"]').select_option("reservation")
        expect(page.locator('[name="reservation_policy"]')).to_be_enabled()
        page.locator("#experiment").screenshot(path=str(OUT / "normal-form.png"))
        for mode, policy, receiving in (
            ("reservation", "convoy", "physical"),
            ("reservation", "legacy", "quota"),
            ("reservation", "cruise", "quota"),
            ("local", "convoy", "physical"),
        ):
            expect(page.locator("#start")).to_be_enabled(timeout=30000)
            page.locator('[name="mode"]').select_option(mode)
            recovery = (
                "off"
                if mode == "reservation" and policy in ("legacy", "cruise")
                else "legal_detour"
            )
            page.locator('[name="lane_recovery"]').select_option(recovery)
            safety = "v5" if mode == "reservation" and policy == "legacy" else "merge_safe"
            page.locator('[name="safety_profile"]').select_option(safety)
            if mode == "reservation":
                page.locator('[name="reservation_policy"]').select_option(policy)
                page.locator('[name="receiving_policy"]').select_option(receiving)
            page.locator('[name="demand_profile"]').select_option("commute_day")
            page.locator('[name="incident_mode"]').select_option("off")
            outage = mode == "reservation" and policy == "convoy"
            page.locator('[name="outage"]').set_checked(outage)
            for field, value in {
                "vehicles": "48",
                "seed": "75",
                "demand_seconds": "300",
                "max_seconds": "1800",
                "incident_seed": "777",
            }.items():
                page.locator(f'[name="{field}"]').fill(value)
            with page.expect_response(
                lambda r: r.url.endswith("/api/run") and r.request.method == "POST"
            ) as response:
                page.locator("#start").click()
            assert response.value.status == 202
            accepted = response.value.json()
            rid = accepted["run_id"]
            assert accepted["config"]["lane_recovery"] == recovery
            assert accepted["config"]["safety_profile"] == safety
            assert accepted["config"]["outage"] == outage
            if mode == "reservation":
                assert accepted["config"]["reservation_policy"] == policy
                assert accepted["config"]["receiving_policy"] == receiving
            print(f"Normal form {mode}/{policy}/{receiving} {rid}", flush=True)
            deadline = time.monotonic() + 1200
            while True:
                state = page.request.get(BASE + "/api/live").json()
                assert state["run_id"] == rid
                assert state["status"] != "failed", state.get("error")
                if state["status"] == "completed":
                    break
                assert time.monotonic() < deadline
                page.wait_for_timeout(750)
            summary = json.loads(
                (ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8")
            )
            assert summary["implementation_hash"] == IMPLEMENTATION_HASH
            assert summary["signal_lights"] == (0 if mode == "reservation" else 24)
            assert "could not finish continuous lane change" not in (
                ROOT / "results" / rid / "sumo.log"
            ).read_text(encoding="utf-8")
            if not outage:
                assert all(
                    summary.get(key, 0) == 0
                    for key in ("control_failures", "region_failures", "cloud_failures")
                )
            assert sum(summary[k] for k in ("completed", "unfinished", "not_inserted")) == 48
            if mode == "local" or policy == "convoy":
                assert (
                    summary["completed"] == 48
                    and summary["unfinished"] == summary["not_inserted"] == 0
                )
            for key in (
                "colliding_vehicle_events",
                "body_overlap_events",
                "teleports",
                "acceleration_violations",
                "unauthorized_entries",
            ):
                assert summary[key] == 0
            assert summary["physical_metrics"]["all_road_body_overlaps"] == 0
            assert summary["physical_metrics"]["braking_limit_violations"] == 0
            if outage:
                events = [
                    json.loads(line)
                    for line in (ROOT / "results" / rid / "events.ndjson").open(encoding="utf-8")
                ]
                assert sum(e.get("event") == "cloud_stopped" for e in events) == 1
                assert sum(e.get("event") == "cloud_restarted" for e in events) == 1
                assert any(
                    e.get("decision", {}).get("source") == "region-cloud-degraded" for e in events
                )
                assert summary["cloud_state_restores"] == 1
                evidence["cloud_outage_degraded_and_recovered"] = True
            expect(page.locator("#eta-summary")).to_contain_text(
                f"{summary['completed']}/48", timeout=15000
            )
            evidence["runs"].append(
                {
                    "run_id": rid,
                    "mode": mode,
                    "policy": summary["reservation_policy"],
                    "receiving": summary["receiving_policy"],
                    "completed": summary["completed"],
                    "unfinished": summary["unfinished"],
                    "not_inserted": summary["not_inserted"],
                    "outage": outage,
                }
            )
            atomic_json(OUT / "verification.json", evidence)
        row = next(r for r in study["cases"] if r["case_id"] == "commute-71-improved")
        rid = row["run_id"]
        page.reload()
        saved = page.locator(f'#runs tr[data-run="{rid}"]')
        expect(saved).to_contain_text("安全跟進")
        expect(saved).to_contain_text("480 / 0 / 0")
        saved.get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(rid)
        heavy = next(r for r in study["cases"] if r["case_id"] == "heavy-reservation")
        rid = heavy["run_id"]
        config = json.loads((ROOT / "results" / rid / "config.json").read_text(encoding="utf-8"))
        chosen = None
        for index, line in enumerate(
            (ROOT / "results" / rid / "frames.ndjson").open(encoding="utf-8")
        ):
            frame = json.loads(line)
            if frame["active"] < 50:
                continue
            for junction in frame["junctions"]:
                rows = config["reservation_topologies"][junction["intersection_id"]]["movements"]
                slots = [
                    t for t in junction["decision"].get("slots", []) if t["state"] == "committed"
                ]
                pair = next(
                    (
                        (a, b)
                        for a in slots
                        for b in slots
                        if a["ticket_id"] != b["ticket_id"]
                        and a["vehicle_id"] not in frame.get("merge_guidance", {})
                        and b["movement_id"] in rows[a["movement_id"]].get("parallel_straight", [])
                    ),
                    None,
                )
                if pair:
                    chosen = index, frame, junction["intersection_id"], pair
                    break
            if chosen:
                break
        assert chosen, "A real normal-page parallel-lane replay is required"
        page.locator(f'#runs tr[data-run="{rid}"]').get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(rid)
        page.locator("#replay-range").fill(str(chosen[0]))
        expect(page.locator("#sim-time")).to_contain_text(
            str(int(chosen[1]["time"])), timeout=15000
        )
        expect(page.locator("#reservation-heading")).to_contain_text("逐車預約")
        page.locator("#focus-node").select_option(chosen[2])
        for _ in range(3):
            page.locator("#zoom-out").click()
        page.locator("#vehicle").select_option(chosen[3][0]["vehicle_id"])
        expect(page.locator("#command-detail")).to_contain_text("預約編號")
        expect(page.locator("#command-detail")).to_contain_text(chosen[3][0]["ticket_id"])
        page.locator("#command-detail").screenshot(path=str(OUT / "vehicle-command.png"))
        page.locator(".map-wrap").screenshot(path=str(OUT / "improved-city.png"))
        page.locator("#flow-panel").screenshot(path=str(OUT / "actual-flow.png"))
        merge_frame = None
        for index, line in enumerate(
            (ROOT / "results" / rid / "frames.ndjson").open(encoding="utf-8")
        ):
            frame = json.loads(line)
            candidate = next(
                (v for v, g in frame.get("merge_guidance", {}).items() if g["stage"] == "changing"),
                None,
            )
            if candidate:
                merge_frame = index, frame, candidate
                break
        assert merge_frame, "Actual controlled local merge must appear in normal replay"
        page.locator("#replay-range").fill(str(merge_frame[0]))
        expect(page.locator("#sim-time")).to_contain_text(
            str(int(merge_frame[1]["time"])), timeout=15000
        )
        page.locator("#vehicle").select_option(merge_frame[2])
        merge_car = next(v for v in merge_frame[1]["vehicles"] if v["id"] == merge_frame[2])
        merge_edge = merge_car["lane"].rsplit("_", 1)[0]
        merge_origin = next(
            e["source"] for e in config["scenario"]["edges"] if e["id"] == merge_edge
        )
        page.locator("#focus-node").select_option(merge_origin)
        page.locator("#zoom-out").click()
        expect(page.locator("#command-detail")).to_contain_text("縮道協調")
        expect(page.locator("#command-detail")).to_contain_text("低速連續換道")
        page.locator("#command-detail").screenshot(path=str(OUT / "merge-command.png"))
        page.locator(".map-wrap").screenshot(path=str(OUT / "safe-merge.png"))
        page.locator("#read-cloud-history").click()
        expect(page.locator("#cloud-history-status")).to_contain_text("24 個路口", timeout=15000)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
        evidence.update(
            status="passed",
            mobile_no_overflow=True,
            reduced_motion=True,
            saved_480_trip_reread=True,
            cloud_history_reread=True,
            replay_run=rid,
            replay_time=chosen[1]["time"],
            parallel_replay_junction=chosen[2],
            parallel_replay_tickets=[t["ticket_id"] for t in chosen[3]],
            browser_version=browser.version,
            actual_comparison_and_three_figures=True,
            local_merge_instruction_reread=True,
            merge_replay_time=merge_frame[1]["time"],
            merge_replay_vehicle=merge_frame[2],
            merge_replay_origin=merge_origin,
        )
        browser.close()
    assert not evidence["page_errors"]
    atomic_json(OUT / "verification.json", evidence)
    print("Actual normal form, saved480-trip replay, cloud history and mobile verified", flush=True)


if __name__ == "__main__":
    main()
