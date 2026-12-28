"""공고별 네이버 블로그 글 생성.

네이버 에디터에 붙여넣었을 때 서식이 유지되도록 단순한 HTML(h2/h3/p/ul/b/a)만 사용한다.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from .models import Job, subcat
from .render import d_label

BLOG_ID = "live_in_fact"
IG_ID = "live_in_fact"
IG_URL = f"https://www.instagram.com/{IG_ID}/"


IG_CTA_FROM = "2026-12-07"   # 인스타 업로드를 잠시 멈춘 동안은 안내를 빼고, 이 날짜(발행일)부터 다시 넣음


def ig_cta_html(center: bool = False, day: str | None = None) -> str:
    """블로그 글 끝 인스타 안내: 인스타에만 있는 것(아침에 먼저·마감 알림)을 알려 팔로우할 이유를 준다."""
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone(timedelta(hours=9)))
    pub = day or (now.date() + timedelta(days=1 if now.hour >= 15 else 0)).isoformat()
    st = ' style="text-align:center"' if center else ""
    # 이웃 추가 안내: 구걸 대신 '새 공고를 놓치지 않는다'는 이유를 준다 (발행 시각은 적지 않음)
    neighbor = (f"<p{st}>📌 <b>매일 탈임상 채용공고를 정리해 올립니다.</b><br>"
                f"이웃 추가해 두면 새 공고를 놓치지 않습니다.</p><p>&nbsp;</p>")
    if pub < IG_CTA_FROM:
        return neighbor
    # '아침에 먼저'는 쓰지 않는다 — GitHub 예약 실행이 늦어 스토리가 낮·저녁에 올라가는 날이 많음 (사용자 12/7 지적)
    return neighbor + (f"<p{st}>📢 <b>새 공고는 인스타그램 스토리에도 올라옵니다.</b><br>"
            f"마감 하루 전 알림도 스토리로 보내드립니다.<br>"
            f'👉 인스타그램 <a href="{IG_URL}">@{IG_ID}</a> 팔로우하고 놓치지 마세요</p><p>&nbsp;</p>')

AUTHOR = "리브"

# 블로그 카테고리 (네이버 블로그에 만든 이름과 같아야 함): "탈임상 채용공고 > 세부 분류"
BLOG_PARENT = "탈임상 채용공고"


def blog_category(job: Job) -> str:
    return f"{BLOG_PARENT} > {subcat(job)}"


def _e(s) -> str:
    return html.escape(str(s or "")).strip()


def _md(d: date) -> str:
    return f"{d.month}월 {d.day}일"


def _org(job: Job) -> str:
    return re.sub(r"\s+", " ", re.sub(r"^\((재|사|주|의|학)\)|\(주\)|㈜|주식회사", "", job.org)).strip()


EMP_WORDS = (  # (찾는 말, 제목에 쓸 말) — 제목에는 고용형태 한 단어만
    ("무기계약", "무기계약직"), ("임기제", "임기제"), ("비정규직", "계약직"), ("정규직", "정규직"),
    ("기간제", "기간제"), ("계약직", "계약직"), ("대체인력", "대체인력"), ("인턴", "인턴"),
)


def _title_emp(job: Job) -> str:
    """제목용 고용형태 한 단어. 공고 제목 → 고용형태 칸 순서로, 가장 먼저 나온 표현을 쓴다
    (예: '정규직(수습 3개월) 또는 계약직(1년)' → 정규직, '지방시간선택제임기제 마급' → 임기제)."""
    for text in (job.title, job.employment_type or ""):
        hits = []
        for key, word in EMP_WORDS:
            i = text.find(key)
            if i < 0:
                continue
            if key == "정규직" and text[max(0, i - 1):i] == "비":   # '비정규직' 안의 '정규직'
                rest = text.replace("비정규직", "")
                i = rest.find("정규직")
                if i < 0:
                    continue
            hits.append((i, word))
        if hits:
            return min(hits)[1]
    return ""


def _emp(job: Job) -> str:
    """제목용 고용형태: 공고 제목에 쓰인 표현을 우선 (예: 대체인력 계약직)."""
    title = job.title.replace("비정규직", " ")  # '비정규직' 안의 '정규직'을 정규직으로 읽지 않게
    words = [w for w in ("무기계약직", "정규직", "대체인력", "기간제", "계약직", "인턴") if w in title]
    if "비정규직" in job.title and not any(w in words for w in ("기간제", "계약직", "무기계약직")):
        words.append("비정규직")
    if "무기계약직" in words and "계약직" in words:
        words.remove("계약직")
    if words:
        return " ".join(words[:2])
    t = (job.employment_type or "").split(",")[0].strip()
    return {"비정규직": "계약직"}.get(t, t)


METRO = ("서울", "인천", "부산", "대구", "대전", "광주", "울산", "세종", "제주")


def region(job: Job) -> str:
    """제목용 지역: 서울·광역시는 시도명, 도는 시·군 이름 (예: 경기 평택시 → 평택, 서울 강서구 → 서울)."""
    loc = (job.location or "").split(",")[0].strip()
    parts = loc.split()
    if not parts:
        return ""
    if parts[0] in METRO or len(parts) == 1:
        return parts[0]
    city = parts[1]
    if city.endswith("구"):          # 도 + 구 (잘못 들어온 값 등)는 도 이름으로
        return parts[0]
    if city[-1] in "시군" and len(city) > 2:
        city = city[:-1]
    return city


def post_title(job: Job) -> str:
    """예: [고양] 국민건강보험공단 일산병원 간호행정부 간호사 기간제 채용 (~12/1)
    검색어가 '지역 + 직무 + 간호사 채용' 형태라 지역을 앞에, 마감일을 뒤에 둔다."""
    dl = f"(~{int(job.deadline[5:7])}/{int(job.deadline[8:10])})" if job.deadline else "(상시)"
    role = (job.job_role or "").strip()
    if job.department and job.department not in role:
        role = f"{job.department} {role}"
    emp = "" if "강사" in role else _title_emp(job)
    if emp and emp in role:
        emp = ""
    if "간호" not in role and "교사" not in role and not job.extra.get("no_nurse_suffix"):   # 간호사 면허로 지원 불가한 공고 (사용자 12/27)
        role += "(간호사)" if "보건" in role else "(간호사 지원 가능)"
    reg = region(job)
    head = f"[{reg}] " if reg else ""
    return " ".join(f"{head}{_org(job)} {role} {emp} 채용 {dl}".split())


def _x(job: Job, key: str) -> str:
    return str(job.extra.get(key) or "").strip()


def _lines(text: str) -> list[str]:
    """API 원문(줄바꿈·· 기호 섞인 텍스트)을 항목 목록으로."""
    out = []
    for ln in text.replace("\r", "").split("\n"):
        ln = ln.strip(" ·-•ㅁ○*\t")
        if len(ln) > 1:
            out.append(ln)
    return out


NEED = "공고문 확인 필요"


def _is_site_home(url: str) -> bool:
    """공고 상세가 아니라 채용 사이트 첫 화면 주소인지 (경로·번호가 없으면 첫 화면으로 봄)."""
    from urllib.parse import urlparse
    u = urlparse(url or "")
    path = u.path.strip("/")
    return not u.query and (not path or not any(c.isdigit() for c in path))
SALARY_FILE = Path(__file__).resolve().parent.parent / "data" / "alio_salary.json"


@lru_cache(maxsize=1)
def _salary_db() -> dict:
    try:
        return json.loads(SALARY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# 의료기관은 의사·간호사(교대)·행정직 급여가 한 숫자에 섞여 있어 초임·평균보수가 참고가 안 됨
MEDICAL_ORG = ("병원", "의료원", "의학원", "암센터", "혈액원")


def salary_ref(job: Job) -> dict | None:
    """알리오 경영공시 기관별 초임·평균보수 (천원 단위).
    공고에 급여가 있거나 의료기관이면 쓰지 않는다."""
    if job.salary or any(k in job.org for k in MEDICAL_ORG):
        return None
    orgs = _salary_db().get("orgs", {})
    base = re.sub(r"^\((재|사|주)\)|\((재|사|주)\)$|㈜", "", job.org).strip()
    for name in (job.org, base, base + "(주)", "(재)" + base, "(사)" + base):
        if name in orgs:
            return orgs[name]
    return None


def _manwon(thousand: int) -> str:
    return f"약 {round(thousand / 10):,}만 원"


SUMMARY_TAGS = "#탈임상 #탈임상간호사 #간호사채용 #간호사이직 #간호사채용공고 #공공기관채용 #보건교사채용 #채용공고총정리"


def _eul(word: str) -> str:
    """받침에 맞는 목적격 조사 (공고"을" → 공고"를")."""
    ch = next((c for c in reversed(word or "") if "가" <= c <= "힣"), "")
    return "을" if ch and (ord(ch) - 0xAC00) % 28 else "를"


def clean_tag(t: str) -> str:
    """네이버 태그는 한글·영문·숫자·_만 들어감 (&·/·괄호 등이 있으면 입력이 안 됨, 사용자 12/13)."""
    return re.sub(r"[^0-9A-Za-z가-힣_]", "", t or "")


def blog_tags(job: Job) -> list[str]:
    """네이버 태그 칸에 넣을 태그 (5~10개)."""
    tags = [clean_tag(f"{_org(job)}채용"), "간호사채용", "탈임상", "탈임상간호사"]
    for t in job.tags:
        t = clean_tag(t)
        if t and t not in tags:
            tags.append(t)
    extra = {"공공기관": "공공기관채용", "보건소/지자체": "보건소채용", "보건교사": "보건교사채용"}.get(subcat(job), "")
    for t in ("간호사이직", extra):
        if t and t not in tags:
            tags.append(t)
    return tags[:10]


def post_html(job: Job, today: date) -> str:
    label, dl = d_label(job.deadline, today)
    tm = f" {job.deadline_time}" if job.deadline_time else ""
    if job.start_date and dl:
        period = f"{_md(date.fromisoformat(job.start_date))} ~ {_md(dl)}{tm} ({label})"
    elif dl:
        period = f"~ {_md(dl)}{tm} ({label})"
    else:
        period = "상시 (채용 시 마감)"
    total = _x(job, "recrutNope")
    if job.headcount:
        headcount = job.headcount
    elif total not in ("", "0"):
        headcount = f"공고 전체 {total}명 (분야별 인원은 공고문 확인)" if len(set(job.extra.get("steps") or [])) > 1 else f"{total}명"
    else:
        headcount = NEED
    emp = job.employment_type or NEED
    edu = job.education or (_x(job, "acbgCondNmLst") if _x(job, "acbgCondNmLst").count(",") < 2 else "")
    ref = salary_ref(job)
    rows = [
        ("기관", _org(job)),
        ("부서 · 직무", " ".join(x for x in (job.department, job.job_role) if x)),
        ("채용 인원", headcount),
        ("고용 형태", emp),
        ("계약 기간", job.contract_period or ""),   # 고용형태 뒤에 괄호로 붙이면 '계약직 1년 (1년 …)'처럼 겹쳐서 따로 줄로
        ("구분", _x(job, "recrutSeNm")),
        ("근무지", job.address or job.location or NEED),
        ("학력", edu),
        ("급여", job.salary or ("공고에 금액 없음 (아래 경영공시 참고)" if ref and not job.salary_detail else "공고에 금액 없음 (기관 내규)")),
        ("근무 시간", job.work_hours or NEED),
        ("접수 기간", period),
    ]

    out: list[str] = []
    intro = job.intro or job.summary or ""
    out.append(f"<p>{_e(intro)}</p><p>&nbsp;</p>")

    out.append("<h2>📌 채용 개요</h2>")
    out.append('<table border="1" cellpadding="8" style="border-collapse:collapse;width:100%">')
    keep = {"급여", "근무 시간"}  # 없어도 '확인 필요'로 보여줄 항목
    for k, v in rows:
        if (not v or v == NEED) and k not in keep:
            continue
        out.append(f'<tr><td style="width:30%;background:#f5f5f5"><b>{k}</b></td><td>{_e(v)}</td></tr>')
    out.append("</table><p>&nbsp;</p>")

    if job.salary_detail:
        out.append("<h2>💰 급여</h2><ul>" + "".join(f"<li>{_e(x)}</li>" for x in job.salary_detail) + "</ul><p>&nbsp;</p>")
    elif ref:
        year = _salary_db().get("year", "")
        out.append(f"<h2>💰 이 기관 연봉 참고 ({year}년 알리오 경영공시)</h2><ul>")
        if ref.get("starting"):
            out.append(f"<li><b>정규직 신입사원 초임</b> : {_manwon(ref['starting'])}</li>")
        if ref.get("avg"):
            out.append(f"<li><b>정규직 직원 평균보수</b> : {_manwon(ref['avg'])}</li>")
        if ref.get("avg_mugi"):
            out.append(f"<li><b>무기계약직 평균보수</b> : {_manwon(ref['avg_mugi'])}</li>")
        if ref.get("tenure_months"):
            out.append(f"<li><b>정규직 평균 근속</b> : 약 {ref['tenure_months'] // 12}년 {ref['tenure_months'] % 12}개월</li>")
        out.append("</ul><p>※ 기관 전체 기준 공시 금액입니다. 이 공고의 직무·고용형태 급여와 다를 수 있습니다.</p><p>&nbsp;</p>")

    if job.benefits:
        out.append("<h2>🎁 복리후생</h2><ul>" + "".join(f"<li>{_e(b)}</li>" for b in job.benefits) + "</ul><p>&nbsp;</p>")

    quals = job.qualifications or job.requirements or _lines(_x(job, "aplyQlfcCn"))
    if quals:
        out.append("<h2>✅ 지원 자격</h2><ul>" + "".join(f"<li>{_e(q)}</li>" for q in quals[:8]) + "</ul><p>&nbsp;</p>")

    pref = job.preferred or _lines(_x(job, "prefCn"))
    if pref:
        out.append("<h2>⭐ 우대 사항</h2><ul>" + "".join(f"<li>{_e(q)}</li>" for q in pref[:8]) + "</ul><p>&nbsp;</p>")

    if job.duties:
        out.append("<h2>📎 직무내용</h2><ul>" + "".join(f"<li>{_e(d)}</li>" for d in job.duties[:10]) + "</ul><p>&nbsp;</p>")

    steps = _lines(job.process or _x(job, "scrnprcdrMthdExpln"))
    if steps:
        out.append("<h2>🧭 전형 절차</h2><ol>" + "".join(f"<li>{_e(x)}</li>" for x in steps[:8]) + "</ol><p>&nbsp;</p>")

    tip = job.ig_tip or job.blog_comment
    if tip:
        out.append(f"<h2>💡 한줄 TIP</h2><p>{_e(tip)}</p><p>&nbsp;</p>")

    out.append("<h2>🔗 지원하기</h2><ul>")
    alio = job.extra.get("alio_url") or (f"https://job.alio.go.kr/recruitview.do?idx={job.source_id}" if job.source == "alio" else "")
    if alio:
        out.append(f'<li><a href="{_e(alio)}">이 공고 원문 보기 (잡알리오 · 공고문·첨부파일)</a></li>')
    if job.extra.get("search_hint"):
        out.append(f'<li><a href="{_e(job.url)}">경기도교육청 구인정보조회</a> → <b>"{_e(_org(job))}"</b> 검색 후 지원하세요</li>')
    elif _is_site_home(job.url):
        out.append(f'<li><a href="{_e(job.url)}">{_e(_org(job))} 채용 홈페이지</a> → 공고 목록에서 <b>"{_e(job.title)}"</b>{_eul(job.title)} 찾아 지원하세요</li>')
    else:
        out.append(f'<li><a href="{_e(job.url)}">{_link_label(job)}</a></li>')
    if job.extra.get("apply"):
        out.append(f'<li>접수 방법: {_e(job.extra["apply"])}</li>')
    out.append("</ul><p>※ 공고 내용을 요약한 글입니다. 지원 전 원문 공고문을 꼭 확인하세요.</p><p>&nbsp;</p>")
    out.append(ig_cta_html())

    # 해시태그는 본문에 넣지 않는다 — 발행할 때 태그 칸에만 (본문 #태그가 태그로 또 붙어 이중으로 보임, 사용자 12/6). 작업실 [태그 복사] 사용
    return "\n".join(out)


def picks(jobs: list[Job]) -> list[Job]:
    """오늘 개별 글로 올릴 공고 (마감 빠른 순)."""
    return sorted([j for j in jobs if j.is_target and j.blog_pick], key=lambda j: j.deadline or "9999")


# ---------- 매일 '진행 중 공고 전체 정리' 글 (주간 채용 총정리 카테고리) ----------
SUMMARY_CATEGORY = "주간 채용 총정리"
CAT_ORDER = [("보건관리자", "🏭 보건관리자·산업간호사"), ("보험심사", "📑 보험심사"), ("공공기관", "🏛️ 공공기관"), ("보건소/지자체", "🏥 보건소·지자체"),
             ("임상연구", "🔬 임상연구"), ("보건교사", "🏫 보건교사·학교 보건실"), ("기타", "🌏 기타")]


def summary_title(jobs: list[Job], today: date) -> str:
    return f"[{today.month}/{today.day}] 탈임상 간호사 채용공고 총정리 (진행 중 {len(jobs)}건)"


BOARDS = {  # 채용 게시처 주소 → 이름 (기관 홈페이지가 아니면 '공고 원문 보기 (게시처)'로)
    "saramin.co.kr": "사람인", "jobkorea.co.kr": "잡코리아", "incruit.com": "인크루트", "work24.go.kr": "고용24",
    "nursejob.co.kr": "널스잡", "nurse-link.co.kr": "널스링크", "cafe.naver.com": "네이버 카페", "kaohn.or.kr": "직업건강협회",
    "medijob.cc": "메디잡", "catch.co.kr": "캐치", "casemanager.or.kr": "보험심사간호사회", "korea.kr": "정책브리핑",
    "nursevillage.com": "널스빌리지", "worker.co.kr": "건설워커", "nurscape.net": "너스케입", "gojobs.go.kr": "나라일터", "job.alio.go.kr": "잡알리오",
}


def _link_label(job: Job) -> str:
    u = job.url or ""
    if u.startswith("mailto:"):   # 이메일로만 받는 공고 (12/29)
        return f"이메일로 지원하기 ({u[7:]})"
    name = next((v for k, v in BOARDS.items() if k in u), None)
    if name:
        return f"공고 원문 보기 ({name})"
    if job.source == "gojobs":
        return "공고 원문 보기"
    return "기관 채용 홈페이지에서 바로 지원"


def _link(job: Job) -> str:
    return job.extra.get("alio_url") or job.url or ""


DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _read_json(name: str) -> dict:
    try:
        return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _blog_search(word: str) -> str:
    from urllib.parse import quote
    return f"https://blog.naver.com/PostSearchList.naver?blogId={BLOG_ID}&orderType=sim&searchText={quote(word)}"


_BLOG_POSTS: list | None = None
_PICK_DAY: dict | None = None


def _norm(t: str) -> str:
    return re.sub(r"[\W_]|채용|공고", "", t or "")


def _plus_days(day: str, n: int) -> str:
    from datetime import date, timedelta
    try:
        return (date.fromisoformat(day) + timedelta(days=n)).isoformat()
    except ValueError:
        return day


def _post_url(group: list[Job], posted: dict) -> str:
    """이미 발행된 블로그 글 주소 (업로드 기록 data/upload_log.json 의 RSS 항목과 제목으로 맞춤, 사용자 12/14).
    못 찾으면(아직 발행 전 등) 빈 문자열 → 블로그 내 검색 링크로 대신."""
    global _BLOG_POSTS
    if _BLOG_POSTS is None:
        try:
            _BLOG_POSTS = [x for x in json.loads((DATA_DIR / "upload_log.json").read_text(encoding="utf-8"))
                           if x.get("channel") == "블로그" and x.get("link")]
        except (OSError, ValueError):
            _BLOG_POSTS = []
        try:   # 전체 글 목록 (RSS 에 없는 예전 글까지, uploadlog.sync_post_list)
            have = {x["link"] for x in _BLOG_POSTS}
            _BLOG_POSTS += [x for x in json.loads((DATA_DIR / "blog_posts.json").read_text(encoding="utf-8"))
                            if x.get("link") and x["link"] not in have]
        except (OSError, ValueError):
            pass
    global _PICK_DAY
    if _PICK_DAY is None:   # posted.json 에 빠진 글감은 data/jobs 에서 고른 날짜로
        _PICK_DAY = {}
        for f in sorted((DATA_DIR / "jobs").glob("*.json")):
            try:
                for x in json.loads(f.read_text(encoding="utf-8")):
                    if x.get("blog_pick"):
                        _PICK_DAY.setdefault(f"{x.get('source')}:{x.get('source_id')}", f.stem)
            except (OSError, ValueError):
                pass
    for j in group:
        day = str(posted.get(j.key) or _PICK_DAY.get(j.key) or "")[:10]
        if not day:
            continue
        want = _norm(post_title(j))
        org = _norm(re.sub(r"^\S*?(특별자치도|특별자치시|특별시|광역시)\s*", "", _org(j)))
        best, score = "", 0.0
        for x in _BLOG_POSTS:
            t = _norm(x.get("title", ""))
            at = x.get("at", "")[:10]
            # 발행 예정일(posted) 당일~이틀 뒤에 올라간 글만 (같은 기관 다른 공고 글에 잘못 붙지 않게)
            if not t or (org and org not in t) or not (day <= at <= _plus_days(day, 2)):
                continue
            if t == want:
                return x["link"]
            dl = lambda s: (re.findall(r"\((~[\d/]+|상시)\)", s) or [""])[-1]
            if dl(post_title(j)) and dl(x["title"]) and dl(post_title(j)) != dl(x["title"]):
                continue  # 마감 표기가 다르면 다른 공고 글
            a, b = set(re.findall(r"[가-힣A-Za-z0-9]{2,}", post_title(j))), set(re.findall(r"[가-힣A-Za-z0-9]{2,}", x["title"]))
            sc = len(a & b) / max(1, len(a | b)) + (0.5 if at == day else 0.1)   # 발행 예정일 당일 글 우선
            if sc > score:
                best, score = x["link"], sc
        if score >= 0.5:
            return best
    return ""


def _emp_kind(j: Job) -> str:
    """총정리 표의 고용 칸: 정규(정규직·무기계약직) / 비정규(계약·기간제·임기제·대체·인턴·시간강사 등) / 모름이면 빈칸."""
    t = " ".join(x for x in (j.employment_type, j.title) if x)
    non = bool(re.search(r"비정규|계약직|기간제|임기제|대체|인턴|시간강사|위촉|파견|단시간|촉탁|한시", t.replace("무기계약", "")))
    reg = bool(re.search(r"(?<!비)정규|무기계약|기간의 정함이 없는", t))
    if reg and non and re.search(r"정규직.{0,15}(또는|/|,).{0,6}계약", t):
        return "정규/계약"          # '정규직 또는 계약직' 처럼 둘 다 뽑는 공고
    return "비정규" if non else "정규" if reg else ""


def summary_html(jobs: list[Job], today: date) -> str:
    jobs = sorted(jobs, key=lambda j: j.deadline or "9999")
    seen, posted = _read_json("seen.json"), _read_json("posted.json")
    soon = [j for j in jobs if j.deadline and (date.fromisoformat(j.deadline) - today).days <= 3]

    def is_new(j: Job) -> bool:
        try:
            return (today - date.fromisoformat(seen.get(j.key, ""))).days <= 2
        except ValueError:
            return False

    n_new = sum(1 for j in jobs if is_new(j))
    out = [f"<p>{today.month}월 {today.day}일 기준, 지금 지원할 수 있는 <b>탈임상 간호사 채용공고 {len(jobs)}건</b>을 한 번에 정리했습니다."
           + (f" 새로 올라온 공고는 <b>{n_new}건</b>," if n_new else "")
           + (f" <b>3일 안에 마감</b>되는 공고는 <b>{len(soon)}건</b>입니다." if soon else "") + "</p>",
           "<p>🆕 새로 올라온 공고 · 고용: 정규(정규직·무기계약직) / 비정규(계약·기간제 등)<br>📝 누르면 블로그 정리글 · 기관명을 누르면 공고 원문</p><p>&nbsp;</p>"]
    for cat, name in CAT_ORDER:
        group = [j for j in jobs if subcat(j) == cat]
        if not group:
            continue
        out.append(f"<h2>{name} ({len(group)}건)</h2>")
        # 모바일에서 잘리지 않게 3칸 (사용자 12/14): 마감 | 공고(기관 링크 + 직무·근무지·고용 한 줄) | 글
        W = {"마감": 15, "공고": 75, "글": 10}
        th = lambda k: f'<td width="{W[k]}%" style="width:{W[k]}%;text-align:center;white-space:nowrap"><b>{k}</b></td>'
        out.append('<table border="1" cellpadding="6" style="border-collapse:collapse;width:100%;table-layout:fixed;word-break:keep-all">')
        out.append('<tr style="background:#f5f5f5">' + th("마감") + th("공고") + th("글") + "</tr>")
        merged: dict[tuple, list[Job]] = {}
        for j in group:  # 같은 기관·직무·지역·마감은 한 줄로
            role = " ".join(x for x in (j.department, j.job_role) if x) or j.title
            merged.setdefault((_org(j), role, j.location, j.deadline), []).append(j)
        mid = 'style="text-align:center;white-space:nowrap"'
        for (_, role, _, _), same in merged.items():
            j = same[0]
            label, dl = d_label(j.deadline, today)
            urgent = dl is not None and (dl - today).days <= 3
            dcell = (f"{dl.month}/{dl.day}<br>" + (f'<b><span style="color:#e03131">{_e(label)}</span></b>' if urgent else _e(label))) if dl else "상시"
            if len(same) > 1:
                role += f" ({len(same)}건)"
            new = "🆕 " if any(is_new(x) for x in same) else ""
            kind = _emp_kind(j)
            kcell = (f'<b><span style="color:#1971c2">{kind}</span></b>' if kind.startswith("정규")
                     else f'<span style="color:#868e96">{kind}</span>' if kind else "")
            has_post = any(x.key in posted or x.blog_pick for x in same)
            ncell = f'<a href="{_e(_post_url(same, posted) or _blog_search(_org(j)))}">📝</a>' if has_post else "-"
            loc = (j.location or "").replace(",", "·")
            sub = " · ".join(x for x in (_e(role), _e(loc), kcell) if x)
            login = ' <span style="color:#868e96">(로그인 필요)</span>' if "nurscape.net" in _link(j) else ""
            out.append(f'<tr><td {mid}>{dcell}</td><td>{new}<b><a href="{_e(_link(j))}">{_e(_org(j))}</a></b>{login}<br>'
                       f'<span style="color:#495057">{sub}</span></td><td {mid}>{ncell}</td></tr>')
        out.append("</table><p>&nbsp;</p>")
    out.append("<p>📝 정리글에는 급여·자격요건·전형 절차·근무시간을 공고별로 자세히 정리해 두었습니다.</p>")
    out.append("<p>※ 마감일은 공고 기준이며, 조기 마감될 수 있으니 원문을 꼭 확인하세요.</p><p>&nbsp;</p>")
    out.append(ig_cta_html())
    # 해시태그는 본문에 넣지 않고 발행할 때 태그 칸에만 (사용자 12/6) — SUMMARY_TAGS, 작업실 [태그 복사]
    return "\n".join(out)
