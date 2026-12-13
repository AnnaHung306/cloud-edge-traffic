"""Refresh current report media/PDF, with evidence from its actual printed pages."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "deliverables/雲邊交通專題_簡報與報告"
QA = OUT / "qa/speed-unit"


def main():
    QA.mkdir(parents=True, exist_ok=True)
    src = ROOT / "results/speed-unit/browser/advance-command.png"
    shutil.copy2(src, OUT / "assets/command.png")
    manifest_path = OUT / "素材來源.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    record = next(r for r in manifest if r["asset"] == "command.png")
    record.update(
        source=src.relative_to(ROOT).as_posix(),
        sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
        kind="正常網頁實際回放截圖；速度以 km/hr 顯示",
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, timeout=20000)
        tab = browser.new_page(viewport={"width": 794, "height": 1123})
        tab.goto((OUT / "書面報告.html").as_uri())
        tab.evaluate("document.fonts.ready")
        tab.locator("img").evaluate_all("imgs=>Promise.all(imgs.map(im=>im.decode()))")
        check = {"pages": tab.locator(".rpage").count()}
        check["overflow"] = tab.locator(".rpage").evaluate_all("""nodes=>nodes.map((el,i)=>{
          const a=el.querySelector('article'),b=a.getBoundingClientRect();
          return {page:i+1,content_height:Math.max(...[...a.children].map(e=>e.getBoundingClientRect().bottom-b.top)),available:a.clientHeight};
        }).filter(x=>x.content_height>x.available+1)""")
        check["broken_images"] = tab.locator("img").evaluate_all(
            "imgs=>imgs.filter(im=>!im.complete||!im.naturalWidth).map(im=>im.src)"
        )
        assert check["pages"] == 21 and not check["overflow"] and not check["broken_images"], check
        tab.pdf(
            path=str(OUT / "書面報告.pdf"),
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
        )
        browser.close()
    info = subprocess.check_output(["pdfinfo", str(OUT / "書面報告.pdf")]).decode(
        "utf-8", errors="backslashreplace"
    )
    check["pdfinfo"] = info
    subprocess.run(
        ["pdftoppm", "-r", "90", "-png", str(OUT / "書面報告.pdf"), str(QA / "report")], check=True
    )
    files = sorted(QA.glob("report-*.png"))
    assert len(files) == 21, len(files)
    for start in range(0, len(files), 6):
        sheet = Image.new("RGB", (3 * 400, 2 * 600), "#ddd")
        d = ImageDraw.Draw(sheet)
        for i, f in enumerate(files[start : start + 6]):
            im = Image.open(f).convert("RGB")
            im.thumbnail((400, 565))
            x, y = i % 3 * 400, i // 3 * 600
            d.text((x + 5, y + 5), f.stem, fill="black")
            sheet.paste(im, (x, y + 25))
        sheet.save(QA / f"contact-{start:02d}.jpg")
    (QA / "verification.json").write_text(json.dumps(check, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(check, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
