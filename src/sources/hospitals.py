"""병원·공공의료기관 자체 채용 사이트(recruiter.co.kr)를 매일 직접 훑는다 (2026-12-18 추가).

널스빌리지·너스케입 같은 모음 사이트를 거치지 않고 원 게시처(기관 채용 홈페이지)에서 바로 가져오기 위함.
- 목록: 각 사이트가 자기 목록 화면에 쓰는 /app/jobnotice/list.json (robots.txt 허용 경로, 최신순).
  신형 사이트(/career/jobs)도 같은 목록을 돌려준다. 상세 주소(/app/jobnotice/view)는 신형이면 /career/jobs/ID 로 넘어간다.
- 제목으로 임상(병동·조무사·의사직 등)을 거르고, 남은 공고만 sites._read_detail 로 상세(본문·이미지 OCR)를 읽는다.
- source="site", source_id="호스트:공고번호" (sites.enrich 가 찾는 공고와 같은 출처 이름).
GitHub Actions(국내 사이트 접속 가능)에서 동작한다. 상세 읽기에는 Playwright 필요(없으면 목록 정보만).
"""
from __future__ import annotations

import re
from datetime import datetime

import requests

from ..models import Job

# 호스트 → (기관명, 지역). 지역은 기관 대표 소재지(분원이 있으면 제목·본문으로 다시 판단)
SITES: dict[str, tuple[str, str | None]] = {
    "yuhs": ("연세대학교의료원", None),            # 신촌·강남·용인 세브란스
    "kumc": ("고려대학교의료원", None),            # 안암·구로·안산
    "nmc": ("국립중앙의료원", "서울 중구"),
    "ncc": ("국립암센터", "경기 고양"),
    "snubh": ("분당서울대학교병원", "경기 성남"),
    "nhimc": ("국민건강보험공단 일산병원", "경기 고양"),
    "kirams": ("한국원자력의학원", "서울 노원구"),
    "koda1458": ("한국장기조직기증원", "서울"),
    "snudh": ("서울대학교치과병원", "서울 종로구"),
    "medical": ("경기도의료원", "경기"),
    "inhauh": ("인하대학교병원", "인천 중구"),
    "ish-recruiter": ("국제성모병원", "인천 서구"),
    "paik": ("인제대학교 백병원", None),            # 상계·일산·부산·해운대
    "pnuh": ("부산대학교병원", "부산 서구"),
    "pnuyh": ("양산부산대학교병원", "경남 양산"),
    "diramsjob": ("동남권원자력의학원", "부산 기장군"),
    "cbnuh": ("충북대학교병원", "충북 청주"),
    "cnuhinsa": ("충남대학교병원", "대전 중구"),
    "cnuh": ("전남대학교병원", "광주 동구"),
    "ywmc": ("원주세브란스기독병원", "강원 원주"),
    # 12/21 추가 (probe 로 목록 응답 확인)
    "gilhospital": ("가천대길병원", "인천 남동구"),
    "caumc": ("중앙대학교의료원", None),          # 서울·광명
    "smc": ("서울의료원", "서울 중랑구"),
    "brmh": ("보라매병원", "서울 동작구"),
    "hyumc": ("한양대학교의료원", None),          # 서울·구리
    "ajoumc": ("아주대학교의료원", "경기 수원"),
    "symcs": ("삼육서울병원", "서울 동대문구"),
    "knuh": ("경북대학교병원", "대구"),
    "jbuh": ("전북대학교병원", "전북 전주"),
    "csuh": ("조선대학교병원", "광주 동구"),
    # 보건 분야 공공기관
    "kohi": ("한국보건복지인재원", "충북 청주"),
    "khidi": ("한국보건산업진흥원", "충북 청주"),
    # 12/27 추가 (probe 로 목록 응답 확인) — 공공기관 놓치지 않기
    "nps": ("국민연금공단", None),                # 근로능력평가·장애심사 등 간호사 자격 직무
    "kihasa": ("한국보건사회연구원", "세종"),
    "wkuh": ("원광대학교병원", "전북 익산"),
}

