"""공고 데이터 구조."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional
import re

# 탈임상 카테고리 (순서 = 화면·정리글에 나오는 순서, 주된 관심사가 위)
CATEGORIES = {
    "기업": {"emoji": "🏭", "color": "#E0556D", "desc": "산업간호사·보건관리자·제약·보험심사·헬스케어"},
    "공공": {"emoji": "🏛️", "color": "#E08A1E", "desc": "공기업·공무원·보건소·군무원"},
    "연구": {"emoji": "🔬", "color": "#2F86C8", "desc": "CRC·CRA·연구간호사·연구기관"},
    "학교": {"emoji": "🏫", "color": "#2E9E6E", "desc": "보건교사·학교 보건실"},
    "기타": {"emoji": "🌏", "color": "#6C5CE0", "desc": "미군부대 등 위 4개에 안 맞는 비임상"},
}

# 세부 분류 (= 네이버 블로그 카테고리 이름). 값: (색을 정하는 CATEGORIES 키, 썸네일 왼쪽 위 칩 글자)
# 정하는 순서: ① 직무(보건관리자·산업간호사·보험심사 → 임상연구 → 보건교사) → ② 기관(보건소/지자체 → 공공기관) → ③ 기타
# (보건관리자·보험심사 공고는 칩만 직무 이름으로 나감 → src/render.py _pal)
SUBCATEGORIES = {
    "산업간호사/기업": ("기업", "기업"),
    "공공기관": ("공공", "공공기관"),
    "보건소/지자체": ("공공", "보건소·지자체"),
    "임상연구": ("연구", "임상연구"),
    "보건교사": ("학교", "학교 보건실"),
    "기타": ("기타", "기타"),
}
LOCAL_GOV = r"보건소|보건지소|보건진료소|치매안심|정신건강복지|방문건강|[시군구]청|(특별|광역)?시\s*[가-힣]+구$|[가-힣]+[시군]$"


def subcat(job: "Job") -> str:
    """세부 분류. 저장된 값이 없으면(예전 공고) 직무 → 기관 순서로 추정."""
    if job.subcategory in SUBCATEGORIES:
        return job.subcategory
    t = " ".join(str(x or "") for x in (job.org, job.title, job.job_role, job.department))
    public_hq = re.search(r"심사평가원|국민건강보험공단(?!\s*일산병원)", t)
    if re.search(r"보건관리|산업간호|근로자건강센터|산업보건", t) or (re.search(r"보험심사|심사청구|심사간호|적정성", t) and not public_hq):
        return "산업간호사/기업"
    if job.category == "연구":
        return "임상연구"
    if job.category == "학교":
        return "보건교사"
    if job.source == "gojobs" or re.search(LOCAL_GOV, job.org.strip()) or re.search(r"보건소|치매안심|정신건강복지", t):
        return "보건소/지자체"
    return {"공공": "공공기관", "기업": "산업간호사/기업"}.get(job.category or "", "기타")


@dataclass
class Job:
    source: str            # 수집 출처 (alio, saramin ...)
    source_id: str         # 출처 안에서의 고유 ID
    title: str
    org: str               # 기관/회사명
    url: str
    deadline: Optional[str] = None   # YYYY-MM-DD
    location: Optional[str] = None
    employment_type: Optional[str] = None
    raw_text: str = ""     # AI 분류에 쓰는 원문 요약 텍스트
    start_date: Optional[str] = None  # 접수 시작일 YYYY-MM-DD
    extra: dict = field(default_factory=dict)  # 출처 API 원본 항목 (모집인원·전형 등)

    # AI 분류 결과
    is_target: Optional[bool] = None     # 간호사 대상 탈임상 공고인가
    category: Optional[str] = None       # CATEGORIES 키 (색). subcategory 의 상위 분류와 같아야 함
    subcategory: Optional[str] = None    # SUBCATEGORIES 키 (블로그 카테고리·칩 이름)
    job_role: Optional[str] = None       # 예: 산업간호사, CRC, 간호직 공무원
    summary: Optional[str] = None        # 2~3문장 한국어 요약
    requirements: list[str] = field(default_factory=list)  # 핵심 자격요건
    tags: list[str] = field(default_factory=list)

    # 블로그 글용 (blog_pick=True 인 공고만 채움)
    blog_pick: Optional[bool] = None     # 오늘 개별 블로그 글로 올릴 공고인가 (하루 3~5개)
    qualifications: list[str] = field(default_factory=list)  # 지원 자격 전체
    preferred: list[str] = field(default_factory=list)       # 우대 사항
    process: Optional[str] = None        # 전형 절차 (예: 서류 → 필기 → 면접)
    headcount: Optional[str] = None      # 모집 인원
    blog_comment: Optional[str] = None   # 리브의 한마디 (2~3문장, 이 공고만의 포인트)
    ig_tip: Optional[str] = None         # 인스타 한줄 TIP (간결체, '~한 분께 추천합니다')
    department: Optional[str] = None     # 소속 부서 (예: 간호행정부, 일차의료거점지원센터)
    salary: Optional[str] = None         # 급여 (원문에 있을 때만)
    work_hours: Optional[str] = None     # 근무시간·근무형태 (예: 09:00~18:00 / 3교대)
    benefits: list[str] = field(default_factory=list)  # 복리후생 (원문에 있을 때만)
    faq: list[list[str]] = field(default_factory=list)  # (사용 안 함, 예전 데이터 호환용)
    intro: Optional[str] = None          # 글 도입부 2~3문장 (공고마다 다르게)
    salary_detail: list[str] = field(default_factory=list)  # 💰 급여 칸: 연봉/일급, 월 환산, 포함·미포함 항목
    duties: list[str] = field(default_factory=list)         # 📎 직무내용
    contract_period: Optional[str] = None  # 계약기간 (예: 2027.01.18~2027.05.02)
    address: Optional[str] = None          # 상세 근무지 주소
    deadline_time: Optional[str] = None    # 마감 시각 (예: 16:00)
    education: Optional[str] = None        # 학력 조건만 (예: 학력무관, 학사 이상)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.source_id}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Job":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
