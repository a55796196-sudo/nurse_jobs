"""CRO·제약사 공식 채용 페이지(Workday)에서 한국 근무 임상 직무를 직접 가져온다 (2026-12-21 추가).

네이버 카페(cracrc) 수집을 멈춘 뒤, 카페가 하던 'CRO CRA 공고' 역할을 원 게시처에서 대신한다.
- Workday 공개 채용 API: POST https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs
  (회사 채용 페이지가 화면을 그릴 때 쓰는 목록, 로그인 불필요). 상세는 같은 경로 + externalPath 로 GET.
- 한국 근무(locationsText 에 Korea/KOR/Seoul) + 임상 직무 제목만 남긴다.
- source="cro", source_id="tenant:jobReqId", url=회사 채용 페이지의 공고 주소.
호출이 몰리면 429 가 나므로 회사마다 쉬어 가며 읽는다.
"""
from __future__ import annotations

import html
import re
import time
from datetime import date

import requests

from ..models import Job

# (tenant, wd 번호, site, 회사명)
COMPANIES = [
    ("syneoshealth", "wd12", "Syneos_Health_External_Site", "Syneos Health"),
    ("iqvia", "wd1", "IQVIA", "IQVIA"),
    ("fortrea", "wd1", "Fortrea", "Fortrea"),
    ("icon", "wd3", "broadbean_external", "ICON"),
    ("parexel", "wd1", "Parexel_External_Careers", "Parexel"),
]
KOREA = re.compile(r"Korea|KOR\b|KOR-|Seoul", re.I)
WANT = re.compile(r"CRA|Clinical Research|Clinical Trial|CTA|CTM|Study Start|Start[- ]?up|Site|Monitor|"
                  r"Clinical Operation|Project (Manager|Specialist|Coordinator)|Regulatory|Pharmacovigilance|Safety|Patient", re.I)
UA = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json", "Accept": "application/json"}


def _post(url: str, body: dict) -> dict:
    for i in range(4):
        r = requests.post(url, json=body, headers=UA, timeout=30)
        if r.status_code == 429:
            time.sleep(10 * (i + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("429 반복")


def _get(url: str) -> dict:
    for i in range(3):
        r = requests.get(url, headers=UA, timeout=30)
        if r.status_code == 429:
            time.sleep(10 * (i + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("429 반복")


def _text(h: str) -> str:
    h = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", h or "", flags=re.I)
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def fetch(seen: set[str] | None = None) -> list[Job]:
    seen = seen or set()
    jobs: list[Job] = []
    for tenant, wd, site, name in COMPANIES:
        base = f"https://{tenant}.{wd}.myworkdayjobs.com"
        api = f"{base}/wday/cxs/{tenant}/{site}"
        try:
            posts, offset = [], 0
            while offset < 100:
                d = _post(f"{api}/jobs", {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": "Korea"})
                batch = d.get("jobPostings") or []
                posts += batch
                if len(batch) < 20:
                    break
                offset += 20
                time.sleep(2)
        except Exception as e:  # noqa: BLE001
            print(f"[cro] {name} 목록 실패: {e}")
            time.sleep(5)
            continue
        n = 0
        for p in posts:
            title, loc, path = p.get("title") or "", p.get("locationsText") or "", p.get("externalPath") or ""
            if not (KOREA.search(loc) or KOREA.search(title)) or not WANT.search(title) or not path:
                continue
            rid = (p.get("bulletFields") or [path.rsplit("_", 1)[-1]])[0]
            sid = f"{tenant}:{rid}"
            if f"cro:{sid}" in seen:
                continue
            url = f"{base}/en-US/{site}{path}"
            job = Job(source="cro", source_id=sid, title=title, org=name, url=url, location="서울" if "Seoul" in loc or "KOR" in loc else None)
            job.extra.update({"homepage_url": url, "locations_text": loc, "posted_on": p.get("postedOn")})
            try:
                info = (_get(f"{api}{path}") or {}).get("jobPostingInfo") or {}
                body = _text(info.get("jobDescription") or "")
                job.extra.update({"site_text": body[:8000], "time_type": info.get("timeType"),
                                  "remote_type": info.get("remoteType"), "start_date": info.get("startDate")})
                job.employment_type = info.get("timeType")
                job.raw_text = (title + " " + loc + " " + body)[:3000]
                time.sleep(1.5)
            except Exception as e:  # noqa: BLE001
                print(f"[cro] {name} 상세 실패 {title[:30]}: {e}")
                job.raw_text = f"{title} {loc}"
            jobs.append(job)
            n += 1
        print(f"[cro] {name}: 한국 공고 {len(posts)}건 중 임상 직무 {n}건")
        time.sleep(5)
    return jobs


if __name__ == "__main__":
    for j in fetch():
        print(j.org, "|", j.title, "|", j.extra.get("locations_text"), "|", j.url)