# 간호사 면허로 갈 만한 비임상 후보 (제목 기준, 넓게)
WANT = re.compile(
    r"간호|보건관리|산업보건|연구원|연구간호|코디네이터|CRC|CRA|임상시험|임상연구|보험심사|심사|적정성|"
    r"QI|QPS|환자안전|감염관리|건강증진|검진|결핵|상담|근로능력|활동능력|장애심사|사업인력|사업계약|보건", re.I)
# 제목만 봐도 임상·타 직종인 공고 (상세를 읽지 않음)
CLINICAL = re.compile(
    r"간호조무사|기능원|간호간병|병동|외래간호|수술실|중환자|응급|진료지원|(?<!감염관리)(?<!결핵)전담\s*간호사|분만|투석|인공신장|신생아|"
    r"신규\s*간호사|간호사\s*\(?신규|신입\s*간호사|간호국|의사(?![결소])|박사후|진료교원|전공의|전임의|임상강사|교수|약사|"
    r"방사선사|임상병리|물리치료|작업치료|영양사|조리|미화|보안|시설|운전", re.I)
MAX_DETAIL = 30   # 한 번 실행에 상세를 읽는 최대 공고 수 (나머지는 목록 정보만)


def _date(d: dict | None) -> str | None:
    if not d or not d.get("time"):
        return None
    return datetime.fromtimestamp(d["time"] / 1000).date().isoformat()


def _list(host: str) -> list[dict]:
    r = requests.post(f"https://{host}.recruiter.co.kr/app/jobnotice/list.json",
                      data={"jobnoticeStateCode": "10", "pageSize": "100", "currentPage": "1"},
                      headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    return r.json().get("list") or []


def fetch(seen: set[str] | None = None, known_titles: list[str] | None = None, today: str | None = None) -> list[Job]:
    from .sites import _read_detail, _similar

    seen = seen or set()
    known = list(known_titles or [])
    today = today or datetime.now().date().isoformat()
    picked: list[Job] = []
    for host, (org, loc) in SITES.items():
        try:
            items = _list(host)
        except Exception as e:  # noqa: BLE001
            print(f"[hospitals] {host} 목록 실패: {e}")
            continue
        n = 0
        for it in items:
            title = " ".join((it.get("jobnoticeName") or "").split())
            if it.get("receiptState") not in ("접수중", "접수전"):
                continue
            deadline = _date(it.get("applyEndDate"))
            if deadline and deadline < today:
                continue
            if not WANT.search(title) or CLINICAL.search(title):
                continue
            sid = f"{host}.recruiter.co.kr:{it['jobnoticeSn']}"
            if f"site:{sid}" in seen or any(_similar(title, t) >= 0.6 for t in known):
                continue
            url = (f"https://{host}.recruiter.co.kr/app/jobnotice/view?"
                   f"systemKindCode={it.get('systemKindCode') or 'MRS2'}&jobnoticeSn={it['jobnoticeSn']}")
            job = Job(source="site", source_id=sid, title=title, org=org, url=url, deadline=deadline, location=loc,
                      raw_text=title)
            job.extra.update({"homepage_url": url, "recruit_type": it.get("recruitTypeName"),
                              "apply_start": _date(it.get("applyStartDate")), "list_class": it.get("recruitClassName")})
            picked.append(job)
            known.append(title)
            n += 1
        print(f"[hospitals] {org}: 목록 {len(items)}건 중 후보 {n}건")

    if not picked:
        return []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[hospitals] playwright 없음 → 목록 정보만")
        return picked
    picked.sort(key=lambda j: j.deadline or "9999")   # 마감 가까운 것부터 상세 읽기
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        for j in picked[:MAX_DETAIL]:
            try:
                j.extra.update(_read_detail(page, j.url, f"site-{j.source_id.replace(':', '-')}"))
                j.url = j.extra.get("detail_url") or j.url
                if page.url and "/career/jobs/" in page.url:   # 신형 사이트는 주소가 바뀜 → 독자용 링크도 바뀐 주소로
                    j.url = j.extra["homepage_url"] = page.url.split("#")[0]
                j.raw_text = (j.title + " " + j.extra.get("site_text", "") + " " + j.extra.get("site_ocr", ""))[:3000]
                print(f"[hospitals] 상세 OK: {j.org} {j.title[:40]}")
            except Exception as e:  # noqa: BLE001
                print(f"[hospitals] 상세 실패 {j.url}: {e}")
        browser.close()
    return picked
