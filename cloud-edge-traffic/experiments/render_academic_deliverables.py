"""Render the authored files and keep per-page acceptance evidence."""

import json

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

from experiments.build_academic_deliverables import OUT, QA


def bounds(page, selector, limit):
    return page.locator(selector).evaluate_all(
        """(nodes, limit)=>nodes.map((el,i)=>{
      const p=el.closest('section')||document.querySelector('.canvas');
      const b=el.getBoundingClientRect(),r=p.getBoundingClientRect();
      return {index:i,text:el.textContent.slice(0,110),left:b.left-r.left,top:b.top-r.top,
       right:b.right-r.left,bottom:b.bottom-r.top,
       overflow:el.scrollHeight>el.clientHeight+2&&el.style.height!==''};
    }).filter(x=>x.left < -1||x.top< -1||x.right>limit[0]+1||x.bottom>limit[1]+1||x.overflow)""",
        limit,
    )


def contact(files, name, cols=2, width=640):
    thumbs = []
    for p in files:
        im = Image.open(p).convert("RGB")
        im.thumbnail((width, 900 if "report" in name else 360))
        thumbs.append((p, im))
    rows = (len(thumbs) + cols - 1) // cols
    rh = max(i.height for _, i in thumbs) + 28
    sheet = Image.new("RGB", (cols * width, rows * rh), "#ddd")
    d = ImageDraw.Draw(sheet)
    for n, (p, im) in enumerate(thumbs):
        x, y = n % cols * width, n // cols * rh
        d.text((x + 8, y + 5), p.stem, fill="black")
        sheet.paste(im, (x, y + 25))
    sheet.save(QA / name)


def render():
    (QA / "slides").mkdir(exist_ok=True)
    (QA / "report").mkdir(exist_ok=True)
    checks = {}
    with sync_playwright() as p:
        print("Launching dedicated headless Chrome", flush=True)
        browser = p.chromium.launch(channel="chrome", headless=True, timeout=20000)
        tab = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
        for f in (OUT / "figures").glob("*.html"):
            print("Figure " + f.name, flush=True)
            tab.goto(f.as_uri())
            tab.evaluate("document.fonts.ready")
            tab.locator(".canvas").screenshot(path=str(OUT / "assets" / f"{f.stem}.png"))
        tab.goto((OUT / "簡報.html").as_uri())
        tab.evaluate("document.fonts.ready")
        tab.locator("img").evaluate_all("(imgs)=>Promise.all(imgs.map(im=>im.decode()))")
        checks["slides"] = bounds(tab, ".t", [1280, 720])
        checks["slide_count"] = tab.locator(".slide").count()
        for i, s in enumerate(tab.locator(".slide").all()):
            s.screenshot(path=str(QA / "slides" / f"slide-{i + 1:02d}.png"))
        tab.pdf(
            path=str(OUT / "上台簡報_預覽.pdf"),
            width="1280px",
            height="720px",
            print_background=True,
            prefer_css_page_size=True,
        )
        tab.goto((OUT / "書面報告.html").as_uri())
        tab.evaluate("document.fonts.ready")
        tab.locator("img").evaluate_all("(imgs)=>Promise.all(imgs.map(im=>im.decode()))")
        checks["report_count"] = tab.locator(".rpage").count()
        checks["report_overflow"] = tab.locator(".rpage").evaluate_all("""nodes=>nodes.map((el,i)=>{
          let a=el.querySelector('article'),b=a.getBoundingClientRect(),max=0;
          for(let e of a.children)max=Math.max(max,e.getBoundingClientRect().bottom-b.top);
          return {page:i+1,content_height:max,available:a.clientHeight};
        }).filter(x=>x.content_height>x.available+1)""")
        for i, s in enumerate(tab.locator(".rpage").all()):
            s.screenshot(path=str(QA / "report" / f"report-{i + 1:02d}.png"))
        tab.pdf(
            path=str(OUT / "書面報告.pdf"),
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
        )
        checks["broken_images"] = tab.locator("img").evaluate_all(
            "(imgs)=>imgs.filter(im=>!im.complete||im.naturalWidth===0).map(im=>im.src)"
        )
        browser.close()
    for start in range(0, checks["slide_count"], 6):
        contact(
            list((QA / "slides").glob("*.png"))[start : start + 6],
            f"slides-{start + 1:02d}-{min(start + 6, checks['slide_count']):02d}.jpg",
        )
    for start in range(0, checks["report_count"], 4):
        contact(
            list((QA / "report").glob("*.png"))[start : start + 4],
            f"report-{start + 1:02d}-{min(start + 4, checks['report_count']):02d}.jpg",
        )
    (QA / "layout-check.json").write_text(json.dumps(checks, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(checks, ensure_ascii=False))


if __name__ == "__main__":
    render()
