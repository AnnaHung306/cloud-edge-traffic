"""Film every stored frame through the normal app's real replay controls.

No simulation rerun, page replacement, mock API or scene selection is used.
Film captions are post-production annotations derived from the same frames.
"""

import argparse
import hashlib
import json
import subprocess

import imageio_ffmpeg
from playwright.sync_api import expect, sync_playwright

from experiments.advance_matrix import ROOT, read
from experiments.hybrid_matrix import OUT as MATRIX
from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH

OUT = ROOT / "results/presentation-videos"
LABELS = {"commute": "一般通勤", "offpeak": "離峰", "surge": "集中車潮", "random": "隨機故障"}
FILENAMES = {
    "commute": "01-commute",
    "offpeak": "02-offpeak",
    "surge": "03-surge",
    "random": "04-random-failure",
}
FPS, INTRO, OUTRO = 6, 18, 24


def stamp(seconds):
    centis = round(seconds * 100)
    return (
        f"{centis // 360000}:{centis // 6000 % 60:02d}:{centis // 100 % 60:02d}.{centis % 100:02d}"
    )


def camera(frame, index, count, scenario):
    if scenario == "random":
        first = next(
            (
                i
                for i in frame["incidents"]
                if i["incident_id"] == "breakdown-001" and i["status"] != "cleared"
            ),
            None,
        )
        if first:
            return first["intersection_id"]
    fraction = index / max(1, count - 1)
    return (
        "J11"
        if 0.2 <= fraction < 0.35
        else "J08"
        if 0.35 <= fraction < 0.5
        else "J03"
        if 0.5 <= fraction < 0.6
        else ""
    )


