import json, re
from playwright.sync_api import sync_playwright
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
CLOSED = re.compile(r"마감된 (공고|채용)|채용이 (마감|완료|종료)|접수(가)? (마감|종료)되었|모집(이)? (마감|종료)|삭제된 (게시물|공고)|존재하지 않는|찾을 수 없|만료된 공고|게시가 종료|closed", re.I)
rows = json.load(open("probe_tmp/urls.json"))
out = {}
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(user_agent=UA, locale="ko-KR")
    pg = ctx.new_page()
    nvapi = {}
    def grab(r):
        m = re.search(r"api-v2\.nursevillage\.com/job_posting/(\d+)$", r.url.split("?")[0])
        if m:
            try: nvapi[m.group(1)] = r.json().get("data") or {}
            except Exception: pass
    pg.on("response", grab)
    for r in rows:
        u = r["url"]; res = {}
        try:
            resp = pg.goto(u, wait_until="domcontentloaded", timeout=30000); pg.wait_for_timeout(2500)
            txt = " ".join(pg.inner_text("body").split())[:20000]
            res = {"status": resp.status if resp else None, "final": pg.url[:150], "closed": (CLOSED.search(txt).group(0) if CLOSED.search(txt) else None),
                   "org_hit": any(w in txt for w in re.findall(r"[가-힣A-Za-z]{2,}", r["org"])[:3])}
        except Exception as e:
            res = {"err": str(e)[:100]}
            pg.close(); pg = ctx.new_page(); pg.on("response", grab)
        sid = re.search(r"/job-posting/(\d+)", r.get("nv") or u or "")
        if sid and "nursevillage" in (u or ""):
            d = nvapi.get(sid.group(1)) or {}
            res["nv_orig"] = d.get("replaceUrl") or d.get("sourceUrl"); res["nv_closed"] = d.get("isClosed"); res["nv_end"] = d.get("endDate")
        out[r["key"]] = res
        print("R", r["key"], json.dumps(res, ensure_ascii=False))
    b.close()
json.dump(out, open("probe_tmp/out.json", "w"), ensure_ascii=False)
