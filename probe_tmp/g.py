import re, os
from urllib.parse import quote
from playwright.sync_api import sync_playwright
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
os.makedirs("probe_tmp/out", exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(user_agent=UA, locale="ko-KR", accept_downloads=True); pg = ctx.new_page()
    hit = None
    for u in ["https://www.busan.go.kr/nbincruit?srchText=" + quote("결핵"), "https://www.busan.go.kr/nbincruit?srchText=" + quote("강서구보건소"), "https://www.busan.go.kr/nbincruit"]:
        try:
            pg.goto(u, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(3000)
            for t, h in pg.eval_on_selector_all("a", "as=>as.map(a=>[a.innerText.trim().replace(/\\s+/g,' ').slice(0,90),a.href])"):
                if re.search(r"결핵|강서구보건소", t): print("L", t, h[:120]); hit = hit or (h if "결핵" in t and "강서" in t else None)
        except Exception as e: print("FAIL", u, str(e)[:80])
    if hit:
        pg.goto(hit, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(3000)
        t = " ".join(pg.inner_text("body").split()); open("probe_tmp/out/gangseo.txt","w").write(t); print("BODY", t[:3000])
        for tx, h in pg.eval_on_selector_all("a", "as=>as.map(a=>[a.innerText.trim().slice(0,80),a.href])"):
            if re.search(r"\.hwp|\.pdf|download|fileDown", tx + h, re.I):
                try:
                    with pg.expect_download(timeout=30000) as dl:
                        pg.evaluate("h=>{const a=document.createElement('a');a.href=h;document.body.appendChild(a);a.click()}", h)
                    d = dl.value; d.save_as("probe_tmp/out/gangseo_" + d.suggested_filename); print("SAVED", d.suggested_filename)
                except Exception as e: print("DLFAIL", tx, str(e)[:60])
    b.close()
