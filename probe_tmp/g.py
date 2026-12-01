import re, os
from playwright.sync_api import sync_playwright
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
PAGES = {
 "cafe_378195": "https://m.cafe.naver.com/ca-fe/web/cafes/15621235/articles/378195?menuid=19",
 "cafe_378202": "https://m.cafe.naver.com/ca-fe/web/cafes/15621235/articles/378202?menuid=19",
 "gangseo_search": "https://www.bsgangseo.go.kr/health/board/list.bsgangseo?boardId=BBS_0000058&menuCd=DOM_000000604001000000",
 "gangseo_main": "https://www.bsgangseo.go.kr/health/index.bsgangseo",
}
os.makedirs("probe_tmp/out", exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(user_agent=UA, locale="ko-KR"); pg = ctx.new_page()
    for name, u in PAGES.items():
        try:
            pg.goto(u, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(5000)
            t = " ".join(pg.inner_text("body").split())
            open(f"probe_tmp/out/{name}.txt", "w").write(t)
            print("OK", name, pg.url[:80], t[:300])
            for tx, h in pg.eval_on_selector_all("a", "as=>as.map(a=>[a.innerText.trim().slice(0,60),a.href])"):
                if re.search(r"결핵|채용|기간제|공고", tx): print("   L", tx, h[:150])
        except Exception as e:
            print("FAIL", name, str(e)[:100])
    b.close()