def subtitles(path, scenario, frames, metric):
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1440",
        "PlayResY: 1080",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        "Style: Header,Microsoft JhengHei,30,&H00F4EEE5,&H00F4EEE5,&H001B1209,&H001B1209,0,0,0,0,100,100,0,0,1,1,0,8,20,20,7,1",
        "Style: Footer,Microsoft JhengHei,26,&H00F4EEE5,&H00F4EEE5,&H001B1209,&H001B1209,0,0,0,0,100,100,0,0,1,1,0,2,15,15,6,1",
        "[Events]",
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    duration = (INTRO + len(frames) + OUTRO) / FPS
    title = f"{LABELS[scenario]}｜無燈號自適應｜真正 SUMO 實測回放（約30倍速）"
    lines.append(f"Dialogue: 0,0:00:00.00,{stamp(duration)},Header,,0,0,0,,{title}")
    intro = f"表格對應完整場次｜車流種子74｜共{metric['requested']}輛\\N全部{len(frames)}個保存影格均納入；此片是單次實測，非多次平均代表選片"
    lines.append(f"Dialogue: 0,0:00:00.00,{stamp(INTRO / FPS)},Footer,,0,0,0,,{intro}")
    for index, f in enumerate(frames):
        start = (INTRO + index) / FPS
        active = sum(i["status"] != "cleared" for i in f["incidents"])
        cleared = sum(i["status"] == "cleared" for i in f["incidents"])
        modes = [j["decision"].get("adaptive", {}) for j in f["junctions"]]
        platoons = sum(a.get("strategy") == "platoon" for a in modes)
        label = camera(f, index, len(frames), scenario) or "全24路口"
        second = f"鏡頭 {label}｜成組模式 {platoons} 口｜事故中 {active} 件／已清障 {cleared} 件"
        text = f"模擬 {f['time']:g} s｜抵達 {f['arrived']}/{metric['requested']}｜路上 {f['active']}｜待發車 {f['pending']}\\N{second}"
        lines.append(f"Dialogue: 0,{stamp(start)},{stamp(start + 1 / FPS)},Footer,,0,0,0,,{text}")
    text = f"全數抵達 {metric['cohort_completed']}/{metric['requested']}｜平均全旅程停車 {metric['completed_mean_stop_seconds']:.3f} 秒\\N含發車等待的平均耗時 {metric['restricted_mean_elapsed_seconds']:.3f} 秒｜本輪單一種子；與表格相同場次"
    lines.append(
        f"Dialogue: 0,{stamp((INTRO + len(frames)) / FPS)},{stamp(duration)},Footer,,0,0,0,,{text}"
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def capture(page, row, metric):
    scenario, run_id = row["scenario"], row["run_id"]
    source = ROOT / "results" / run_id / "frames.ndjson"
    frames = [json.loads(line) for line in source.open(encoding="utf-8")]
    assert (
        frames[-1]["arrived"] == metric["requested"]
        and frames[-1]["active"] == frames[-1]["pending"] == 0
    )
    prefix = FILENAMES[scenario]
    output = OUT / f"{prefix}.mp4"
    assert not output.exists() and not (OUT / "mp4" / output.name).exists(), (
        "Preserve already delivered media"
    )
    ass = OUT / f"{prefix}.ass"
    subtitles(ass, scenario, frames, metric)
    page.goto("http://127.0.0.1:8080")
    page.locator("#refresh-runs").click()
    page.locator(f'#runs tr[data-run="{run_id}"]').get_by_role("button", name="回放").click()
    expect(page.locator("#replay-name")).to_have_text(run_id)
    expect(page.locator("#sim-time")).to_have_text(f"{frames[0]['time']:,.1f}".removesuffix(".0"))
    page.locator("#zoom-reset").click()
    canvas = page.locator(".map-wrap")
    canvas.scroll_into_view_if_needed()
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-n",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-framerate",
        str(FPS),
        "-i",
        "pipe:0",
        "-vf",
        f"scale=1440:950:force_original_aspect_ratio=decrease,pad=1440:1080:(ow-iw)/2:(oh-ih)/2:color=0x09121b,subtitles={ass.name}",
        "-r",
        "30",
        "-c:v",
        "libx264",
        "-crf",
        "20",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        output.name,
    ]
    records, previous_camera, first, last = [], "", None, None
    with (OUT / f"{prefix}-encoding.log").open("wb") as log:
        process = subprocess.Popen(command, cwd=OUT, stdin=subprocess.PIPE, stderr=log)
        try:
            for index, frame in enumerate(frames):
                if index:
                    with page.expect_response(
                        lambda r, index=index: (
                            "/api/replay?" in r.url
                            and f"run={run_id}" in r.url
                            and f"index={index}" in r.url
                        )
                    ):
                        page.locator("#replay-range").evaluate(
                            "(el, value) => {el.value=value; el.dispatchEvent(new Event('input',{bubbles:true}));}",
                            str(index),
                        )
                    expect(page.locator("#sim-time")).to_have_text(
                        f"{frame['time']:,.1f}".removesuffix(".0")
                    )
                target = camera(frame, index, len(frames), scenario)
                if target != previous_camera:
                    page.locator("#focus-node").select_option(target)
                    if not target:
                        page.locator("#zoom-reset").click()
                    previous_camera = target
                canvas.scroll_into_view_if_needed()
                picture = canvas.screenshot(type="jpeg", quality=90, animations="disabled")
                if first is None:
                    first = picture
                    for _ in range(INTRO):
                        process.stdin.write(first)
                process.stdin.write(picture)
                last = picture
                records.append(
                    {
                        "frame_index": index,
                        "simulation_time": frame["time"],
                        "video_start_seconds": (INTRO + index) / FPS,
                        "camera": target or "city",
                        "native_arrived": frame["arrived"],
                        "native_active": frame["active"],
                        "screenshot_sha256": hashlib.sha256(picture).hexdigest(),
                    }
                )
                if index == round(0.75 * (len(frames) - 1)):
                    (OUT / f"{prefix}-poster.jpg").write_bytes(picture)
                if index % 80 == 0:
                    print("FILM", scenario, index, "/", len(frames), frame["time"], flush=True)
            for _ in range(OUTRO):
                process.stdin.write(last)
        finally:
            process.stdin.close()
            code = process.wait()
        assert code == 0, (OUT / f"{prefix}-encoding.log").read_text(errors="replace")
    evidence = {
        "status": "encoded",
        "source_hash": IMPLEMENTATION_HASH,
        "scenario": scenario,
        "run_id": run_id,
        "seed": row["config"]["seed"],
        "incident_seed": row["config"]["incident_seed"],
        "selection": "Exact frozen table run; all saved native frames; no cherry-picked alternative run.",
        "statistical_scope": "One paired seed, not a repeated-run population mean.",
        "source_file": source.relative_to(ROOT).as_posix(),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "output": output.name,
        "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "frames_captured": len(records),
        "expected_seconds": (INTRO + len(frames) + OUTRO) / FPS,
        "frames": records,
        "metric": {
            k: metric[k]
            for k in (
                "requested",
                "cohort_completed",
                "completed_mean_stop_seconds",
                "restricted_mean_elapsed_seconds",
            )
        },
    }
    atomic_json(OUT / f"{prefix}.json", evidence)
    print("ENCODED", output.name, output.stat().st_size, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=LABELS)
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    study, comparison = read(MATRIX / "study.json"), read(MATRIX / "comparison.json")
    assert study["status"] == "complete" and study["source_hash"] == IMPLEMENTATION_HASH
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1100}, reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for scenario in LABELS:
            if args.scenario and scenario != args.scenario:
                continue
            row = next(
                r
                for r in study["cases"]
                if r["scenario"] == scenario and r["config"]["mode"] == "reservation"
            )
            metric = next(r for r in comparison["runs"] if r["run_id"] == row["run_id"])
            capture(page, row, metric)
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
