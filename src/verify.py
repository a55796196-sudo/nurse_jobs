"""총정리에 올라간 '진행 중' 공고가 실제로 아직 열려 있는지 매일 확인 (GitHub Actions에서 실행).

원문(사람인·잡코리아·널스잡)은 수집 서버에서 열리지 않으므로, 공고를 옮겨 싣는 중간 사이트에서 상태를 본다.
- 널스빌리지: 공고 데이터의 isClosed·deletedAt·endDate
- 고용24·인크루트: 상세 화면에 공고 제목이 그대로 있는지, '마감' 안내가 본문 위쪽에 있는지
- 원문 주소가 직접 열리면(기관 홈페이지 등) 그 화면도 확인
- 마감일 없는 '상시' 공고는 수집 후 14일이 지나면, 위에서 열려 있다고 확인되지 않는 한 총정리에서 뺀다
결과: data/closed.json {공고키: {"why": 이유, "at": 날짜}} → 총정리(open_targets)에서 제외
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLOSED = ROOT / "data" / "closed.json"
STRIKES = ROOT / "data" / "verify_strikes.json"   # 서버 오류·제목 없음이 몇 번 연속 나왔는지 (2번이면 내려간 공고로 봄)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
# 본문 위쪽(제목 근처)에 나오는 마감 안내만 — 페이지 아래 안내문의 '마감된 채용정보' 같은 문구는 제외
CLOSED_TOP = re.compile(r"(접수|모집|채용)\s*(가\s*)?(마감|종료)(되었|된\s*공고|됨)|마감된\s*공고입니다|삭제된\s*(게시물|공고)|존재하지\s*않는\s*(공고|게시물|페이지)|찾을\s*수\s*없는\s*(공고|페이지)")
STALE_DAYS = 14   # 12/27 사용자: 채용시 마감 공고가 일찍 닫혀도 오래 남던 문제로 30일 → 14일
# GitHub 서버에서 접속이 막힌 사이트 (열어 봐야 오류만 남)
NO_OPEN = ("saramin.co.kr", "jobkorea.co.kr", "wanted.co.kr")


def load() -> dict:
    try:
        return json.loads(CLOSED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _title_words(title: str) -> list[str]:
    return [w for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", title or "") if w not in ("채용", "공고", "모집", "2026", "2027", "간호사")][:4]


def check(day: str) -> dict:
    from playwright.sync_api import sync_playwright
    from .main import DISCOVERY_ONLY, load_seen, open_targets
    jobs = open_targets(day, [])
    seen = load_seen()
    closed = load()
    try:
        strikes = json.loads(STRIKES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        strikes = {}
    stale_cut = (date.fromisoformat(day) - timedelta(days=STALE_DAYS)).isoformat()
    n_ok = n_closed = n_unknown = 0
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, locale="ko-KR")
        page = ctx.new_page()
        api: dict = {}

        def grab(r):
            m = re.search(r"api-v2\.nursevillage\.com/job_posting/(\d+)$", r.url.split("?")[0])
            if m:
                try:
                    api[m.group(1)] = r.json().get("data") or {}
                except Exception:  # noqa: BLE001
                    pass
        page.on("response", grab)
        dialogs: list[str] = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        for j in jobs:
            if j.key in closed:
                continue
            ex = j.extra or {}
            why, alive = None, False
            try:
                # 널스빌리지·네이버 카페·인크루트 화면은 열지 않는다 (약관·robots.txt, 사용자 12/17) → 마감일 기준으로만 판단
                if j.source == "work24":
                    u = ex.get("detail_url")
                    if u and "work24.go.kr" in u:
                        words = _title_words(j.title)
                        for attempt in range(2):     # 일시 오류(5xx)·느린 화면은 한 번 더
                            dialogs.clear()
                            page.goto("about:blank")   # 앞 공고 화면이 남아 섞이지 않게
                            r = page.goto(u, wait_until="domcontentloaded", timeout=45000)
                            page.wait_for_timeout(2500 + attempt * 4000)
                            txt = " ".join(page.inner_text("body").split())
                            top = txt.split("게시중단 요청")[0][:4000]
                            has_title = not words or sum(w in txt for w in words) >= max(1, len(words) // 2)
                            if (r and r.status >= 500) or not has_title:
                                continue
                            break
                        # 마감으로 보는 건 '없는 공고(404/410)'나 마감 안내가 있을 때만.
                        # 서버 오류·제목 미확인은 마감 근거가 아니므로 '확인 불가'로 두고 마감일 기준 유지 (12/1 오판 9건)
                        if r and r.status in (404, 410):
                            why = f"{j.source} 상세 {r.status} (공고 없음)"
                        elif any(re.search(r"없는|삭제|마감|종료|존재하지", m) for m in dialogs):
                            why = f"{j.source} 안내창: {dialogs[0][:60]}"
                        elif CLOSED_TOP.search(top):
                            why = f"{j.source} 상세: '{CLOSED_TOP.search(top).group(0)}'"
                        elif r and r.status < 400 and has_title:
                            alive = True
                        else:
                            # 서버 오류(520 등)는 일시적일 때도 많아 한 번으로는 판단하지 않는다.
                            # 다른 날·다른 실행에서 연속 2번 열리지 않으면 내려간 공고로 본다 (12/1 쿠팡 대전3: 사용자 확인 '없는 공고')
                            strikes[j.key] = strikes.get(j.key, 0) + 1
                            if strikes[j.key] >= 2:
                                why = f"{j.source} 상세가 {strikes[j.key]}번 연속 열리지 않음 (상태 {r.status if r else '-'}) — 내려간 공고로 봄"
                            print(f"[verify] 확인 불가 {j.key} {j.org} (상태 {r.status if r else '-'}, 제목 {'있음' if has_title else '없음'}) 화면: {txt[:120]}")
                elif (j.url or "").startswith("http") and not any(d in j.url for d in DISCOVERY_ONLY + NO_OPEN):
                    # 기관 홈페이지·나라일터·교육청 등 원문 주소 (사용자 12/18: 고용24 말고도 마감 확인)
                    # 확실한 근거(없는 공고·마감 안내)가 있을 때만 뺀다. 열리지 않거나 애매하면 마감일 기준 유지
                    dialogs.clear()
                    page.goto("about:blank")
                    r = page.goto(j.url, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(2500)
                    txt = " ".join(page.inner_text("body").split())
                    if r and r.status in (404, 410):
                        why = f"원문 {r.status} (공고 없음)"
                    elif any(re.search(r"없는|삭제|존재하지", m) for m in dialogs):
                        why = f"원문 안내창: {dialogs[0][:60]}"
                    elif CLOSED_TOP.search(txt[:3000]) and sum(w in txt for w in _title_words(j.title)) >= 1:   # 목록 화면의 다른 공고 '마감' 표시 오판 방지
                        why = f"원문: '{CLOSED_TOP.search(txt[:3000]).group(0)}'"
            except Exception as e:  # noqa: BLE001
                print(f"[verify] 확인 실패 {j.key}: {str(e)[:80]}")
                page.close()
                page = ctx.new_page()
                page.on("response", grab)
            if not why and not alive and not j.deadline and seen.get(j.key, day) < stale_cut:
                why = f"상시 공고, 수집 후 {STALE_DAYS}일 지남 (열려 있는지 확인 불가)"
            if why:
                closed[j.key] = {"why": why, "at": day, "org": j.org, "title": j.title[:60]}
                n_closed += 1
                print(f"[verify] 제외 {j.key} {j.org} — {why}")
            elif alive:
                strikes.pop(j.key, None)
                n_ok += 1
            else:
                n_unknown += 1
        b.close()
    STRIKES.write_text(json.dumps(strikes, ensure_ascii=False, indent=1), encoding="utf-8")
    CLOSED.write_text(json.dumps(closed, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[verify] 진행 중 {len(jobs)}건: 열림 확인 {n_ok}, 새로 제외 {n_closed}, 확인 불가(마감일 기준 유지) {n_unknown}")
    return closed
