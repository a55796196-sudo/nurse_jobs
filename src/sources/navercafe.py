"""네이버 카페 '신약 개발임상 연구원 모임'(cracrc) 구인 게시판 — CRO·제약·의료기기 회사와 병원 연구직 공고.

널스빌리지는 이 카페에서 간호사 대상 병원 CRC 공고만 옮겨 실어서, 기업(CRO·제약) 공고는 여기서 직접 읽는다.
게시판 목록·글 본문은 로그인 없이 읽힌다 (2026-12-03 GitHub에서 확인). GitHub Actions에서만 동작, Playwright 필요.
- 90 [우대기업 채용공고]  : CRO·제약·의료기기 (Syneos·IQVIA 등)
- 19 [우대병원 채용공고]  : 병원 CRC·연구간호사
- 38 간호사 채용정보
- 72 [헤드헌팅 채용공고]는 수집하지 않는다 (사용자 12/3: 헤드헌팅 제외)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path

from ..models import Job

CID = "15621235"
MENUS = {90: "우대기업 채용공고", 19: "우대병원 채용공고", 38: "간호사 채용정보"}
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
# 간호사가 지원할 만한 직무만 (BD·영업·통계·MW 전용 공고 등은 제목에서 1차로 거른다; 최종 판단은 분류 단계)
WANT = re.compile(r"CRA|CTA|COS|CRC|CRP|SSU|CTM|CPM|PM\b|임상|모니터|Clinical|Study|Site|연구\s*간호|연구원|간호|코디네이터|Coordinator|PMS|Medical\s*Affairs|RA\b|인허가|보건|QA", re.I)
SKIP = re.compile(r"헤드헌|서치펌|구직합니다|채용\s*완료|마감되었|\[마감\]|\(마감\)", re.I)


def _seen() -> set[str]:
    try:
        return {k.split(":", 1)[1] for k in json.loads(Path("data/seen.json").read_text(encoding="utf-8")) if k.startswith("navercafe:")}
    except Exception:  # noqa: BLE001
        return set()


def _deadline(text: str, today: dt.date) -> tuple[str | None, str | None]:
    """'접수 마감: 2026.12.10(목) 17:00', '~12/15', '2026년 12월 20일까지' 등에서 마감일·시각."""
    pats = [
        r"(?:마감|기한|기간|까지|~)\D{0,15}?(20\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?\s*(?:\([^)]{1,3}\))?\s*(\d{1,2}:\d{2})?",
        r"(20\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?\s*(?:\([^)]{1,3}\))?\s*(\d{1,2}:\d{2})?\s*(?:까지|마감)",
    ]
    best = None
    for p in pats:
        for m in re.finditer(p, text):
            try:
                d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
            if d >= today - dt.timedelta(days=1) and (best is None or d > best[0]):
                best = (d, m.group(4))
    if not best:
        m = re.search(r"(?:마감|까지|~)\D{0,10}?(\d{1,2})\s*/\s*(\d{1,2})\s*(?:\([^)]{1,3}\))?\s*(\d{1,2}:\d{2})?", text)
        if m:
            mo, d = int(m.group(1)), int(m.group(2))
            try:
                best = (dt.date(today.year + (1 if mo < today.month - 1 else 0), mo, d), m.group(3))
            except ValueError:
                best = None
    return (best[0].isoformat(), best[1]) if best else (None, None)


def _org(subject: str, nick: str) -> str:
    m = re.match(r"\s*[\[【(]([^\]】)]{2,40})[\]】)]", subject)
    if m:
        return re.split(r"\s+(?=\S*(?:팀|파트|과|센터|실)\b)", m.group(1))[0].strip() or m.group(1).strip()
    return nick or "신약개발임상 카페 게시 기관"


def fetch(days: int = 10, per_menu: int = 40, max_detail: int = 40) -> list[Job]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[navercafe] playwright 없음 → 건너뜀")
        return []
    seen, today, jobs = _seen(), dt.date.today(), []
    since = dt.datetime.now() - dt.timedelta(days=days)
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, locale="ko-KR")
        page = ctx.new_page()
        page.goto(f"https://m.cafe.naver.com/ca-fe/web/cafes/{CID}/menus/90", wait_until="domcontentloaded", timeout=60000)
        cands = []
        for mid, mname in MENUS.items():
            try:
                r = page.request.get(
                    f"https://apis.naver.com/cafe-web/cafe-boardlist-api/v1/cafes/{CID}/menus/{mid}/articles?page=1&pageSize={per_menu}&sortBy=TIME&viewType=L",
                    headers={"Referer": f"https://m.cafe.naver.com/ca-fe/web/cafes/{CID}/menus/{mid}"})
                items = [a["item"] for a in r.json()["result"]["articleList"] if a.get("type") == "ARTICLE"]
            except Exception as e:  # noqa: BLE001
                print(f"[navercafe] 목록 실패 {mid}: {e}")
                continue
            for it in items:
                aid, subj = str(it["articleId"]), it.get("subject") or ""
                when = dt.datetime.fromtimestamp((it.get("writeDateTimestamp") or 0) / 1000)
                if aid in seen or when < since or SKIP.search(subj):
                    continue
                if mid == 90 and not WANT.search(subj):
                    continue
                cands.append((mid, mname, aid, subj, when, (it.get("writerInfo") or {}).get("nickName", ""), it.get("summary") or ""))
        print(f"[navercafe] 후보 {len(cands)}건")
        for mid, mname, aid, subj, when, nick, summ in cands[:max_detail]:
            url = f"https://cafe.naver.com/cracrc/{aid}"
            body, imgs, links = summ, [], []
            try:
                page.goto(f"https://m.cafe.naver.com/ca-fe/web/cafes/{CID}/articles/{aid}?menuid={mid}", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)
                parts = []
                for fr in page.frames:
                    try:
                        parts.append(" ".join(fr.inner_text("body").split()))
                        imgs += fr.eval_on_selector_all(".se-main-container img, #postContent img, .post_cont img",
                                                        "is=>is.map(i=>i.getAttribute('data-src')||i.src).filter(Boolean)")
                    except Exception:  # noqa: BLE001
                        pass
                links = []
                for fr in page.frames:
                    try:
                        links += fr.eval_on_selector_all("a[href]", "as=>as.map(a=>a.href)")
                    except Exception:  # noqa: BLE001
                        pass
                txt = max(parts, key=len) if parts else ""
                i = txt.find(subj[:12])
                body = (txt[i:] if i >= 0 else txt).split("댓글")[0][:9000] or summ
            except Exception as e:  # noqa: BLE001
                print(f"[navercafe] 본문 실패 {aid}: {str(e)[:60]}")
            # 본문이 회사 채용 사이트 링크만 있는 경우가 많다(ninehire·greetinghr·회사 careers 등) → 그 원문을 읽어 둠
            origin, origin_text = None, ""
            cand = [u.rstrip(".,)") for u in list(dict.fromkeys(links)) + re.findall(r"https?://[^\s<>\"']+", body)
                    if not re.search(r"naver\.(com|net)|pstatic|navercorp|nid\.|help\.|policy|javascript:|kakao|instagram|youtube|facebook|linkedin\.com/company|mailto:", u)]
            # 채용 공고 주소처럼 보이는 링크 우선 (ninehire·greetinghr·careers·jobs·recruit 등)
            cand.sort(key=lambda u: 0 if re.search(r"ninehire|greetinghr|recruit|career|jobs?[./]|job_posting|apply|workday|lever|wanted", u, re.I) else 1)
            origin = cand[0] if cand else None
            if origin:
                try:
                    op = ctx.new_page()
                    op.goto(origin, wait_until="domcontentloaded", timeout=30000)
                    op.wait_for_timeout(3500)
                    origin_text = " ".join(op.inner_text("body").split())[:9000]
                    op.close()
                except Exception as e:  # noqa: BLE001
                    print(f"[navercafe] 원문 링크 실패 {aid}: {str(e)[:60]}")
                    try:
                        op.close()
                    except Exception:  # noqa: BLE001
                        pass
            links = []
            dl, dl_time = _deadline(body + " " + origin_text, today)
            if dl and dl < today.isoformat():
                continue
            loc = re.search(r"(서울|경기|인천|부산|대구|광주|대전|울산|세종|강원|충북|충남|전북|전남|경북|경남|제주)[가-힣]*\s*([가-힣]+[시군구])?", body + " " + origin_text)
            jobs.append(Job(
                source="navercafe", source_id=aid, title=subj[:150], url=origin or url, org=_org(subj, nick),
                deadline=dl, start_date=when.date().isoformat(),
                location=" ".join(x for x in loc.groups() if x) if loc else None, employment_type=None,
                raw_text=(subj + " " + body)[:3000],
                extra={"site_text": body, "origin_text": origin_text or body, "origin_url": origin, "cafe_url": url, "list_text": summ, "source_name": f"네이버 카페 신약개발임상 ({mname})",
                       "board": mname, "writer": nick, "deadline_time": dl_time, "image_urls": imgs[:8],
                       "detail_url": f"https://m.cafe.naver.com/ca-fe/web/cafes/{CID}/articles/{aid}"},
            ))
            time.sleep(1)
        b.close()
    print(f"[navercafe] 공고 {len(jobs)}건")
    return jobs
