import re
from playwright.sync_api import sync_playwright
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
U = "https://www.gijang.go.kr/health/board/view.gijang?boardId=BBS_0000016&menuCd=DOM_000000404001000000&paging=ok&startPage=1&dataSid=251121"
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_context(user_agent=UA, locale="ko-KR", accept_downloads=True).new_page()
    pg.goto(U, wait_until="networkidle", timeout=60000); pg.wait_for_timeout(2000)
    print("BODY", " ".join(pg.inner_text("body").split())[:6000])
    for l in pg.eval_on_selector_all("a", "as=>as.map(a=>[a.innerText.trim().slice(0,80),a.href])"):
        if re.search(r"download|fileDown|첨부|\.hwp|\.pdf", " ".join(l), re.I): print("FILE", l)
    b.close()
