"""네이버 블로그 예약 발행 시각 (tools/naver_draft.py 의 _slot_hm 과 같은 규칙 — 둘을 함께 고칠 것).

09:00 총정리 → 공고 글 1시간 간격 10·11·12…시 (사용자 12/22) → 가이드:
실무/직장생활 11시·지원금 12시·자격증/시험 15시는 고정 자리(공고 글이 피함), 취업준비·직무 알아보기는 마지막 공고 글 다음 시각.
인스타 피드는 이 시각 뒤에 올린다 (공고 모음 = 마지막 공고 글 뒤, 가이드 = 가이드 글 뒤).
"""
from __future__ import annotations

SUMMARY_HOUR = 9
JOB_OFFSETS = list(range(1, 15))          # 10시부터 1시간 간격 (23시까지)
GUIDE_SLOT_HOUR = {"실무/직장생활": 11, "지원금": 12, "자격증/시험": 15}


def job_hours(n_posts: int, guide_category: str = "") -> list[int]:
    reserved = GUIDE_SLOT_HOUR.get(guide_category)
    hours = [SUMMARY_HOUR + d for d in JOB_OFFSETS if SUMMARY_HOUR + d <= 23 and SUMMARY_HOUR + d != reserved]
    return hours[:max(n_posts, 0)]


def guide_hour(n_posts: int, guide_category: str = "") -> int:
    reserved = GUIDE_SLOT_HOUR.get(guide_category)
    if reserved is not None:
        return reserved
    hours = job_hours(n_posts, guide_category)
    last = max(hours) if hours else SUMMARY_HOUR
    return min(last + 1, 23)
