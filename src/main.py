"""탈임상 공고 파이프라인.

  python -m src.main collect          # 수집 + 중복 제거 → data/inbox/날짜.json (GitHub Actions, 무료)
  python -m src.main check [날짜]      # inbox 파일 분류가 다 채워졌는지 검사
  python -m src.main build [날짜]      # 분류된 inbox → 카드뉴스·블로그·작업실 페이지 생성
  python -m src.main run              # collect + Claude API 분류 + build 한 번에 (API 키 있을 때만)
  python -m src.main sample           # 샘플 데이터로 동작 확인
  python -m src.main guide-check 날짜  # 주말 가이드 글(data/guides/날짜.json) 검사
  python -m src.main guide-build 날짜  # 가이드 글 → docs/guides/날짜/ (블로그·카드뉴스)
  python -m src.main guide-ready 날짜 "메모"  # 독자 입장 검토 완료 기록 (build 하면 지워짐)

분류는 두 가지 방법 중 하나로 합니다.
  A) 예약된 Claude Code 세션이 inbox 파일을 직접 읽고 분류 필드를 채움 (구독 사용, 추가 비용 없음)
  B) ANTHROPIC_API_KEY 가 있으면 run 명령이 Claude API로 분류 (API 요금 발생)
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .models import CATEGORIES, SUBCATEGORIES, Job
from .render import ig_posts
from .site import build_day, build_index
from .sources import alio, saramin

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
INBOX = DATA / "inbox"
DOCS = ROOT / "docs"
SEEN_FILE = DATA / "seen.json"
KST = timezone(timedelta(hours=9))


def today_kst() -> str:
    return datetime.now(KST).date().isoformat()


def publish_day() -> str:
    """글이 나갈 날. 저녁(15시 이후)에 수집·작성하면 다음 날 아침 발행용이므로 내일 날짜."""
    now = datetime.now(KST)
    return (now.date() + timedelta(days=1 if now.hour >= 15 else 0)).isoformat()


def load_seen() -> dict[str, str]:
    try:
        return json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_seen(seen: dict[str, str], today: str) -> None:
    cutoff = (datetime.fromisoformat(today) - timedelta(days=90)).date().isoformat()
    seen = {k: v for k, v in seen.items() if v >= cutoff}
    DATA.mkdir(exist_ok=True)
    SEEN_FILE.write_text(json.dumps(seen, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


POSTED_FILE = DATA / "posted.json"
CAPITAL = ("서울", "경기", "인천")


def load_posted() -> dict[str, str]:
    try:
        return json.loads(POSTED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def mark_posted(jobs: list[Job], day: str) -> None:
    posted = load_posted()
    for j in jobs:
        posted.setdefault(j.key, day)
    POSTED_FILE.write_text(json.dumps(posted, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


# 헤드헌팅(서치펌) 공고: 실제 채용 회사가 가려져 있어 글·총정리 모두 제외 (사용자 요청 12/3)
HEADHUNT = re.compile(r"주요사업\s*[^|]{0,15}헤드헌팅|업종\s*[^|]{0,15}(헤드헌팅|서치펌)|\[의뢰사\]|전문\s*컨설턴트|헤드헌팅\s*(회사|업체|진행)|서치펌|써치펌")


def is_headhunt(j: Job) -> bool:
    ex = j.extra or {}
    if ex.get("headhunt"):
        return True
    return bool(HEADHUNT.search(" ".join(str(ex.get(k) or "") for k in ("origin_text", "site_text", "list_text"))))


# 약관상 자동 수집·정보 재사용을 금지한 민간 사이트 (사용자 12/17 확인 후 결정).
# 이 사이트 주소로 링크된 공고는 원문(기관 홈페이지 등)이나 다른 채용 사이트 판을 찾아 url 을 바꿔야 글·총정리에 들어간다.
DISCOVERY_ONLY = ("nurscape.net", "incruit.com", "nursevillage.com", "cafe.naver.com")


def nurscape_only(j: Job) -> bool:
    """찾기 용도로만 쓰는 사이트(너스케입·인크루트·널스빌리지·네이버 카페)에만 링크된 공고."""
    # 잡알리오·고용24 등 공공 출처 공고는 링크가 인크루트여도 그대로 둔다
    return j.source in ("nurscape", "incruit", "nursevillage", "navercafe") and any(d in (j.url or "") for d in DISCOVERY_ONLY)


def closed_keys() -> set[str]:
    """매일 확인(src/verify.py)에서 마감·삭제로 확인된 공고 키 (data/closed.json)."""
    try:
        return set(json.loads((DATA / "closed.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def open_targets(day: str, today_targets: list[Job]) -> list[Job]:
    """오늘 기준 마감 전인 탈임상 공고 전체 (지난 날짜 파일 + 오늘)."""
    out, keys = [], set()
    closed = closed_keys()
    stale = (date.fromisoformat(day) - timedelta(days=14)).isoformat()
    for got, j in [(day, j) for j in today_targets] + [(f.stem, j) for f in sorted((DATA / "jobs").glob("*.json"), reverse=True) for j in read_jobs(f)]:
        # 너스케입 전용 공고는 마감 확인이 안 되므로(로그인) 수집 14일 뒤 총정리에서 뺀다 (사용자 12/29: 세계로·광진구 조기마감)
        if j.source == "nurscape" and nurscape_only(j) and got < stale and j.key not in keys:
            continue
        # 찾기 용도 사이트 공고도 총정리엔 주소만 넣는다 (사용자 12/17: 원문 못 찾으면 기관·직무·마감 + 링크만)
        if not j.is_target or j.key in keys or j.key in closed or (j.deadline and j.deadline < day) or is_headhunt(j) \
                or "nursevillage.com" in (j.url or ""):   # 요약 사이트 주소는 링크로도 쓰지 않음
            continue
        # 원문 못 찾은 공고는 괜찮은 것(extra.roundup·shortlist)만 — 개수 채우기가 목표가 아님 (사용자 12/18)
        if nurscape_only(j) and not (j.extra.get("roundup") or j.extra.get("shortlist")):
            continue
        keys.add(j.key)
        out.append(j)
    return dedupe_jobs(out)


ROLE_WORDS = ("보험심사", "심사", "보건관리", "산업간호", "CRC", "CRA", "연구", "감염관리", "환자안전", "QPS", "교육전담",
              "보건교사", "보건", "예방접종", "결핵", "방문", "모자보건", "치매", "간호")
SOURCE_RANK = {"alio": 0, "gojobs": 0, "sen": 0, "goe": 0, "site": 0, "manual": 0, "kaohn": 1, "work24": 2, "incruit": 2, "navercafe": 2, "nursevillage": 3, "nurscape": 3, "cro": 1}


def _core_org(o: str) -> str:
    o = re.sub(r"\(.*?\)|㈜|주식회사|의료법인|재단법인|학교법인|사단법인|\s", "", o or "")
    return re.sub(r"(병원|의원|보건소)$", r"\1", o)


def _toks(t: str) -> set:
    return {w for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", t or "") if w not in ("채용", "공고", "모집", "간호사", "2026", "2027", "년도")}


def _same_posting(a: Job, b: Job) -> bool:
    oa, ob = _core_org(a.org), _core_org(b.org)
    same_title = re.sub(r"\W|\[?끌올\]?|D-\d+", "", a.title or "") == re.sub(r"\W|\[?끌올\]?|D-\d+", "", b.title or "")
    if same_title and oa and (oa in ob or ob in oa):
        return True   # 같은 공고를 다시 올린 것(마감일만 바뀜)
    from urllib.parse import urlparse
    host = lambda j: urlparse(j.url or "").netloc.replace("www.", "")
    same_src = a.source == b.source and a.source != "nursevillage"
    if same_src and (a.source != "work24" or host(a) == host(b) or not all((j.url or "").startswith("http") for j in (a, b))):
        return False  # 같은 출처·같은 게시처의 다른 공고 번호 = 다른 공고 (예: 대전·세종 따로 뽑는 공고)
    if (a.deadline or "") != (b.deadline or ""):
        return False
    org_ok = bool(oa and ob and (oa in ob or ob in oa))
    ta, tb = _toks(a.title), _toks(b.title)
    title_ok = bool(ta and tb) and len(ta & tb) / max(1, min(len(ta), len(tb))) >= 0.6
    ra = next((w for w in ROLE_WORDS if w in f"{a.job_role}{a.title}"), "")
    rb = next((w for w in ROLE_WORDS if w in f"{b.job_role}{b.title}"), "")
    if same_src:   # 고용24 안에서 게시처만 다른 경우(클린아이·커리어 등): 기관·제목이 둘 다 맞을 때만 같은 공고 (사용자 12/12)
        return org_ok and title_ok
    return (org_ok and ra == rb) or (title_ok and (org_ok or ra == rb))


def dedupe_jobs(jobs: list[Job]) -> list[Job]:
    """같은 공고가 여러 출처·여러 날에 수집된 것을 하나로 (블로그 글로 쓴 것 → 공식 출처 → 원문 링크 있는 것 우선)."""
    posted = load_posted()
    rank = lambda j: (0 if (j.blog_pick or j.key in posted) else 1, SOURCE_RANK.get(j.source, 2),
                      1 if any(d in (j.url or "") for d in DISCOVERY_ONLY) else 0, "~" if not j.deadline else "".join(chr(200 - ord(c)) for c in j.deadline))
    out: list[Job] = []
    for j in sorted(jobs, key=rank):
        if any(_same_posting(j, k) for k in out):
            continue
        out.append(j)
    order = {id(j): i for i, j in enumerate(jobs)}
    return sorted(out, key=lambda j: order[id(j)])


def _url_key(u: str) -> str:
    u = (u or "").strip().rstrip("/")
    if not u.startswith("http") or u.endswith(("/list", "/redrecruit", "reMenuAction.do")):
        return ""   # 목록·게시판 첫 화면 주소는 공고를 가리지 못함
    return re.sub(r"^https?://(www\.)?", "", u)


def posted_before(day: str) -> list[Job]:
    """day 전에 블로그 글로 올린 공고들 (같은 공고를 다른 출처로 또 올리는 것 방지, 사용자 12/24)."""
    posted, out = load_posted(), []
    for f in sorted((DATA / "jobs").glob("*.json")):
        if f.stem >= day:
            continue
        out += [j for j in read_jobs(f) if j.blog_pick and j.key in posted]
    return out


def already_posted(j: Job, prev: list[Job]) -> Job | None:
    """이미 글로 쓴 같은 공고인지 (다른 출처·다른 날 수집). 같은 기관의 다른 공고(다른 팀·다른 학교)를 막지 않게 엄격하게."""
    uk = _url_key(j.url)
    tnorm = lambda t: re.sub(r"\W|\[?끌올\]?|\[?간호사 ?채용\]?|채용|공고|모집|D-\d+", "", t or "")
    for k in prev:
        if k.key == j.key:
            return k
        oa, ob = _core_org(j.org), _core_org(k.org)
        if not (oa and ob and (oa in ob or ob in oa)):
            continue
        if (uk and uk == _url_key(k.url)) or tnorm(j.title) == tnorm(k.title):
            return k
        if not j.deadline or j.deadline != k.deadline:
            continue   # 상시 공고는 주소·제목이 같을 때만 같은 공고로 봄
        da, db = re.sub(r"\W", "", j.department or ""), re.sub(r"\W", "", k.department or "")
        if da and db and not (da in db or db in da):
            continue
        emp = lambda x: "정규" if "정규직" in (x.title or "") else ("임시" if re.search(r"휴직|대체|계약직|기간제", x.title or "") else "")
        if emp(j) and emp(k) and emp(j) != emp(k):
            continue   # 같은 부서라도 정규직 공고와 휴직대체 공고는 다른 공고 (서울적십자 보험심사실)
        ta, tb = _toks(j.title), _toks(k.title)
        if bool(ta and tb) and len(ta & tb) / max(1, min(len(ta), len(tb))) >= 0.6 or (da and db and (j.job_role or "") == (k.job_role or "")):
            return k
    return None


def backlog(day: str, include_discovery: bool = False) -> list[Job]:
    """아직 블로그에 안 올린, 마감 전(내일 이후) 탈임상 공고. 수도권 → 마감 빠른 순.
    include_discovery=True 면 원문 링크를 아직 못 찾은 너스케입·인크루트 등 찾기 용도 공고도 포함 (후보 비교용, 12/29)."""
    posted, seen_keys, out = load_posted(), set(), []
    prev = None
    closed = closed_keys()   # 마감일이 없거나 남아 있어도 실제로 닫힌 공고(상시채용 등)는 후보·대기열에서 뺌
    files = sorted((DATA / "jobs").glob("*.json"), reverse=True)
    for f in files:
        for j in read_jobs(f):
            if not j.is_target or j.key in posted or j.key in seen_keys or j.key in closed or is_headhunt(j) or (nurscape_only(j) and not include_discovery):
                continue
            if j.deadline and j.deadline <= day:
                continue
            if prev is None:
                prev = posted_before(day)
            if already_posted(j, prev):
                continue   # 다른 출처로 이미 글을 쓴 같은 공고
            seen_keys.add(j.key)
            out.append(j)
    out.sort(key=lambda j: (not any(c in (j.location or "") for c in CAPITAL), j.deadline or "9999"))
    return out


def read_jobs(path: Path) -> list[Job]:
    return [Job.from_dict(d) for d in json.loads(path.read_text(encoding="utf-8"))]


def write_jobs(path: Path, jobs: list[Job]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([j.to_dict() for j in jobs], ensure_ascii=False, indent=1), encoding="utf-8")


def collect() -> Path | None:
    # 저녁 수집이면 '오늘' = 발행일(내일). 오늘 마감 공고는 발행 시점엔 이미 끝났으므로 걸러짐
    today = publish_day()
    # GitHub 예약 실행이 밤늦게·새벽에 밀려 돌면 이미 글을 만든 날짜로 잡힘 → 아직 안 만든 다음 발행일로 넘김
    while (DATA / "jobs" / f"{today}.json").exists():
        today = (date.fromisoformat(today) + timedelta(days=1)).isoformat()
    seen = load_seen()
    jobs: list[Job] = []
    from .sources import edu, gojobs, incruit, kaohn, nurscape, work24
    for name, fn in (("alio", alio.fetch), ("saramin", saramin.fetch), ("edu", edu.fetch), ("gojobs", gojobs.fetch), ("work24", work24.fetch),
                     ("incruit", incruit.fetch), ("kaohn", kaohn.fetch), ("nurscape", nurscape.fetch)):
        # 네이버 카페(cracrc)·널스빌리지는 약관·robots.txt가 자동 수집을 금지해 12/17부터 수집하지 않음
        try:
            jobs += fn()
        except Exception as e:  # 한 출처가 실패해도 나머지는 계속
            print(f"[{name}] 수집 실패: {e}")
    # 같은 카페 글을 널스빌리지가 옮겨 실은 경우 카페 원문(navercafe)만 남김
    cafe_ids = {j.source_id for j in jobs if j.source == "navercafe"}
    seen_cafe = {k.split(":", 1)[1] for k in seen if k.startswith("navercafe:")} if isinstance(seen, (set, dict)) else set()
    def _nv_cafe_id(j):
        m = re.search(r"cafes/15621235/articles/(\d+)|cafe\.naver\.com/cracrc/(\d+)", f"{j.url} {(j.extra or {}).get('source_url') or ''}")
        return (m.group(1) or m.group(2)) if m else None
    jobs = [j for j in jobs if not (j.source == "nursevillage" and _nv_cafe_id(j) in (cafe_ids | seen_cafe))]
    # 반대로, 널스빌리지가 예전에 옮겨 실어 이미 수집한 카페 글은 카페 쪽을 건너뜀 (12/6: 12/2에 올린 글이 카페판으로 다시 뽑힘)
    nv_had = set()
    for f in list((ROOT / "data" / "jobs").glob("*.json")) + list((ROOT / "data" / "inbox").glob("*.json")):
        try:
            for d in json.loads(f.read_text(encoding="utf-8")):
                if d.get("source") == "nursevillage":
                    cid = _nv_cafe_id(Job(**{k: v for k, v in d.items() if k in Job.__dataclass_fields__}))
                    if cid:
                        nv_had.add(cid)
        except Exception:  # noqa: BLE001
            pass
    jobs = [j for j in jobs if not (j.source == "navercafe" and j.source_id in nv_had)]

    uniq: dict[str, Job] = {}
    titles = set()
    for j in jobs:
        sig = (re.sub(r"\(주\)|㈜|주식회사|\(학\)|\(의\)|[\W_]", "", j.org), re.sub(r"[\W_]", "", j.title))
        if j.key in seen or j.key in uniq or sig in titles:
            continue
        if j.deadline and j.deadline < today:
            continue
        uniq[j.key] = j
        titles.add(sig)
    new_jobs = list(uniq.values())
    print(f"새 공고 {len(new_jobs)}건 (전체 수집 {len(jobs)}건)")

    # 기관 채용 사이트에서 상세(보수·근무조건) 읽기 + 잡알리오에 없는 간호 공고 찾기
    try:
        from .sources import sites
        extra_jobs = sites.enrich(new_jobs, discover=True, seen=set(seen))
        extra_jobs = [j for j in extra_jobs if not (j.deadline and j.deadline < today)]
        new_jobs += extra_jobs
        print(f"채용 사이트에서 추가 발견 {len(extra_jobs)}건")
    except Exception as e:  # 사이트 읽기 실패해도 수집은 계속
        print(f"[sites] 전체 실패: {e}")
    # 병원·공공의료기관 자체 채용 사이트를 매일 직접 훑기 (모음 사이트 대신 원 게시처, 12/18 추가)
    try:
        from .sources import hospitals
        hosp_jobs = hospitals.fetch(seen=set(seen), known_titles=[j.title for j in new_jobs], today=today)
        new_jobs += hosp_jobs
        print(f"병원 채용 사이트에서 {len(hosp_jobs)}건")
    except Exception as e:  # noqa: BLE001
        print(f"[hospitals] 전체 실패: {e}")
    # CRO·제약사 공식 채용 페이지(Workday)에서 한국 근무 임상 직무 (카페 대신 원 게시처, 12/21 추가)
    try:
        from .sources import cro
        cro_jobs = cro.fetch(seen=set(seen))
        new_jobs += cro_jobs
        print(f"CRO 채용 페이지에서 {len(cro_jobs)}건")
    except Exception as e:  # noqa: BLE001
        print(f"[cro] 전체 실패: {e}")

    for j in new_jobs:
        seen[j.key] = today
    save_seen(seen, today)
    if not new_jobs:
        return None
    path = INBOX / f"{today}.json"
    if path.exists():  # 같은 날 두 번 실행되면 합치기
        new_jobs = read_jobs(path) + new_jobs
    write_jobs(path, new_jobs)
    print(f"저장: {path}")
    return path


def _missing(j: Job) -> list[str]:
    """블로그 글로 고른 공고에서, 원문에는 있는데 비워둔 칸을 찾음 (빼먹기 방지)."""
    import re as _re
    e = j.extra or {}
    src = " ".join(str(x or "") for x in (j.raw_text, e.get("site_text"), e.get("origin_text"), e.get("attach_text"),
                                          e.get("list_text"), e.get("site_ocr")))
    rules = [
        ("employment_type", None, "고용형태"),
        ("work_hours", r"근무\s*시간|\d{1,2}:\d{2}\s*~|주\s*\d\s*일|주\s*\d{2}\s*시간|상근", "근무시간"),
        ("duties", r"직무\s*내용|담당\s*업무|주요\s*업무|업무\s*내용|직무수행|직무\s*정의", "직무내용"),
        ("contract_period", r"계약\s*기간|근로계약기간|채용\s*기간|근무\s*기간|임용\s*기간", "계약기간"),
        ("salary_detail", r"급여|임금|보수|연봉|월급|기본급|시급|일급", "급여"),
    ]
    out = []
    for field, pat, name in rules:
        if getattr(j, field):
            continue
        if pat is None or _re.search(pat, src):
            out.append(name)
    return out


def check(path: Path, strict: bool = True) -> list[str]:
    errors = []
    prev = posted_before(path.stem) if re.match(r"\d{4}-\d{2}-\d{2}$", path.stem) else []
    for i, j in enumerate(read_jobs(path)):
        if j.blog_pick and j.is_target and (k := already_posted(j, prev)):
            errors.append(f"#{i} 이미 블로그에 올린 공고와 같음({k.title[:40]} / {k.key}) — blog_pick 빼기 (마감 연장·재공고라도 새 글 대신 총정리로): {j.title}")
        if strict and j.blog_pick and j.is_target:
            miss = _missing(j)
            if miss:
                errors.append(f"#{i} 원문에 있는데 비어 있음({', '.join(miss)}): {j.title} — 원문 확인 후 채우고, 정말 없으면 해당 칸에 '공고문 확인 필요' 등 사실대로 적기 (널스빌리지·사람인 같은 출처 메모는 금지)")
        if strict and j.blog_pick and j.is_target and nurscape_only(j) and not j.extra.get("link_ok"):   # link_ok: 사용자가 그 사이트 링크로 올려도 된다고 한 공고 (12/29)
            errors.append(f"#{i} 너스케입·인크루트 등 찾기 용도 사이트 공고는 병원·기관 원문(또는 다른 채용 사이트 판)을 찾아 url·내용을 바꿔야 글로 쓸 수 있음: {j.title}")
        if j.blog_pick and j.is_target:
            # 글에 나가는 칸에 출처·작업 메모가 남지 않게 (사용자 12/6: '원문(널스빌리지 요약)에 없음' 등)
            for f in ("salary", "salary_detail", "work_hours", "contract_period", "employment_type", "benefits", "qualifications",
                      "preferred", "duties", "process", "headcount", "education", "address", "intro", "summary", "ig_tip"):
                v = getattr(j, f, None)
                for s in (v if isinstance(v, list) else [v]):
                    if isinstance(s, str) and re.search(r"원문에|원문\(|널스빌리지|널스잡|고용24|인크루트\s*(표기|기업|기준)|사람인\s*표기|요약\s*기준|캡처\s*필요|미확인|확인\s*못", s):
                        errors.append(f"#{i} 글 칸({f})에 출처·작업 메모: '{s[:40]}' — 독자용 표현으로 (예: 공고에 금액 기재 없음): {j.title}")
        if j.is_target is None:
            errors.append(f"#{i} 미분류: {j.title}")
        elif j.is_target and j.category not in CATEGORIES:
            errors.append(f"#{i} 잘못된 category '{j.category}': {j.title}")
        elif j.is_target and j.subcategory not in SUBCATEGORIES:
            errors.append(f"#{i} subcategory 비어있거나 잘못됨 '{j.subcategory}' ({'/'.join(SUBCATEGORIES)} 중 하나): {j.title}")
        elif j.is_target and SUBCATEGORIES[j.subcategory][0] != j.category:
            errors.append(f"#{i} category '{j.category}' ≠ subcategory '{j.subcategory}'의 분류 '{SUBCATEGORIES[j.subcategory][0]}': {j.title}")
        elif j.is_target and not (j.summary and j.job_role):
            errors.append(f"#{i} summary/job_role 비어있음: {j.title}")
        elif j.blog_pick and not (j.is_target and (j.qualifications or j.requirements) and (j.ig_tip or j.blog_comment) and j.intro):
            errors.append(f"#{i} 블로그 글 필드(qualifications/ig_tip/intro) 비어있음: {j.title}")
    return errors


def build(path: Path, day: str, archive: bool = True) -> None:
    errors = check(path, strict=archive)   # 다시 만들 때(archive=False)는 빈칸 검사 생략
    if errors:
        sys.exit("분류가 덜 끝났습니다:\n" + "\n".join(errors[:20]))
    jobs = read_jobs(path)
    targets = [j for j in jobs if j.is_target]   # 찾기 용도 사이트 공고는 글로는 못 고르고(check) 총정리엔 주소만
    order = list(CATEGORIES)
    targets.sort(key=lambda j: (order.index(j.category), j.deadline or "9999"))
    print(f"탈임상 {len(targets)}건 / 전체 {len(jobs)}건: "
          + ", ".join(f"{c} {sum(j.category == c for j in targets)}" for c in order))

    from datetime import date
    d = date.fromisoformat(day)
    if targets:
        out = DOCS / day
        from .blog import picks
        # 인스타·썸네일의 D-day는 올리는 날(오늘) 기준 — 지난 날짜 페이지를 다시 만들 때도
        post_day = max(d, date.fromisoformat(today_kst()))
        cards = ig_posts(picks(targets), post_day, out)
        build_day(targets, d, DOCS, cards, all_open=open_targets(day, targets), post_day=post_day,
                  excluded=[j for j in jobs if not j.is_target])
        print(f"완료: docs/{day}/index.html (인스타 {len(cards)}개)")
    else:
        print("오늘은 탈임상 공고가 없어 페이지를 만들지 않습니다.")
    build_index(DOCS)
    if archive:
        mark_posted([j for j in targets if j.blog_pick], day)
        # 분류에 쓴 공고 이미지는 정리 (저장소 용량 관리)
        import shutil
        for j in jobs:
            shutil.rmtree(DATA / "assets" / f"{j.source}-{j.source_id}".replace(":", "-"), ignore_errors=True)
        dest = DATA / "jobs" / f"{day}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        path.replace(dest)


def main() -> None:
    global DOCS
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    day = sys.argv[2] if len(sys.argv) > 2 else publish_day()
    inbox_file = INBOX / f"{day}.json"

    if cmd == "collect":
        collect()
    elif cmd == "check":
        errs = check(inbox_file)
        print("\n".join(errs) if errs else "OK: 모든 공고 분류 완료")
        sys.exit(1 if errs else 0)
    elif cmd == "build":
        build(inbox_file, day)
    elif cmd == "run":
        from .classify import classify
        path = collect()
        if not path:
            build_index(DOCS)
            return
        jobs = classify(read_jobs(path))
        write_jobs(path, jobs)
        if check(path):
            print("일부 공고 분류 실패 → inbox에 남겨둠")
            return
        build(path, day)
    elif cmd == "edutest":  # 디버그: 교육청 보건교사 수집 시험 + 경기 게시판 구조 확인
        from .sources import edu
        for j in edu.fetch():
            print("\n####", j.key, j.org, "|", j.title, "|", j.location, "|", j.start_date, "~", j.deadline, "|", j.employment_type)
            print("   ", {k: j.extra.get(k) for k in ("address", "recrutNope", "work_hours", "pay_type", "detail_url")})
            print("    본문:", (j.extra.get("site_text") or "")[:600])
    elif cmd == "gojobstest":  # 디버그: 나라일터 수집 시험
        from .sources import gojobs
        for j in gojobs.fetch(days=7):
            print("\n####", j.key, "|", j.org, "|", j.title, "|", j.location, "|", j.start_date, "~", j.deadline)
            print("    본문:", (j.extra.get("site_text") or "")[:700])
    elif cmd == "backlog":  # 대기열 보기: python -m src.main backlog [날짜]
        for j in backlog(day):
            print(f"{j.key} | {j.org} | {j.job_role or j.title[:30]} | {j.location} | ~{j.deadline}")
    elif cmd == "candidates":  # 글 고르기 전 후보 전체: 오늘 새 공고 + 이전 공고(모든 출처, 원문 필요 표시)
        posted = load_posted()
        new = [j for j in (read_jobs(inbox_file) if inbox_file.exists() else []) if j.is_target and j.key not in posted
               and not (j.deadline and j.deadline <= day)]
        old = [j for j in backlog(day, include_discovery=True) if j.key not in {x.key for x in new}]
        rows = [("신규", j) for j in new] + [("이전", j) for j in old]
        rows.sort(key=lambda r: (not any(c in (r[1].location or "") for c in CAPITAL), r[1].deadline or "9999"))
        for tag, j in rows:
            marks = " ".join(m for m in (
                "★후보" if j.extra.get("shortlist") else "",
                "❓원문필요(캡처)" if nurscape_only(j) else "",
                "카페" if j.source == "navercafe" else "") if m)
            print(f"[{tag}] {j.key} | {j.org} | {j.job_role or j.title[:30]} | {j.subcategory or ''} | {j.location} | ~{j.deadline} {marks}")
        print(f"총 {len(rows)}건 (신규 {len(new)} / 이전 {len(old)}, 원문필요 {sum(nurscape_only(j) for _, j in rows)})")
    elif cmd == "backlog-add":  # 대기열 공고를 그날 inbox 에 추가: python -m src.main backlog-add 날짜 KEY [KEY...]
        keys = set(sys.argv[3:])
        add = [j for j in backlog(day, include_discovery=True) if j.key in keys]
        for j in add:
            j.blog_pick = True
        cur = read_jobs(inbox_file) if inbox_file.exists() else []
        have = {j.key for j in cur}
        write_jobs(inbox_file, cur + [j for j in add if j.key not in have])
        print(f"{len(add)}건 추가 → {inbox_file} (blog_pick=true, intro·급여 등 블로그 필드를 채울 것)")
    elif cmd == "verify":   # 총정리 공고가 아직 열려 있는지 확인 (Actions)
        from . import verify
        verify.check(day)
    elif cmd in ("review", "linkcheck", "ready"):   # 블로그 임시저장 전 검토
        from . import review
        if cmd == "linkcheck":
            review.linkcheck(day)
        elif cmd == "ready":   # 독자 입장 검토 메모 필수 (사용자 12/28)
            note = " ".join(sys.argv[3:]).strip()
            if len(note) < 10:
                sys.exit("독자 검토 메모가 필요합니다: 렌더된 글을 처음부터 읽고 고친 점(없으면 읽고 확인한 점)을 적으세요.\n"
                         "예: python -m src.main ready 날짜 \"3번 글 intro·TIP 중복 정리, 5번 글 급여 칸 표현 수정\"")
            review.ready(day, note)
        else:
            left = review.issues(day)
            print("\n".join(left) if left else "자동 점검 OK")
            print(f"눈으로 볼 시트: {review.sheet(day)}")
    elif cmd == "manual":  # 사용자가 보낸 캡처 공고 추가: python -m src.main manual 날짜 공고.json
        import hashlib
        items = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
        items = items if isinstance(items, list) else [items]
        new = []
        for it in items:
            it.setdefault("source", "manual")
            it.setdefault("source_id", hashlib.md5((it.get("org", "") + it.get("title", "")).encode()).hexdigest()[:10])
            it.setdefault("url", "")
            it.update(is_target=True, blog_pick=True)
            new.append(Job(**{k: v for k, v in it.items() if k in Job.__dataclass_fields__}))
        done = DATA / "jobs" / f"{day}.json"
        target = inbox_file if (inbox_file.exists() or not done.exists()) else done
        cur = read_jobs(target) if target.exists() else []
        have = {j.key for j in cur}
        write_jobs(target, cur + [j for j in new if j.key not in have])
        print(f"{len(new)}건 추가 → {target}")
        if target == done:  # 이미 만든 날이면 바로 다시 만들기
            build(done, day, archive=False)
            mark_posted(new, day)
    elif cmd == "enrich":  # inbox 공고들의 채용사이트 상세를 다시 읽고, 미수집 공고를 최신 inbox에 추가
        from .sources import sites
        seen = load_seen()
        files = sorted(INBOX.glob("*.json"))
        all_jobs, by_file = [], {}
        for f in files:
            js = [j for j in read_jobs(f) if not (j.deadline and j.deadline < today_kst())]
            by_file[f] = js
            all_jobs += js
        found = sites.enrich(all_jobs, discover=True, seen=set(seen))
        found = [j for j in found if not (j.deadline and j.deadline < today_kst())]
        for j in found:
            seen[j.key] = today_kst()
        if files:
            by_file[files[-1]] += found
        for f, js in by_file.items():
            write_jobs(f, js) if js else f.unlink()
        save_seen(seen, today_kst())
        print(f"상세 읽기 완료: 기존 {len(all_jobs)}건, 새로 찾은 공고 {len(found)}건")
    elif cmd == "attach":  # 블로그 글로 고른 공고(또는 지정한 KEY)의 첨부파일을 읽어 extra.attach_text 에 저장 (Actions 에서 실행)
        from .sources import attach
        path = inbox_file if inbox_file.exists() else DATA / "jobs" / f"{day}.json"
        if not path.exists():
            sys.exit(f"{day} 공고 파일이 없습니다.")
        jobs = read_jobs(path)
        keys = set(sys.argv[3:])
        targets = [j for j in jobs if (j.key in keys if keys else j.blog_pick)]
        targets = [j for j in targets if not j.extra.get("attach_text")]
        print(f"첨부파일 읽을 공고 {len(targets)}건: {path.name}")
        if targets:
            attach.enrich(targets)
            write_jobs(path, jobs)
            ok = sum(1 for j in targets if j.extra.get("attach_text"))
            print(f"완료: {ok}/{len(targets)}건 첨부 내용 추가")
    elif cmd == "sitetest":  # 디버그: python -m src.main sitetest URL [URL...]
        from .sources import sites
        tests = [Job(source="test", source_id=str(i), title="", org="", url=u) for i, u in enumerate(sys.argv[2:])]
        found = sites.enrich(tests, discover=True)
        for j in tests + found[:3]:
            e = j.extra
            print("\n####", j.source, j.title or e.get("page_title"), e.get("detail_url"))
            print("본문:", (e.get("site_text") or "")[:1500])
            print("OCR:", (e.get("site_ocr") or "")[:2500])
            print("이미지:", e.get("site_images"))
    elif cmd == "guide-ready":   # 독자 입장 검토 완료 기록 (사용자 12/28): python -m src.main guide-ready 날짜 "고친 점 메모"
        out = DOCS / "guides" / day
        note = " ".join(sys.argv[3:]).strip()
        if not (out / "guide.json").exists():
            sys.exit(f"{out} 가 없습니다. guide-build 먼저.")
        if len(note) < 10:
            sys.exit("독자 검토 메모가 필요합니다: 렌더된 본문·카드·closing을 처음부터 읽고 고친 점(없으면 읽고 확인한 점)을 적으세요.\n"
                     "예: python -m src.main guide-ready 날짜 \"도입·마무리 중복 삭제, 2단락 조사 수정\"")
        from datetime import datetime, timedelta, timezone
        (out / "ready.json").write_text(json.dumps({"reviewed_at": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="minutes"),
                                                   "notes": note}, ensure_ascii=False, indent=1), encoding="utf-8")
        build_index(DOCS)
        print(f"독자 검토 완료 표시: {out / 'ready.json'}")
    elif cmd in ("guide-check", "guide-build"):
        from . import guide
        gpath = DATA / "guides" / f"{day}.json"
        if not gpath.exists():
            sys.exit(f"{gpath} 가 없습니다.")
        if cmd == "guide-check":
            errs = guide.check(guide.load(gpath))
            print("\n".join(errs) if errs else "OK: 가이드 글 필드 완료")
            sys.exit(1 if errs else 0)
        out = guide.build(gpath, DOCS)
        build_index(DOCS)
        print(f"완료: {out.relative_to(ROOT)}/index.html")
    elif cmd == "sample":
        from .classify import classify
        jobs = classify(read_jobs(ROOT / "tests" / "sample_jobs.json"))
        tmp = ROOT / "output" / "sample.json"
        write_jobs(tmp, jobs)
        DOCS = ROOT / "output" / "docs"
        DOCS.mkdir(parents=True, exist_ok=True)
        build(tmp, day, archive=False)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
