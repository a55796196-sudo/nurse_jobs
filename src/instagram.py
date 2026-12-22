"""인스타그램 게시물 업로드 - Instagram Graph API.

필요한 것 (GitHub Secrets / Variables):
  - IG_USER_ID      : 인스타 비즈니스(프로페셔널) 계정 ID
  - IG_ACCESS_TOKEN : 장기 액세스 토큰 (instagram_content_publish 권한)
        · "IG…"로 시작하는 토큰(인스타 로그인 방식) → graph.instagram.com
        · "EAA…"로 시작하는 토큰(페이스북 로그인 방식) → graph.facebook.com
  - PAGES_BASE_URL  : GitHub Pages 주소 (예: https://아이디.github.io/nurse_jobs)
이미지는 공개 URL이어야 하므로 GitHub Pages에 올라간 이미지를 사용합니다.

올릴 게시물:
  - 매일 피드: docs/YYYY-MM-DD/roundup-*.jpg (진행 중 공고 총정리) + roundup_caption.txt
  - 매일 스토리: docs/YYYY-MM-DD/story-NN.jpg (공고별, 캡션 없음)
  - 주간 가이드: docs/guides/YYYY-MM-DD/card-*.jpg + caption.txt
올린 기록: data/ig_posted.json  (같은 게시물을 두 번 올리지 않음)

사용법:
  python -m src.instagram next [--dry-run]       아직 안 올린 게시물 중 가장 오래된 1개 업로드 (예약 실행용)
  python -m src.instagram YYYY-MM-DD [--dry-run] 그날 게시물 전부 업로드
  python -m src.instagram guides/YYYY-MM-DD      가이드 카드뉴스 업로드
  python -m src.instagram status                 대기 중인 게시물 목록
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
POSTED = ROOT / "data" / "ig_posted.json"
COOLDOWN = ROOT / "data" / "ig_cooldown.json"   # 인스타 행동 차단 시 쉬는 기간
FEED_COOLDOWN = ROOT / "data" / "ig_feed_cooldown.json"   # 피드만 막혔을 때 (스토리는 계속)


class LimitHit(Exception):
    """인스타 앱 호출 한도 응답."""


def _rest(feed: bool, why: str, hours: int = 24) -> None:
    until = (datetime.now(KST) + timedelta(hours=hours)).isoformat(timespec="minutes")
    (FEED_COOLDOWN if feed else COOLDOWN).write_text(json.dumps({"until": until, "why": why}, ensure_ascii=False), encoding="utf-8")
    print(f"인스타 호출 한도로 {'피드' if feed else '전체'} 업로드를 {until}까지 쉽니다" + (" (스토리는 계속)" if feed else ""))


def _resting(path: Path) -> bool:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("until", "") > datetime.now(KST).isoformat()
    except (OSError, ValueError):
        return False
KST = timezone(timedelta(hours=9))
QUIET_START, QUIET_END = 1, 7   # 이 시간(KST)에는 예약 업로드를 하지 않음
# 계정 보호: 하루 상한 (넘으면 다음 날로)
FEED_PER_DAY = 2   # 12/22: 매일 공고 모음 + (가이드 또는 월요일 총정리). 12/5엔 한도 응답 때문에 1개였음 — 한 번 실행에 1개씩, 매시간 실행이라 1시간 이상 간격
STORY_PER_DAY = 8
# 이 말이 응답에 있으면 '행동 차단'으로 보고 완전히 멈춤 (호출 한도 초과 code 4 는 6시간 쉬기)
BLOCK_SIGNS = ('"error_subcode":2207051', '"code":368', "temporarily blocked", "Action Blocked", "spam")
STORY_PER_RUN = 3   # 한 번 실행에 스토리 3장까지 (새 계정 보호)
# 12/15: GitHub 예약 실행이 몇 시간씩 밀려 매시간 실행으로 바꾸고, 올릴 시각은 여기서 정함 (사용자 요청)
STORY_SLOTS = (9, 12, 15, 18, 21)   # 스토리는 이 시각(KST)마다 한 묶음씩 (같은 구간에 이미 올렸으면 다음 구간까지 기다림)
FEED_FROM_HOUR = 9                  # 피드는 9시 이후
MAX_AGE_DAYS = 2   # 이보다 오래된 날짜의 게시물은 예약 업로드에서 건너뜀 (D-day가 안 맞음)


def today_kst() -> date:
    return datetime.now(KST).date()


def _graph() -> str:
    tok = os.environ.get("IG_ACCESS_TOKEN", "")
    host = os.environ.get("IG_GRAPH_HOST") or ("graph.instagram.com" if tok.startswith("IG") else "graph.facebook.com")
    return f"https://{host}/{os.environ.get('IG_GRAPH_VERSION', 'v23.0')}"


ROUNDUP_WEEKDAY = 0   # 총정리 피드 올리는 요일 (0=월 … 4=금) — ROUNDUP_DAILY 가 True면 무시
ROUNDUP_DAILY = False  # 12/5 사용자 요청으로 다시 주 1회(월요일). 매일로 돌리려면 True
JOB_FEED = False  # (12/5~12/21) 총정리·가이드 없는 날 공고 1개 카드뉴스 → 12/22부터 PICKS_FEED 로 바꿈
PICKS_FEED = True  # 매일 '오늘 블로그에 올라간 공고 모음' 카드뉴스 (표지 + 공고별 표지 카드), 마지막 공고 글 발행 뒤 (사용자 12/22)
AFTER_BLOG_MIN = 5  # 블로그 예약 시각에서 이만큼 지난 뒤 올림


# ---------- 게시물 목록 ----------
def _roundup_post(day: str) -> list[dict]:
    d = DOCS / day
    rc = sorted(d.glob("roundup-*.jpg"), key=lambda p: int(p.stem.split("-")[1]))
    if not rc:
        return []
    cap = (d / "roundup_caption.txt").read_text(encoding="utf-8") if (d / "roundup_caption.txt").exists() else ""
    return [{"id": f"{day}/roundup", "images": rc, "caption": cap}]


def _day_posts(day: str) -> list[dict]:
    """매일: 피드 = 진행 중 공고 총정리 카드(roundup-*.jpg) 1개, 스토리 = 내일 마감 알림 remind-NN.jpg(먼저) + 공고별 story-NN.jpg."""
    d = DOCS / day
    out = []
    # 내일 마감 알림 → 새 공고 순 (사용자 12/10: 공고 많은 날 알림이 한도에 밀려 안 올라가던 문제)
    for p in sorted(d.glob("remind-*.jpg")) + sorted(d.glob("story-*.jpg")):
        out.append({"id": f"{day}/{p.stem}", "images": [p], "caption": "", "story": True})
    rc = sorted(d.glob("roundup-*.jpg"), key=lambda p: int(p.stem.split("-")[1]))
    # 총정리 피드: 지금은 매일(ROUNDUP_DAILY). 끄면 주 1회(월요일). 스토리는 매일
    from datetime import date as _date
    try:   # 요일을 놓친 주는 data/ig_roundup_extra.json 에 날짜를 넣어 그날 올림
        extra = set(json.loads((DOCS.parent / "data" / "ig_roundup_extra.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        extra = set()
    if rc and (ROUNDUP_DAILY or _date.fromisoformat(day).weekday() == ROUNDUP_WEEKDAY or day in extra):
        cap = (d / "roundup_caption.txt").read_text(encoding="utf-8") if (d / "roundup_caption.txt").exists() else ""
        out.append({"id": f"{day}/roundup", "images": rc, "caption": cap})
    return out


METRO = ("서울", "경기", "인천")


def _job_feed(day: str) -> list[dict]:
    """그날 고른 공고 중 1개를 피드용 카드뉴스로: ⓪ 공공기관 → ① 보건관리자·보험심사·임상연구·보건교사 → 수도권 → 마감 가까운 순."""
    d = DOCS / day
    try:
        from src.blog import picks
        from src.models import Job
        from src.site import ig_caption
        jobs = picks([Job.from_dict(x) for x in json.loads((d / "jobs.json").read_text(encoding="utf-8"))])
    except (OSError, ValueError):
        return []
    cands = []
    for n, j in enumerate(jobs, start=1):
        imgs = sorted(d.glob(f"ig-{n:02d}-*.jpg"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
        if not imgs or (j.deadline and j.deadline <= day):   # 오늘 마감은 피드로 올리지 않음
            continue
        sub = j.subcategory or ""
        rank = 0 if sub == "공공기관" else 1 if sub in ("보건관리자", "보험심사", "임상연구", "보건교사") else 2
        metro = 0 if any(m in (j.location or "") for m in METRO) else 1
        cands.append(((rank, metro, j.deadline or "9999"), n, j, imgs))
    if not cands:
        return []
    _, n, j, imgs = min(cands, key=lambda c: c[0])
    return [{"id": f"{day}/feed-{n:02d}", "images": imgs[:10], "caption": ig_caption(j, date.fromisoformat(day))}]


def _day_picks(day: str) -> list:
    try:
        from src.blog import picks
        from src.models import Job
        return picks([Job.from_dict(x) for x in json.loads((DOCS / day / "jobs.json").read_text(encoding="utf-8"))])
    except (OSError, ValueError):
        return []


def _guide_category(day: str) -> str:
    try:
        return json.loads((DOCS / "guides" / day / "guide.json").read_text(encoding="utf-8")).get("category") or ""
    except (OSError, ValueError):
        return ""


def _after(day: str, hour: int) -> bool:
    """그날 블로그 예약 시각(hour시) + AFTER_BLOG_MIN분이 지났는지."""
    when = datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=KST) + timedelta(minutes=AFTER_BLOG_MIN)
    return datetime.now(KST) >= when


def _picks_feed(day: str) -> list[dict]:
    """오늘 블로그에 올라간 공고 모음: 표지(picks-cover.jpg) + 공고별 표지 카드(ig-NN-1.jpg), 최대 10장.
    마지막 공고 글 예약 시각 뒤에만 (블로그 글이 다 올라간 다음, 사용자 12/22)."""
    from src.schedule import job_hours
    d = DOCS / day
    cover = d / "picks-cover.jpg"
    jobs = _day_picks(day)
    if not cover.exists() or not jobs:
        return []
    hours = job_hours(len(jobs), _guide_category(day))
    if hours and not _after(day, max(hours)):
        return []
    imgs = [cover] + [d / f"ig-{n:02d}-1.jpg" for n in range(1, len(jobs) + 1) if (d / f"ig-{n:02d}-1.jpg").exists()]
    cap = (d / "picks_caption.txt").read_text(encoding="utf-8") if (d / "picks_caption.txt").exists() else ""
    return [{"id": f"{day}/picks", "images": imgs[:10], "caption": cap}]


def _guide_posts(day: str) -> list[dict]:
    d = DOCS / "guides" / day
    imgs = sorted(d.glob("card-*.jpg"))
    if not imgs:
        return []
    try:   # '이번 주 지원금'처럼 블로그에서 정보 공유만 하는 글은 인스타에 올리지 않음 (사용자 12/18)
        from .guide import is_quiet
        if is_quiet(json.loads((d / "guide.json").read_text(encoding="utf-8"))):
            return []
    except (OSError, ValueError):
        pass
    cap = (d / "caption.txt").read_text(encoding="utf-8") if (d / "caption.txt").exists() else ""
    return [{"id": f"guides/{day}", "images": imgs, "caption": cap}]


def posts_for(target: str) -> list[dict]:
    if target.startswith("guides/"):
        return _guide_posts(target.split("/", 1)[1])
    if target.endswith("/picks"):   # 그날 공고 모음 (수동 업로드: 시각 조건 무시)
        day = target.split("/", 1)[0]
        d = DOCS / day
        n = len(_day_picks(day))
        imgs = [d / "picks-cover.jpg"] + [d / f"ig-{k:02d}-1.jpg" for k in range(1, n + 1) if (d / f"ig-{k:02d}-1.jpg").exists()]
        cap = (d / "picks_caption.txt").read_text(encoding="utf-8") if (d / "picks_caption.txt").exists() else ""
        return [{"id": target, "images": imgs[:10], "caption": cap}] if (d / "picks-cover.jpg").exists() else []
    if target.endswith("/roundup"):   # 요일과 상관없이 그날 총정리만
        return _roundup_post(target.split("/", 1)[0])
    if "/story-" in target or "/remind-" in target:   # 스토리 한 장만 (시험·수동 업로드용)
        return [p for p in _day_posts(target.split("/", 1)[0]) if p["id"] == target]
    return _day_posts(target)


def _posted() -> dict:
    try:
        return json.loads(POSTED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _mark(post_id: str, media_id: str, caption: str = "") -> None:
    data = _posted()
    data[post_id] = {"media_id": media_id, "at": datetime.now(KST).isoformat(timespec="minutes")}
    POSTED.parent.mkdir(parents=True, exist_ok=True)
    POSTED.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    from src.uploadlog import log_instagram   # 사람이 읽는 업로드 기록 (data/upload_log.md)
    log_instagram(post_id, media_id, caption, at=data[post_id]["at"])


def _first_line(caption: str) -> str:
    return next((ln.strip() for ln in caption.splitlines() if ln.strip()), "")


def _posted_guide_titles() -> set[str]:
    try:
        rows = json.loads((ROOT / "data" / "upload_log.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {r.get("title", "") for r in rows if r.get("channel") == "인스타" and "가이드" in r.get("kind", "")} - {""}


def _story_slot_used(now: datetime) -> bool:
    """지금 스토리 구간(STORY_SLOTS)에 이미 스토리를 올렸는지. 마지막 구간(21시 이후)은 남은 걸 매 실행 올림."""
    slots = [s for s in STORY_SLOTS if s <= now.hour]
    if not slots:
        return True   # 첫 구간 전
    if slots[-1] == STORY_SLOTS[-1]:
        return False
    start = now.replace(hour=slots[-1], minute=0, second=0, microsecond=0).isoformat(timespec="minutes")
    return any(("story-" in k or "remind-" in k) and str(v.get("at", "")) >= start for k, v in _posted().items())


def pending() -> list[dict]:
    """아직 안 올린 게시물 (최근 MAX_AGE_DAYS일, 가이드는 올릴 날짜가 된 것만, 마감 지난 공고 제외).
    오늘 것부터 → 어제 남은 것 순서."""
    done = _posted()
    today = today_kst()
    out = []
    for d in range(0, MAX_AGE_DAYS + 1):
        day = (today - timedelta(days=d)).isoformat()
        g = _guide_posts(day) if (DOCS / "guides" / day).is_dir() else []
        if g and d == 0:   # 가이드 피드는 그날 가이드 블로그 글이 올라간 뒤 (사용자 12/22)
            from src.schedule import guide_hour
            if not _after(day, guide_hour(len(_day_picks(day)), _guide_category(day))):
                g = []
        dp = _day_posts(day) if (DOCS / day).is_dir() else []
        if d:   # 지난 날짜 총정리는 늦게 올리지 않음 (12/8 밤에 12/7 총정리가 올라간 문제, 사용자 12/9)
            dp = [p for p in dp if not p["id"].endswith("/roundup")]
        ru = [p for p in dp if p["id"].endswith("/roundup")]
        # 피드: 월요일 총정리 → 가이드 → 나머지 (12/15: 월요일 가이드가 먼저 올라가 총정리가 빠진 문제, 가이드는 다음 날로 밀림)
        out += ru + g + [p for p in dp if p not in ru]
        if JOB_FEED and d == 0 and not g and not any(p["id"].endswith("/roundup") for p in dp) and (DOCS / day).is_dir():
            out += _job_feed(day)   # 총정리·가이드 없는 날만 공고 1개
        if PICKS_FEED and d == 0 and (DOCS / day).is_dir():
            out += _picks_feed(day)
    out = [p for p in out if p["id"] not in done and not p.get("expired")]
    # 날짜만 옮긴 같은 가이드를 다시 올리지 않음 (12/12·12/15 CRC 가이드 중복 게시, 사용자 12/15)
    seen = _posted_guide_titles()
    out = [p for p in out if not (p["id"].startswith("guides/") and _first_line(p.get("caption", "")) in seen)]
    # 밀린 가이드·총정리가 있으면 그날 공고 피드보다 먼저
    return sorted(out, key=lambda p: 1 if ("/feed-" in p["id"] or p["id"].endswith("/picks")) else 0)


# ---------- API ----------
def _post(path: str, **params) -> dict:
    import requests
    params["access_token"] = os.environ["IG_ACCESS_TOKEN"]
    r = requests.post(f"{_graph()}/{path}", data=params, timeout=60)
    # 메타가 알려 주는 한도 사용률(%) 기록 → 요청 수 문제인지 스팸 방지 쪽인지 구분용
    use = {k: v for k, v in r.headers.items() if k.lower() in ("x-app-usage", "x-business-use-case-usage", "x-ad-account-usage")}
    if use:
        print(f"   [한도 사용률] {path.split('/')[-1]}: {use}")
    if r.status_code >= 400:
        if "Application request limit reached" in r.text:
            # '행동이 차단되었습니다' 문구가 같이 와도 계정 상태는 정상(11/30 확인) → 호출한 쪽에서 피드/스토리 따로 쉬게 함
            raise LimitHit(r.text[:300])
        if any(s in r.text for s in BLOCK_SIGNS):
            # 계정 행동 차단·스팸 의심 → 자동으로 다시 시도하지 않고 멈춘 뒤 사람을 부른다
            COOLDOWN.write_text(json.dumps({"until": "9999-12-31", "blocked": True, "at": datetime.now(KST).isoformat(timespec="minutes"),
                                            "why": r.text[:300]}, ensure_ascii=False, indent=1), encoding="utf-8")
            print("⚠️ 인스타가 계정 활동을 제한했습니다. 자동 업로드를 멈춥니다. "
                  "인스타 앱에서 경고를 확인한 뒤 data/ig_cooldown.json 을 지우면 다시 시작합니다.")
            raise SystemExit(1)   # 실패로 끝내 GitHub 알림 메일이 가게 함
        if "request limit" in r.text or '"code":4,' in r.text:
            # 앱 호출 한도 초과/행동 차단 → 6시간 쉬었다가 다시 시도 (한도는 보통 1시간 단위로 풀림)
            until = (datetime.now(KST) + timedelta(hours=6)).isoformat(timespec="minutes")
            COOLDOWN.write_text(json.dumps({"until": until, "why": r.text[:300]}, ensure_ascii=False), encoding="utf-8")
            print(f"인스타가 활동을 제한해 {until}까지 업로드를 쉽니다.")
            raise SystemExit(0)
        if "API access blocked" in r.text or '"code":190' in r.text:
            # 메타 계정·앱이 아직 막혀 있거나 토큰 만료 → 실패로 끝내지 않고 건너뜀 (매일 실패 알림 방지)
            print(f"인스타 API가 아직 막혀 있어 업로드를 건너뜁니다: {r.text[:200]}")
            raise SystemExit(0)
        raise RuntimeError(f"Instagram API 오류 {r.status_code}: {r.text[:500]}")
    return r.json()


def _wait_public(url: str, minutes: int = 15) -> None:
    """GitHub Pages 배포가 끝나 이미지가 공개될 때까지 대기."""
    import requests
    for _ in range(minutes * 6):
        if requests.head(url, timeout=15).status_code == 200:
            return
        time.sleep(10)
    raise RuntimeError(f"이미지가 아직 공개되지 않았습니다: {url}")


def _wait_container(cid: str) -> None:
    import requests
    time.sleep(10)
    for _ in range(30):   # 상태 확인도 API 호출 한도에 들어가므로 15초 간격으로
        r = requests.get(f"{_graph()}/{cid}", params={"fields": "status_code", "access_token": os.environ["IG_ACCESS_TOKEN"]}, timeout=30)
        status = r.json().get("status_code")
        if status == "FINISHED":
            return
        if status == "ERROR":
            raise RuntimeError(f"미디어 처리 실패: {r.text[:300]}")
        time.sleep(15)
    raise RuntimeError(f"미디어 처리 시간 초과: {cid}")


def _published_recently(ig: str, caption: str) -> bool:
    import requests
    if not caption:
        return False
    time.sleep(20)
    try:
        r = requests.get(f"{_graph()}/{ig}/media", params={"fields": "caption,timestamp", "limit": 5,
                                                         "access_token": os.environ["IG_ACCESS_TOKEN"]}, timeout=30).json()
        head = caption.strip()[:40]
        return any((m.get("caption") or "").strip().startswith(head) for m in r.get("data", []))
    except Exception:  # noqa: BLE001
        return False


def publish_one(post: dict, dry: bool = False) -> None:
    base = os.environ.get("PAGES_BASE_URL", "https://example.github.io/nurse_jobs").rstrip("/")
    urls = [f"{base}/{p.relative_to(DOCS).as_posix()}" for p in post["images"]][:10]
    if not post["caption"] and not post.get("story"):
        raise RuntimeError(f"{post['id']} 캡션이 비어 있습니다")
    print(f"▶ {post['id']} ({len(urls)}장)")
    if dry:
        print("\n".join("   " + u for u in urls))
        print("   " + post["caption"].replace("\n", "\n   "))
        return
    ig = os.environ["IG_USER_ID"]
    _wait_public(urls[-1])
    if post.get("story"):
        c = _post(f"{ig}/media", image_url=urls[0], media_type="STORIES")
    elif len(urls) == 1:
        c = _post(f"{ig}/media", image_url=urls[0], caption=post["caption"])
    else:
        children = []
        for k, u in enumerate(urls):   # 장마다 간격을 두고 만들어 짧은 시간에 요청이 몰리지 않게
            if k:
                time.sleep(random.randint(20, 40))
            children.append(_post(f"{ig}/media", image_url=u, is_carousel_item="true")["id"])
        time.sleep(30)
        for cid in children:
            _wait_container(cid)
        c = _post(f"{ig}/media", media_type="CAROUSEL", children=",".join(children), caption=post["caption"])
    _wait_container(c["id"])
    try:
        res = _post(f"{ig}/media_publish", creation_id=c["id"])
    except (SystemExit, LimitHit):
        # 12/1: 한도 오류를 받고도 실제로는 게시된 일이 있음 → 잠시 뒤 최근 게시물에서 같은 캡션을 찾아 확인
        if _published_recently(ig, post.get("caption", "")):
            _mark(post["id"], f"container:{c['id']}", post.get("caption", ""))
            print("   (오류 응답을 받았지만 실제로는 게시됨 → 기록하고 멈춤)")
        # 차단 응답이어도 실제로 올라간 경우가 있어, 기록을 남긴 뒤 멈춘다 (다시 시작할 때 중복 게시 방지)
        import requests
        st = requests.get(f"{_graph()}/{c['id']}", params={"fields": "status_code", "access_token": os.environ["IG_ACCESS_TOKEN"]}, timeout=30).json().get("status_code")
        if st == "PUBLISHED":
            _mark(post["id"], f"container:{c['id']}", post.get("caption", ""))
        raise
    except RuntimeError:
        # 인스타가 '행동이 차단되었습니다' 오류를 주면서도 실제로는 게시하는 경우가 있음 → 컨테이너 상태로 확인
        import requests
        time.sleep(10)
        st = requests.get(f"{_graph()}/{c['id']}", params={"fields": "status_code", "access_token": os.environ["IG_ACCESS_TOKEN"]}, timeout=30).json().get("status_code")
        if st != "PUBLISHED":
            raise
        res = {"id": f"container:{c['id']}"}
        print("   (오류 응답을 받았지만 실제로는 게시됨)")
    _mark(post["id"], str(res.get("id")), post.get("caption", ""))
    print(f"   업로드 완료: media id {res.get('id')}")


def main(argv: list[str]) -> None:
    dry = "--dry-run" in argv
    args = [a for a in argv if not a.startswith("--")]
    target = args[0] if args else "next"

    if target == "status":
        for p in pending():
            print(f"{p['id']} ({len(p['images'])}장)")
        return
    if not dry:
        missing = [k for k in ("IG_USER_ID", "IG_ACCESS_TOKEN", "PAGES_BASE_URL") if not os.environ.get(k)]
        if missing:
            print(f"{', '.join(missing)} 가 설정되지 않아 인스타 업로드를 건너뜁니다.")
            return

    if target == "next":
        # GitHub 예약 실행이 몇 시간씩 늦게 와서 새벽에 올라가는 것 방지 (KST 01~07시는 건너뜀, 다음 실행 때 올림)
        h = datetime.now(KST).hour
        if QUIET_START <= h < QUIET_END and not dry:
            print(f"새벽 시간(KST {h}시)이라 건너뜁니다. 다음 예약 실행 때 올립니다.")
            return
        try:
            cd = json.loads(COOLDOWN.read_text(encoding="utf-8"))
            if cd.get("blocked"):
                print(f"⚠️ {cd.get('at')} 인스타 활동 제한으로 자동 업로드를 멈춘 상태입니다. "
                      "확인 후 data/ig_cooldown.json 을 지우면 다시 시작합니다.")
                return
            if cd.get("until", "") > datetime.now(KST).isoformat():
                print(f"인스타 제한으로 {cd['until']}까지 쉬는 중")
                return
        except (OSError, ValueError):
            pass
        # 계정 보호: 한 번 실행에 피드 최대 1개 + 스토리 최대 STORY_PER_RUN개, 사이사이 무작위 간격
        todo = pending()
        if not todo:
            print("올릴 게시물이 없습니다.")
            return
        stories = [p for p in todo if p.get("story") and p["id"].startswith(today_kst().isoformat())]
        feeds = [p for p in todo if not p.get("story")]
        today_s = today_kst().isoformat()
        done_today = [k for k, v in _posted().items() if str(v.get("at", "")).startswith(today_s)]
        feed_left = FEED_PER_DAY - sum(1 for k in done_today if "story-" not in k and "remind-" not in k)
        story_left = STORY_PER_DAY - sum(1 for k in done_today if "story-" in k or "remind-" in k)
        if _resting(FEED_COOLDOWN) or datetime.now(KST).hour < FEED_FROM_HOUR:
            feeds = []
        if not dry and _story_slot_used(datetime.now(KST)):
            stories = []   # 이번 구간 몫은 이미 올림 → 다음 구간에
        batch = stories[:max(0, min(STORY_PER_RUN, story_left))] + feeds[:min(1, max(0, feed_left))]   # 스토리 먼저
        if not batch:
            print(f"지금 올릴 차례인 게시물 없음 (피드 하루 {FEED_PER_DAY}개·스토리 구간 {STORY_SLOTS}시) — 다음 실행으로")
            return
        for i, p in enumerate(batch):
            if i and not dry:
                time.sleep(random.randint(90, 180))
            try:
                publish_one(p, dry)
            except LimitHit as e:
                if p.get("story"):
                    _rest(False, str(e))
                    return
                _rest(True, str(e))   # 피드만 쉬고 나머지 스토리는 계속
        print(f"남은 피드 {max(0, len(feeds) - 1)}개 / 남은 스토리 {max(0, len(stories) - STORY_PER_RUN)}개")
        return

    posts = posts_for(target)
    if not posts:
        sys.exit(f"{target} 에 올릴 이미지가 없습니다.")
    done = _posted()
    for i, p in enumerate(posts):
        if p["id"] in done and not dry:
            print(f"이미 올림: {p['id']}")
            continue
        publish_one(p, dry)
        if not dry and i < len(posts) - 1:
            time.sleep(random.randint(90, 180))   # 연속 업로드 간격


if __name__ == "__main__":
    main(sys.argv[1:])
