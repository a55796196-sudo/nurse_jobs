"""잡알리오(공공기관 채용정보) - 공공데이터포털 공식 API.

신청: data.go.kr 에서 '공공기관 채용정보 조회서비스' 검색 → 활용신청
환경변수: DATA_GO_KR_KEY (일반 인증키, Decoding 값)
"""
from __future__ import annotations

import os
import re

import time

import requests

from ..models import Job

ENDPOINTS = [
    "https://apis.data.go.kr/1051000/recruitment/{path}",
    "http://apis.data.go.kr/1051000/recruitment/{path}",
]


def _get(params: dict, path: str = "list") -> requests.Response:
    """data.go.kr 은 가끔 응답이 느리거나 끊겨서 https/http 를 번갈아 재시도."""
    last: Exception | None = None
    for attempt in range(4):
        url = ENDPOINTS[attempt % 2].format(path=path)
        try:
            r = requests.get(url, params=params, timeout=60)
            if r.status_code == 200:
                return r
            last = RuntimeError(f"HTTP {r.status_code} ({url.split(':')[0]}): {r.text[:300]}")
        except requests.RequestException as e:
            last = e
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"잡알리오 API 호출 실패: {last}")


NURSE_PATTERN = re.compile(r"간호|보건관리|보건직|보건교사|임상연구|CRC|CRA", re.I)
# 의료기기·의약품 안전 관련 기관과 인허가·임상 직무 (임상 경력자가 옮겨 가는 공공 직무 후보)
MED_ORG = re.compile(r"의료기기안전정보원|의약품안전관리원|식품의약품안전평가원|임상시험지원재단|보건의료연구원|보건산업진흥원|의료기기산업|첨단의료")
# 공공기관은 놓치지 않도록 (사용자 12/27): 보건·의료 NCS 공고나 보건 관련 기관 공고는 본문에 '간호'가 없어도 일단 수집
# (사업인력·연구직·계약직 등 첨부 공고문에만 간호사 자격이 적힌 경우). 제목만 봐도 타 직종인 것만 뺀다.
WIDE_NCS = re.compile(r"보건\.?의료")
WIDE_ORG = re.compile(r"보건|의료|건강|병원|적십자|국민연금|근로복지|산업안전|질병|의약|복지")
WIDE_EXCLUDE = re.compile(
    r"의사|전문의|의과|치과\s*인턴|인턴\s*모집|전공의|레지던트|전임의|교수|촉탁의|약사|약무|방사선|물리치료|작업치료|임상병리|"
    r"치과위생|요양보호|조리|청소|미화|보안|경비|시설|기계|전기|운전|영양|임상심리|수련생|체육선수|청능|청각|병역|"
    r"합격자|결과\s*발표|면접\s*안내|원장|본부장|임원|감사\s*공모|일용|단기노무", re.I)
MED_PATTERN = re.compile(r"인허가|의료기기|임상시험|약물감시|(?<![A-Z])RA(?![A-Z])", re.I)


def _fmt_date(s: str | None) -> str | None:
    if not s:
        return None
    digits = re.sub(r"\D", "", s)[:8]
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}" if len(digits) == 8 else None


def fetch(max_pages: int = 15) -> list[Job]:
    key = (os.environ.get("DATA_GO_KR_KEY") or "").strip()
    if not key:
        print("[alio] DATA_GO_KR_KEY 없음 → 건너뜀")
        return []

    jobs: list[Job] = []
    for page in range(1, max_pages + 1):
        resp = _get(
            {
                "serviceKey": key,
                "pageNo": page,
                "numOfRows": 100,
                "resultType": "json",
                "ongoingYn": "Y",  # 진행 중인 공고만
            }
        )
        try:
            data = resp.json()
        except ValueError:  # 키 오류 등은 XML로 옴
            raise RuntimeError(f"예상과 다른 응답: {resp.text[:300]}")
        items = data.get("result") or []
        if not items:
            break

        for it in items:
            text = " ".join(
                str(it.get(k) or "")
                for k in ("recrutPbancTtl", "ncsCdNmLst", "aplyQlfcCn", "prefCondCn", "recrutSeNm")
            )
            org = str(it.get("instNm") or "")
            title = str(it.get("recrutPbancTtl") or "")
            wide = False
            if not (NURSE_PATTERN.search(text) or MED_PATTERN.search(text) or MED_ORG.search(org)):
                if (WIDE_NCS.search(str(it.get("ncsCdNmLst") or "")) or WIDE_ORG.search(org)) and not WIDE_EXCLUDE.search(title):
                    wide = True
                else:
                    continue
            jobs.append(
                Job(
                    source="alio",
                    source_id=str(it.get("recrutPblntSn")),
                    title=str(it.get("recrutPbancTtl") or "").strip(),
                    org=str(it.get("instNm") or "").strip(),
                    url=it.get("srcUrl") or f"https://job.alio.go.kr/recruitview.do?idx={it.get('recrutPblntSn')}",
                    deadline=_fmt_date(it.get("pbancEndYmd")),
                    location=it.get("workRgnNmLst"),
                    employment_type=it.get("hireTypeNmLst"),
                    raw_text=text[:2000],
                    start_date=_fmt_date(it.get("pbancBgngYmd")),
                    extra={**{k: str(v)[:1500] for k, v in it.items() if v not in (None, "", [])},
                           **({"alio_wide": True} if wide else {})},
                )
            )
        if len(items) < 100:
            break

    # 간호 공고만 상세 API 호출 (첨부파일 목록 등). 실패해도 목록 정보로 진행.
    for j in jobs:
        try:
            det = _get({"serviceKey": key, "resultType": "json", "sn": j.source_id}, path="detail").json().get("result") or {}
            j.extra["files"] = [f.get("atchFileNm") for f in det.get("files") or [] if f.get("atchFileNm")]
        except Exception as e:  # noqa: BLE001
            print(f"[alio] 상세 실패 {j.source_id}: {e}")
        j.extra["alio_url"] = f"https://job.alio.go.kr/recruitview.do?idx={j.source_id}"

    print(f"[alio] 간호 관련 {len(jobs)}건")
    return jobs
