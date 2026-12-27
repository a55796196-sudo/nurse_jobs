"""새 채용 출처 후보가 GitHub Actions에서 실제로 열리는지 확인 (수집하지 않고 결과만 출력, 12/21).

python -m src.sources.probe  → 후보 호스트마다 목록 응답 건수·최근 공고 제목 몇 개를 찍는다.
"""
from __future__ import annotations

import json

import requests

UA = {"User-Agent": "Mozilla/5.0"}

# recruiter.co.kr 후보 (병원·공공기관). 응답이 오면 hospitals.SITES 에 넣는다.
RECRUITER = [
    "gilhospital", "caumc", "smc", "symcs", "knuh", "jbuh", "csuh",
    "snuh", "kbsmc", "hyumc", "kuh", "khmc", "eumc", "ajoumc", "hallym", "schmc", "cmc", "cmcseoul",
    "bohun", "comwel", "kohi", "khidi", "nhis", "hira", "redcross", "kdca", "kuksiwon", "kpcc", "kihasa",
    "khis", "nmhc", "ncmh", "ksmc", "drh", "hanyang", "dkuh", "gdph", "seoulmc", "brmh", "ilsanpaik",
    # 12/27 추가 후보: 보건·의료 공공기관, 지방의료원, 대학병원
    "nids", "drugsafe", "kids", "khepi", "neca", "kofih", "nrc", "kosha", "nps", "kead", "kmdia", "kpta",
    "kpbma", "kcdc", "nhiss", "nhisilsan", "hiraa", "kirams", "kcch", "ncc", "kfda", "mfds", "nifds",
    "khidi", "kohi", "koiha", "kona", "kfs", "khf", "lh", "kepco", "kogas", "kwater", "korail", "humetro",
    "seoulmetro", "sisul", "kosaf", "kicox", "kotra", "kca", "kosmes", "keiti", "kiost",
    "incheonmc", "suwonmc", "anseongmc", "uijeongbumc", "pocheonmc", "ichonmc", "gmc", "ghmc", "dmc",
    "eumc", "kuhs", "dumc", "kyuh", "wkuh", "inha", "ewha", "sch", "hallym", "cmcnu", "catholic",
    "kangdong", "kdh", "ndmc", "hyemin", "nowon", "seouluniv", "snubh", "amc", "smc", "smcrecruit",
]

# Workday 공개 채용 API (CRO·제약). (tenant, wd번호, site)
WORKDAY = [
    ("iqvia", "wd1", "IQVIA"),
    ("syneoshealth", "wd12", "Syneos_Health_External_Site"),
    ("fortrea", "wd1", "Fortrea"),
    ("icon", "wd3", "broadbean_external"),
    ("parexel", "wd1", "Parexel_External_Careers"),
]


def recruiter(host: str) -> str:
    try:
        r = requests.post(f"https://{host}.recruiter.co.kr/app/jobnotice/list.json",
                          data={"jobnoticeStateCode": "10", "pageSize": "20", "currentPage": "1"}, headers=UA, timeout=20)
        if r.status_code != 200:
            return f"HTTP {r.status_code}"
        items = r.json().get("list") or []
        names = [" ".join((i.get("jobnoticeName") or "").split())[:40] for i in items[:3]]
        return f"OK {len(items)}건 | " + " / ".join(names)
    except Exception as e:  # noqa: BLE001
        return f"실패 {type(e).__name__}"


def workday(tenant: str, wd: str, site: str) -> str:
    url = f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
    try:
        r = requests.post(url, json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "Korea"},
                          headers={**UA, "Content-Type": "application/json", "Accept": "application/json"}, timeout=20)
        if r.status_code != 200:
            return f"HTTP {r.status_code}"
        d = r.json()
        posts = d.get("jobPostings") or []
        names = [f"{p.get('title')} @ {p.get('locationsText')}" for p in posts[:4]]
        return f"OK total={d.get('total')} | " + " / ".join(names)
    except Exception as e:  # noqa: BLE001
        return f"실패 {type(e).__name__}"


ALIO_WIDE = r"간호|보건|요양직|심사직|건강|의료|역학|감염|방역|임상|약무|CRC|CRA|산업안전|안전보건|(?<![A-Z])RA(?![A-Z])"


def alio_wide() -> None:
    """잡알리오 진행 중 공고 전체를 받아, 지금 필터(alio.py)에는 안 걸리고 넓힌 필터에만 걸리는 공고 제목을 찍는다."""
    import os
    import re
    from . import alio
    key = (os.environ.get("DATA_GO_KR_KEY") or "").strip()
    if not key:
        print("[alio-wide] 키 없음")
        return
    total, extra = 0, []
    for page in range(1, 30):
        items = alio._get({"serviceKey": key, "pageNo": page, "numOfRows": 100, "resultType": "json", "ongoingYn": "Y"}).json().get("result") or []
        total += len(items)
        for it in items:
            text = " ".join(str(it.get(k) or "") for k in ("recrutPbancTtl", "ncsCdNmLst", "aplyQlfcCn", "prefCondCn", "recrutSeNm"))
            now = alio.NURSE_PATTERN.search(text) or alio.MED_PATTERN.search(text) or alio.MED_ORG.search(str(it.get("instNm") or ""))
            if not now and re.search(ALIO_WIDE, text):
                extra.append(f"{it.get('instNm')} | {it.get('recrutPbancTtl')} | {it.get('ncsCdNmLst')} | ~{it.get('pbancEndYmd')}")
        if len(items) < 100:
            break
    print(f"[alio-wide] 진행 중 전체 {total}건, 넓힌 필터에만 걸린 {len(extra)}건")
    for x in extra:
        print("  ", x[:200])


if __name__ == "__main__":
    alio_wide()
    for h in dict.fromkeys(RECRUITER):
        print(f"[recruiter] {h}: {recruiter(h)}")
    for t in WORKDAY:
        print(f"[workday] {t[0]}: {workday(*t)}")
