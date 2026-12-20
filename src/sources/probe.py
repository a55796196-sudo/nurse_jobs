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


if __name__ == "__main__":
    for h in RECRUITER:
        print(f"[recruiter] {h}: {recruiter(h)}")
    for t in WORKDAY:
        print(f"[workday] {t[0]}: {workday(*t)}")
