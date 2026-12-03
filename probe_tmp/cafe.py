"""임시: 네이버 카페(신약개발임상) 목록을 로그인 없이 읽을 수 있는지 확인."""
import json, re
from playwright.sync_api import sync_playwright
CID = "15621235"
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(user_agent=UA, locale="ko-KR"); pg = ctx.new_page()
    got = []
    pg.on("response", lambda r: got.append(r) if "ArticleList" in r.url or "cafe-web" in r.url else None)
    pg.goto(f"https://m.cafe.naver.com/ca-fe/web/cafes/{CID}/menus/0", wait_until="networkidle", timeout=60000)
    pg.wait_for_timeout(3000)
    print("TITLE", pg.title())
    txt = " ".join(pg.inner_text("body").split())
    print("BODY", txt[:3000])
    for r in got[:15]:
        print("API", r.status, r.url[:200])
        try:
            print("   ", r.text()[:600])
        except Exception as e:
            print("   err", e)
    # 메뉴 목록
    for r in got:
        if "menus" in r.url.lower() and "json" in (r.headers.get("content-type") or ""):
            try: print("MENUS", r.text()[:1500])
            except Exception: pass
    b.close()
