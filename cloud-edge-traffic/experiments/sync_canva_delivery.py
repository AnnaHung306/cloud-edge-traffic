"""Keep local wording and preview aligned with the reviewed native Canva draft."""

import json
import re
import subprocess
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "deliverables/雲邊交通專題_簡報與報告"
WORK = ROOT / "work/speed-unit"


def chars(element):
    return "".join(t["characters"] for t in element["textRegions"])


def main():
    pages = json.loads((WORK / "canva-ready.json").read_text("utf-8"))["design_content"]["pages"]
    rows = []
    for i, pg in enumerate(pages):
        head = next(
            e
            for e in pg["elements"]
            if e["type"] == "text"
            and abs(e["top"] - 30) < 1
            and (
                e["textRegions"][0]["formatting"]["fontSize"] == 36 or (i == 0 and e["left"] == 60)
            )
        )
        sub = next(
            (
                e
                for e in pg["elements"]
                if e["type"] == "text" and e["top"] == 77 and e["left"] == 60
            ),
            None,
        )
        rows.append(
            {
                "slide": i + 1,
                "title": chars(head) if i else "封面",
                "chapter": chars(head),
                "subtitle": chars(sub) if sub else "",
                "notes": pg["notes"],
                "main_left": head["left"],
                "main_top": head["top"],
                "chapter_number": next(
                    (
                        chars(e)
                        for e in pg["elements"]
                        if i >= 2
                        and e["type"] == "text"
                        and e["left"] == 60
                        and abs(e["top"] - 30) < 1
                        and e["textRegions"][0]["formatting"]["color"] == "#008c82"
                    ),
                    "",
                ),
            }
        )
    chapters = [
        "研究目標與完成範圍",
        "系統架構與部署分工",
        "交通控制與事故處理",
        "實驗設計與效能結果",
        "操作展示與完成成果",
        "參考資料",
    ]
    assert all(r["chapter"] in chapters for r in rows[2:])
    (OUT / "章節對照.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), "utf-8")
    (OUT / "上台講稿.md").write_text(
        "# 上台講稿\n\n"
        + "\n\n".join(
            f"## {r['slide']:02d} {r['title']}\n\n{r['subtitle']}\n\n{r['notes']}" for r in rows
        ),
        "utf-8",
    )
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, timeout=20000)
        tab = browser.new_page(viewport={"width": 1280, "height": 720})
        tab.goto((OUT / "簡報.html").as_uri())
        tab.evaluate(
            """rows=>{
          document.querySelectorAll('.slide').forEach((s,i)=>{
            s.dataset.speakerNotes=rows[i].notes;
            if(i===0)return;
            let text=[...s.querySelectorAll('.t')];
            const head=text.find(e=>Math.abs(parseFloat(e.style.top)-30)<1&&parseFloat(e.style.fontSize)===36);
            const sub=text.find(e=>parseFloat(e.style.top)===77&&parseFloat(e.style.left)===60);
            head.textContent=rows[i].title;Object.assign(head.style,{fontSize:'36px',color:'#142B3B',fontWeight:600,left:rows[i].main_left+'px',top:rows[i].main_top+'px'});
            sub.textContent=rows[i].subtitle;Object.assign(sub.style,{fontSize:'21px',color:'#62717A',fontWeight:600});
            if(rows[i].chapter_number&&!text.some(e=>e.dataset.chapterNumber==='true')){
              const e=document.createElement('div');e.className='t';e.dataset.chapterNumber='true';e.textContent=rows[i].chapter_number;
              Object.assign(e.style,{left:'60px',top:'30px',width:'44px',fontSize:'34px',color:'#008C82',fontWeight:600});s.append(e);
            }
            if(i===1&&!text.some(e=>e.textContent==='參考資料')){
              for(const [left,top,width,size,color,weight,value] of [[60,612,80,34,'#008C82',600,'06'],[165,612,620,30,'#142B3B',600,'參考資料'],[790,620,430,19,'#62717A',400,'研究基礎與技術來源']]){
                const e=document.createElement('div');e.className='t';e.dataset.check='text';e.textContent=value;
                Object.assign(e.style,{left:left+'px',top:top+'px',width:width+'px',fontSize:size+'px',color,fontWeight:weight});s.append(e);
              }
            }
          });
        }""",
            rows,
        )
        (OUT / "簡報.html").write_text(
            "<!doctype html>" + tab.content().removeprefix("<!DOCTYPE html>"), "utf-8"
        )
        # The preview uses actual Canva thumbnails, including the user's latest edits.
        images = "".join(
            f'<section><img src="{(WORK / "canva-preview" / f"page-{i:02d}.png").as_uri()}"></section>'
            for i in range(1, 24)
        )
        document = (
            '<!doctype html><meta charset="utf-8"><title>Canva 已儲存簡報預覽</title><style>@page{size:1280px 720px;margin:0}html,body{margin:0;padding:0}section{width:1280px;height:720px;break-after:page;overflow:hidden;background:#f7f5ef}section:last-child{break-after:auto}img{display:block;width:100%;height:100%;object-fit:contain}</style>'
            + images
        )
        preview = WORK / "canva-preview.html"
        preview.write_text(document, "utf-8")
        tab.goto(preview.as_uri())
        tab.locator("img").evaluate_all("imgs=>Promise.all(imgs.map(im=>im.decode()))")
        tab.pdf(
            path=str(OUT / "上台簡報_預覽.pdf"),
            width="1280px",
            height="720px",
            print_background=True,
            prefer_css_page_size=True,
        )
        browser.close()
    pdfinfo = subprocess.check_output(["pdfinfo", str(OUT / "上台簡報_預覽.pdf")])
    assert re.search(rb"Pages:\s+23\b", pdfinfo), pdfinfo
    with zipfile.ZipFile(OUT / "Canva匯入來源.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(OUT / "簡報.html", "index.html")
        for f in (OUT / "assets").iterdir():
            z.write(f, "assets/" + f.name)
    print("23 native Canva pages checked; local text, notes and preview synchronized")


if __name__ == "__main__":
    main()
