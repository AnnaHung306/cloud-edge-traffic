"""Organize owned recordings and verify full decoding plus native browser playback."""

import hashlib
import json
from itertools import pairwise

import imageio_ffmpeg
from playwright.sync_api import expect, sync_playwright

from experiments.advance_matrix import read
from experiments.peak_storage import atomic_json
from experiments.presentation_video import FILENAMES, INTRO, LABELS, OUT, OUTRO
from simulation.runner import IMPLEMENTATION_HASH


def organize():
    base = OUT.resolve()
    for name in ("mp4", "posters", "source", "verification"):
        (base / name).mkdir(exist_ok=True)
    for prefix in FILENAMES.values():
        for filename, folder in (
            (prefix + ".mp4", "mp4"),
            (prefix + "-poster.jpg", "posters"),
            (prefix + ".ass", "source"),
            (prefix + ".json", "source"),
            (prefix + "-encoding.log", "verification"),
        ):
            source, dest = base / filename, base / folder / filename
            assert source.is_relative_to(base) and dest.is_relative_to(base)
            if source.exists():
                assert not dest.exists(), "Keep delivered media intact"
                source.rename(dest)
            assert dest.exists(), dest


def verify(page, scenario, prefix):
    evidence = read(OUT / "source" / f"{prefix}.json")
    assert evidence["source_hash"] == IMPLEMENTATION_HASH
    frames = evidence["frames"]
    assert [r["frame_index"] for r in frames] == list(range(len(frames)))
    assert all(b["simulation_time"] > a["simulation_time"] for a, b in pairwise(frames))
    path = (OUT / "mp4" / f"{prefix}.mp4").resolve()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == evidence["output_sha256"]
    decoder = imageio_ffmpeg.read_frames(str(path))
    metadata = next(decoder)
    decoder.close()
    count, decoded_seconds = imageio_ffmpeg.count_frames_and_secs(str(path))
    assert count == 5 * (INTRO + len(frames) + OUTRO)
    assert (
        metadata["codec"] == "h264" and metadata["size"] == (1440, 1080) and metadata["fps"] == 30
    )
    page.goto(path.as_uri())
    video = page.locator("video")
    expect(video).to_be_visible()
    page.wait_for_function("document.querySelector('video').readyState >= 2")
    actual = video.evaluate(
        "v=>({width:v.videoWidth,height:v.videoHeight,duration:v.duration,error:v.error?.message||null})"
    )
    assert actual["width"] == 1440 and actual["height"] == 1080 and not actual["error"]
    assert abs(actual["duration"] - evidence["expected_seconds"]) < 0.05
    video.evaluate("async v=>{v.muted=true;await v.play();}")
    page.wait_for_function("document.querySelector('video').currentTime > .25")
    before = video.evaluate("v=>v.currentTime")
    page.wait_for_timeout(500)
    after = video.evaluate("v=>v.currentTime")
    assert after > before + 0.2
    video.evaluate("v=>v.pause()")
    middle = (INTRO + len(frames) * 0.28) / 6
    if scenario == "random":
        incident_frame = next(
            f for f in frames if f["camera"] == "J16" and f["simulation_time"] >= 220
        )
        middle = incident_frame["video_start_seconds"]
    captures = []
    for label, time in (("scene", middle), ("summary", actual["duration"] - 1)):
        video.evaluate("(v,t)=>{v.currentTime=t}", time)
        page.wait_for_function(
            "t=>{const v=document.querySelector('video');return !v.seeking&&v.readyState>=2&&Math.abs(v.currentTime-t)<.1}",
            arg=time,
        )
        file = OUT / "verification" / f"{prefix}-{label}.png"
        video.screenshot(path=str(file))
        captures.append(
            {
                "file": file.relative_to(OUT).as_posix(),
                "video_second": time,
                "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
            }
        )
    return {
        "scenario": scenario,
        "file": path.relative_to(OUT).as_posix(),
        "run_id": evidence["run_id"],
        "duration_seconds": actual["duration"],
        "decoded_frames": count,
        "native_frames": len(frames),
        "codec": "H.264",
        "width": 1440,
        "height": 1080,
        "bytes": path.stat().st_size,
        "sha256": evidence["output_sha256"],
        "playback_time_before": before,
        "playback_time_after": after,
        "screenshots": captures,
        "selection": evidence["selection"],
        "seed": evidence["seed"],
        "full_decode_seconds": decoded_seconds,
    }


def main():
    organize()
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1080})
        page.on("pageerror", lambda e: errors.append(str(e)))
        results = [verify(page, scenario, prefix) for scenario, prefix in FILENAMES.items()]
        assert not errors, errors
        browser.close()
    atomic_json(
        OUT / "verification/verification.json",
        {
            "status": "passed",
            "source_hash": IMPLEMENTATION_HASH,
            "normal_app_entry": "http://127.0.0.1:8080",
            "all_native_frames_included": True,
            "selection": "One source-matched run per scenario; population representativeness not estimated.",
            "videos": results,
            "page_errors": errors,
        },
    )
    lines = [
        "# 報告用實測回放錄影",
        "",
        "四支MP4均來自本輪表格對應的無燈號實驗；每個保存影格都從正常網頁回放擷取，再加上資料字幕。沒有刪除塞車時間段，也沒有在不同程式版本中挑片。",
        "",
        "平均數是這一場車輛的平均，每種情境目前一組車流種子74。這些影片與表格一致，並非多次實驗中選出的平均代表片。事件種子與完整run_id見source內的JSON。",
        "",
        "|情境|影片|長度|原生保存影格|",
        "|---|---|---:|---:|",
    ]
    for v in results:
        lines.append(
            f"|{LABELS[v['scenario']]}|[播放MP4]({v['file']})|{v['duration_seconds']:.2f}秒|{v['native_frames']}張，全部納入|"
        )
    lines += [
        "",
        "- 格式：1440×1080、H.264、30fps、無音軌，適合插入報告並自行口頭說明。",
        "- 每個原生保存影格呈現1/6秒；原生資料多為5秒一張，約30倍時間壓縮。片頭3秒、片尾4秒另作資訊說明。",
        "- 預先固定全城→J11大路口→J08大路口→J03小路口→全城鏡頭；故障片在第一件事故期間優先近看J16中路口。J11、J08為單向三車道，J16為單向雙車道，J03為單向單車道。改變的是鏡頭，完整時間線持續前進。",
        "- 字幕的車數、事故數、成組模式路口數及結算值均取自同一場原始資料。",
        "- `source/`：字幕、來源與逐格時間／截圖雜湊；`posters/`：原網頁截圖；`verification/`：解碼、瀏覽器實播證據與截圖。",
        "- 四片均完整解碼，且已在Chrome原生影片播放器確認能播放、時間前進、跳轉中段與片尾；畫面待使用者確認。",
        "- 第一次未完成錄影的五個測試檔已按列示範圍清除；修正說明保存在verification/recording-notes.json。",
        "",
        "[故障分析與可借用策略](../incident-review/README.md)｜[本輪完整數據](../hybrid-matrix/README.md)",
        "",
        f"來源程式：`{IMPLEMENTATION_HASH}`。本次只新增分析與錄影工具，交通控制與正式數據保持同版；維持本機。",
    ]
    (OUT / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "passed",
                "videos": [
                    (v["file"], v["duration_seconds"], v["decoded_frames"]) for v in results
                ],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
