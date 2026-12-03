"""임시: 카페 게시판별 목록 읽기 확인."""
import json
from playwright.sync_api import sync_playwright
CID = "15621235"
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(user_agent=UA, locale="ko-KR"); pg = ctx.new_page()
    pg.goto(f"https://m.cafe.naver.com/ca-fe/web/cafes/{CID}/menus/19", wait_until="domcontentloaded", timeout=60000)
    r = pg.request.get(f"https://apis.naver.com/cafe-web/cafe2/SideMenuListV2?cafeId={CID}")
    menus = r.json()["message"]["result"]["menus"]
    for m in menus:
        if m.get("menuName"): print("MENU", m["menuId"], m["menuName"], m["menuType"], m["boardType"])
    for mid in [19] + [m["menuId"] for m in menus if any(k in (m.get("menuName") or "") for k in ("구인", "채용", "CRA", "CRO", "제약", "기업", "Job", "job"))][:6]:
        for api in (f"https://apis.naver.com/cafe-web/cafe2/ArticleListV2dot1.json?search.clubid={CID}&search.queryType=lastArticle&search.menuid={mid}&search.page=1&search.perPage=10",
                    f"https://apis.naver.com/cafe-web/cafe-boardlist-api/v1/cafes/{CID}/menus/{mid}/articles?page=1&pageSize=10&sortBy=TIME&viewType=L"):
            try:
                t = pg.request.get(api, headers={"Referer": f"https://m.cafe.naver.com/ca-fe/web/cafes/{CID}/menus/{mid}"}).text()
            except Exception as e:
                t = f"err {e}"
            print("LIST", mid, api[:90], t[:700])
    pg.goto(f"https://m.cafe.naver.com/ca-fe/web/cafes/{CID}/menus/19", wait_until="networkidle", timeout=60000)
    pg.wait_for_timeout(3000)
    print("PAGE19", " ".join(pg.inner_text("body").split())[:1500])
    b.close()
