"""너스케입(간호사 커뮤니티) 채용정보 — 비임상 직무·기관 목록에서 후보를 고른다.

목록(recruit.nurscape.net/Jobs/List/...)에서 기관·제목·고용형태·급여·지역·경력·마감을 읽는다.
상세 화면(job.nurscape.net)은 보안 확인이 걸려 열지 않는다 → 본문은 목록 정보뿐.
목록이 보안 확인에 막히면 그 목록은 건너뛴다 (확인 화면을 풀려고 하지 않음). GitHub Actions에서 동작.
"""
from __future__ import annotations

import datetime as dt
import html as H
import json
import re
import time
from pathlib import Path

from ..models import Job

BASE = "https://recruit.nurscape.net/Jobs/List"
DETAIL = "https://job.nurscape.net/Jobs/Details/{}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
# 간호사직무별: 직무 이름 자체가 비임상
# 순서 = 우선순위 (보안 확인에 막히면 거기서 멈추므로 독자가 많이 찾는 직무부터. CRC는 카페에서도 수집해 마지막)
NURSE_FG = {"200": "보험심사간호사", "340": "보건관리자", "210": "산업간호사", "190": "임상시험모니터(CRA)",
            "220": "보건교사", "300": "감염관리간호사", "390": "QPS간호사", "180": "연구간호사(CRC)"}
# 의료기관별: 병원 밖 기관 (임상 공고가 섞일 수 있어 제목으로 한 번 더 거름)
HOSPITAL_FG = {"300": "공공기관", "240": "일반기업", "260": "제약회사", "270": "의료기기회사", "290": "연구소",
               "220": "보건소/보건지소", "250": "학교", "360": "협회/재단", "280": "보험회사"}
REGION = re.compile(r"(서울|경기|인천|부산|대구|광주|대전|울산|세종|강원|충북|충남|전북|전남|경북|경남|제주|해외|전국)")
SKIP = re.compile(r"병동|외래|수술실|스크럽|응급실|중환자|3교대|2교대|D/E|N-?KEEP|투석|인공신장|내시경|간호조무|조무사|요양원|PA\b|아르바이트", re.I)


def _seen() -> set[str]:
    try:
        return {k.split(":", 1)[1] for k in json.loads(Path("data/seen.json").read_text(encoding="utf-8")) if k.startswith("nurscape:")}
    except Exception:  # noqa: BLE001
        return set()


def _t(s: str) -> str:
    return " ".join(H.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())


def _deadline(s: str, today: dt.date) -> str | None:
    m = re.search(r"(\d{1,2})-(\d{1,2})", s or "")
    if not m:
        return None
    mo, d = int(m.group(1)), int(m.group(2))
    year = today.year + (1 if mo < today.month - 1 else 0)
    try:
        return dt.date(year, mo, d).isoformat()
    except ValueError:
        return None


def parse(html: str, today: dt.date) -> list[dict]:
    rows = []
    for chunk in html.split('<div class="item_wrap">')[1:]:
        a = re.search(r'href="https://job\.nurscape\.net/Jobs/Details/(\d+)[^"]*"[^>]*>(.*?)</a>', chunk, re.S)
        if not a:
            continue
        org = re.search(r'class="col comp_name">\s*<h1[^>]*>(.*?)</h1>', chunk, re.S)
        detail = [_t(x) for x in re.findall(r"<span>(.*?)</span>", (re.search(r'<div class="detail">(.*?)</div>', chunk, re.S) or [None, ""])[1], re.S)]
        career = re.search(r'class="col career">\s*<p>(.*?)</p>', chunk, re.S)
        dday = re.search(r'class="Dday">(.*?)</p>', chunk, re.S)
        reg = re.search(r'class="reg_date">(.*?)</span>', chunk, re.S)
        rows.append({
            "id": a.group(1), "title": _t(a.group(2)), "org": _t(org.group(1)) if org else "",
            "detail": detail, "career": _t(career.group(1)) if career else "",
            "dday": _t(dday.group(1)) if dday else "", "reg": _t(reg.group(1)) if reg else "",
            "deadline": _deadline(_t(reg.group(1)) if reg else "", today),
        })
    return rows


def fetch() -> list[Job]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[nurscape] playwright 없음 → 건너뜀")
        return []
    seen, today = _seen(), dt.date.today()
    found: dict[str, tuple[dict, str]] = {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(user_agent=UA, locale="ko-KR")
        nf = [("NURSE_FG", k, v) for k, v in NURSE_FG.items()]
        lists = nf[:4] + [("HOSPITAL_FG", k, v) for k, v in HOSPITAL_FG.items()] + nf[4:]
        for fg, code, name in lists:
            try:
                page.goto(f"{BASE}/{fg}/?{fg}={code}", wait_until="networkidle", timeout=60000)
                page.wait_for_timeout(3000)
                page.wait_for_load_state("networkidle")
                html = page.content()
            except Exception as e:  # noqa: BLE001
                print(f"[nurscape] {name} 목록 실패: {str(e)[:80]}")
                continue
            if "item_wrap" not in html:
                # 보안 확인 화면이면 풀려고 하지 않고 이번 수집을 여기서 끝냄 (다음 실행에 다시 시도)
                print(f"[nurscape] {name}: 목록 없음 (보안 확인 화면일 수 있음) → 남은 목록은 건너뜀")
                break
            rows = parse(html, today)
            hit = 0
            for r in rows:
                if r["id"] in found or r["id"] in seen:
                    continue
                if not r["org"]:   # 프로매칭(1:1 헤드헌팅) 공고는 기관명이 가려져 있음 → 제외
                    continue
                if r["deadline"] and r["deadline"] < today.isoformat():
                    continue
                if SKIP.search(r["title"]):   # 직무 목록(보험심사 등)도 외래·병동·PA와 묶인 공고가 섞임 (12/29 민병원)
                    continue
                found[r["id"]] = (r, name)
                hit += 1
            print(f"[nurscape] {name}: 목록 {len(rows)}건 중 {hit}건")
            time.sleep(5)
        b.close()
    jobs = []
    for sid, (r, name) in found.items():
        d = r["detail"]
        emp = next((x for x in d if re.search(r"정규|계약|별정|아르바이트|인턴|파견|촉탁|소속|연구원|소득자|파트|시급", x)), None)
        loc = next((x for x in d if REGION.match(x)), None)
        # 연봉 범위 등 너스케입이 정리한 정보는 저장하지 않는다 (공개 저장소 · 약관상 정보 유통 금지, 사용자 12/17)
        d = [x for x in d if not re.search(r"만원|협의|회사|내규|면접", x)]
        list_text = " · ".join(x for x in [r["org"], r["title"], *d, r["career"], r["reg"]] if x)
        jobs.append(Job(
            source="nurscape", source_id=sid, title=r["title"][:150], org=r["org"], url=DETAIL.format(sid),
            deadline=r["deadline"], location=loc, employment_type=emp,
            raw_text=f"[{name}] {list_text}"[:3000],
            extra={"list_text": list_text, "nurse_fg": name, "career": r["career"],
                   "source_name": "너스케입"},
        ))
    print(f"[nurscape] 후보 {len(jobs)}건")
    return jobs
