"""Read-only normal-page check during study; compare recorded phases to native XML."""

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/peak/browser"


def main():
    OUT.mkdir(exist_ok=True)
    study = json.loads((ROOT / "results/peak/study.json").read_text(encoding="utf-8"))
    case = next(
        r
        for r in study["cases"]
        if r.get("status") == "complete" and r["config"]["mode"] == "fixed"
    )
    folder = ROOT / "results" / case["run_id"]
    meta = json.loads((folder / "scenario.json").read_text(encoding="utf-8"))
    frames = [json.loads(line) for line in (folder / "frames.ndjson").open(encoding="utf-8")]
    xml = ET.parse(folder / "network.net.xml").getroot()
    definitions = {}
    for j in meta["junctions"]:
        definitions[j] = {
            "phases": [p.get("state") for p in xml.find(f"tlLogic[@id='{j}']").findall("phase")][
                ::3
            ],
            "links": [
                {
                    "lane": c.get("from") + "_" + c.get("fromLane"),
                    "outgoing": c.get("to"),
                    "index": int(c.get("linkIndex")),
                }
                for c in xml.findall("connection")
                if c.get("tl") == j
            ],
        }
    compact = {k: meta[k] for k in ("profiles", "points", "movements")}
    records = [j for f in frames for j in f["junctions"]]
    report = {"entry": "http://127.0.0.1:8080", "run_id": case["run_id"], "page_errors": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, reduced_motion="reduce")
        page.on("pageerror", lambda e: report["page_errors"].append(str(e)))
        page.goto(report["entry"])
        page.locator("#read-research").click()
        expect(page.locator("#research-data")).to_contain_text("歷史版本資料")
        expect(page.locator("#research-data")).to_contain_text("排除排定停車")
        expect(page.locator('[name="origin"] option')).to_have_count(32)
        assert page.locator('[name="mode"] option[value="fixed"]').is_enabled()
        assert page.locator('[name="mode"] option[value="local"]').is_enabled()
        assert page.locator('[name="mode"] option[value="cloud"]').is_disabled()
        decoded = page.evaluate(
            """async ({records,meta})=>{const {recordedSignals}=await import('/native-signal-view.js');return records.map(j=>recordedSignals(j,meta));}""",
            {"records": records, "meta": compact},
        )
        checks = 0
        transition_fixes = 0
        for junction, result in zip(records, decoded):
            count = meta["profiles"][junction["intersection_id"]]
            names = (
                ["東西直行／右轉", "東西保護左轉", "南北直行／右轉", "南北保護左轉"]
                if count == 3
                else ["西側進口全行向", "東側進口全行向", "南側進口全行向", "北側進口全行向"]
            )
            phase = names.index(junction["phase_name"])
            transition_fixes += phase != junction["phase"]
            definition = definitions[junction["intersection_id"]]
            states = definition["phases"][phase]
            if junction["stage"] == "yellow":
                states = states.replace("G", "y")
            elif junction["stage"] == "all-red":
                states = "r" * len(states)
            expected = {(l["lane"], l["outgoing"]): states[l["index"]] for l in definition["links"]}
            actual = {(l["lane"], l["outgoing"]): l["state"] for l in result["signals"]}
            assert actual == expected, (junction["intersection_id"], phase, junction["stage"])
            checks += 1
        row = page.locator(f'tr[data-run="{case["run_id"]}"]')
        row.get_by_role("button", name="回放").click()
        expect(page.locator("#replay-name")).to_have_text(case["run_id"])
        index = min(range(len(frames)), key=lambda i: abs(frames[i]["time"] - 600))
        page.locator("#replay-range").fill(str(index))
        expect(page.locator("#sim-time")).to_contain_text(
            str(int(frames[index]["time"])), timeout=15000
        )
        page.locator("#focus-node").select_option("J08")
        page.locator(".map-wrap").screenshot(path=str(OUT / "native-signals-replay.png"))
        expect(page.locator("#flow-live")).to_contain_text("實際停等")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
        report.update(
            native_phase_decodes_verified=checks,
            post_update_phase_transitions_corrected=transition_fixes,
            normal_replay=True,
            mobile_no_overflow=True,
            reduced_motion=True,
            historical_waiting_definition_disclosed=True,
            web_sha256={
                str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted((ROOT / "web").rglob("*"))
                if path.suffix in (".js", ".css", ".html")
            },
        )
        browser.close()
    assert not report["page_errors"]
    (OUT / "readback.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"Verified {checks} recorded junction states against native XML; normal saved replay and mobile passed",
        flush=True,
    )


if __name__ == "__main__":
    main()
