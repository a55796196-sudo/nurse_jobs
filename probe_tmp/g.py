import re, os
from playwright.sync_api import sync_playwright
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
PAGES = {"gijang": "https://www.gijang.go.kr/health/board/view.gijang?boardId=BBS_0000016&menuCd=DOM_000000404001000000&paging=ok&startPage=1&dataSid=251121",
         "yongsan": "https://www.yongsan.go.kr/health/bbs/B0000114/view.do?nttId=772442&menuNo=300132&pageIndex=1"}
os.makedirs("probe_tmp/out", exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(user_agent=UA, locale="ko-KR", accept_downloads=True); pg = ctx.new_page()
    for name, u in PAGES.items():
        
        try:
            pg.goto(u, wait_until="domcontentloaded", timeout=90000); pg.wait_for_timeout(5000)
        except Exception as e:
            print("GOTOFAIL", name, str(e)[:80]); continue
        open(f"probe_tmp/out/{name}.txt", "w").write(" ".join(pg.inner_text("body").split()))
        links = pg.eval_on_selector_all("a", "as=>as.map(a=>[a.innerText.trim().slice(0,80),a.href])")
        k = 0
        for t, h in links:
            if re.search(r"download|fileDown|FileDown|atchFile|\.hwp|\.pdf", h, re.I) and "link_2019" not in h:
                try:
                    with pg.expect_download(timeout=30000) as dl:
                        pg.evaluate("h=>{const a=document.createElement('a');a.href=h;document.body.appendChild(a);a.click()}", h)
                    d = dl.value; k += 1
                    d.save_as(f"probe_tmp/out/{name}_{k}_{d.suggested_filename}")
                    print("SAVED", name, d.suggested_filename)
                except Exception as e:
                    print("DLFAIL", name, t, h[:120], str(e)[:80])
    b.close()
