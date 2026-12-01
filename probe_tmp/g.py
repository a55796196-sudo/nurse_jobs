import re, os
from playwright.sync_api import sync_playwright
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
os.makedirs("probe_tmp/out", exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(user_agent=UA, locale="ko-KR", accept_downloads=True); pg = ctx.new_page()
    pg.goto("https://www.kaohn.or.kr/board/bbs81_1/1225", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(3000)
    for tx, h in pg.eval_on_selector_all("a", "as=>as.map(a=>[a.innerText.trim().slice(0,80),a.href])"):
        if ".pdf" in tx:
            with pg.expect_download(timeout=30000) as dl:
                pg.get_by_text(tx).first.click()
            d = dl.value; d.save_as("probe_tmp/out/gs.pdf"); print("SAVED", d.suggested_filename)
    b.close()
