"""업로드 기록 — 인스타·네이버 블로그에 실제로 올라간 글을 한곳에 남긴다.

기록: data/upload_log.json (원본, 중복 확인용) → data/upload_log.md (사람이 읽는 표, 최신순)
- 인스타: src/instagram.py 가 게시할 때마다 add() 호출 + sync 때 data/ig_posted.json 에서 빠진 것 보충
- 블로그: 네이버 블로그 RSS 에서 새로 발행된 글을 읽어 추가 (예약 발행도 실제로 올라간 뒤에 잡힘)

    python -m src.uploadlog sync     인스타 기록 보충 + 블로그 RSS 확인 후 md 갱신
"""
from __future__ import annotations

import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_JSON = ROOT / "data" / "upload_log.json"
LOG_MD = ROOT / "data" / "upload_log.md"
DOCS = ROOT / "docs"
KST = timezone(timedelta(hours=9))
BLOG_ID = os.environ.get("NAVER_BLOG_ID", "live_in_fact")


def _load() -> list[dict]:
    try:
        return json.loads(LOG_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save(rows: list[dict]) -> None:
    rows.sort(key=lambda r: r["at"], reverse=True)
    LOG_JSON.parent.mkdir(parents=True, exist_ok=True)
    LOG_JSON.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = ["# 업로드 기록", "",
             "인스타·네이버 블로그에 실제로 올라간 글 (최신순, 자동 기록). 원본: `data/upload_log.json`", "",
             "| 올라간 시각 (KST) | 채널 | 종류 | 내용 | 링크 |", "|---|---|---|---|---|"]
    for r in rows:
        title = str(r.get("title", "")).replace("|", "／").replace("\n", " ")
        link = f"[열기]({r['link']})" if r.get("link") else ""
        lines.append(f"| {r['at'][:16].replace('T', ' ')} | {r['channel']} | {r['kind']} | {title} | {link} |")
    LOG_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def add(key: str, channel: str, kind: str, title: str, link: str = "", at: str | None = None) -> bool:
    """기록 한 줄 추가 (key 가 이미 있으면 건너뜀). 기록 실패로 업로드가 멈추지 않게 예외는 삼킨다."""
    try:
        rows = _load()
        if any(r["key"] == key for r in rows):
            return False
        rows.append({"key": key, "at": at or datetime.now(KST).isoformat(timespec="minutes"),
                     "channel": channel, "kind": kind, "title": title, "link": link})
        _save(rows)
        return True
    except Exception as e:   # noqa: BLE001
        print(f"   (업로드 기록 실패: {e})")
        return False


# ---------- 인스타 ----------
def _pick_titles(day: str) -> list[str]:
    try:
        jobs = json.loads((DOCS / day / "jobs.json").read_text(encoding="utf-8"))
        picked = sorted([j for j in jobs if j.get("is_target") and j.get("blog_pick")], key=lambda j: j.get("deadline") or "9999")
        return [f"{j.get('org', '')} {j.get('job_role') or ''}".strip() for j in picked]   # story-NN 순서 (blog.picks 와 같음)
    except (OSError, ValueError):
        return []


def ig_describe(post_id: str, caption: str = "") -> tuple[str, str]:
    """ig_posted 의 id(예: 2026-12-03/story-02) → (종류, 내용)."""
    first = next((ln.strip() for ln in caption.splitlines() if ln.strip()), "")
    if post_id.startswith("guides/"):
        day = post_id.split("/", 1)[1]
        title = first
        try:
            title = title or json.loads((ROOT / "data" / "guides" / f"{day}.json").read_text(encoding="utf-8")).get("title", "")
        except (OSError, ValueError):
            pass
        return "피드·가이드 카드뉴스", title or f"{day} 가이드"
    day, _, name = post_id.partition("/")
    if name == "roundup":
        return "피드·총정리", first or f"{day} 진행 중 공고 총정리"
    if name.startswith("story-"):
        n = int(name.split("-")[1])
        picks = _pick_titles(day)
        return "스토리·공고", picks[n - 1] if 0 < n <= len(picks) else f"{day} 공고 {n}"
    if name.startswith("feed-"):
        n = int(name.split("-")[1])
        picks = _pick_titles(day)
        return "피드·공고 카드뉴스", picks[n - 1] if 0 < n <= len(picks) else (first or f"{day} 공고 {n}")
    if name.startswith("remind-"):
        return "스토리·마감 알림", f"{day} 내일 마감 알림 {name.split('-')[1]}"
    return "인스타", post_id


def log_instagram(post_id: str, media_id: str, caption: str = "", link: str = "", at: str | None = None) -> None:
    kind, title = ig_describe(post_id, caption)
    if not link and media_id.isdigit() and os.environ.get("IG_ACCESS_TOKEN"):
        try:   # 게시물 주소 (스토리는 24시간 뒤 사라짐)
            import requests
            from src.instagram import _graph
            link = requests.get(f"{_graph()}/{media_id}", params={"fields": "permalink", "access_token": os.environ["IG_ACCESS_TOKEN"]},
                                timeout=20).json().get("permalink", "") or ""
        except Exception:   # noqa: BLE001
            link = ""
    add(f"ig:{post_id}", "인스타", kind, title, link, at)


def sync_instagram() -> int:
    try:
        posted = json.loads((ROOT / "data" / "ig_posted.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    have = {r["key"] for r in _load()}
    n = 0
    for pid, v in sorted(posted.items(), key=lambda kv: kv[1].get("at", "")):
        if f"ig:{pid}" in have:
            continue
        kind, title = ig_describe(pid)
        n += add(f"ig:{pid}", "인스타", kind, title, "", v.get("at"))
    return n


# ---------- 네이버 블로그 ----------
JOB_LEAVES = ("공공기관", "보건소/지자체", "보건소·지자체", "공공기관/공무원", "공공기관·공무원", "보건교사", "보건관리자", "보험심사", "산업간호사/기업", "산업간호사·기업", "임상연구", "기타",
              "탈임상 채용공고")   # src/models.py SUBCATEGORIES


def _blog_kind(title: str, category: str) -> str:
    category = category.split(">")[-1].strip()
    if "총정리" in category or "총정리" in title:
        return "총정리"
    if category in JOB_LEAVES:
        return f"공고 ({category})"
    return f"가이드 ({category})" if category else "블로그 글"


def sync_blog() -> int:
    import requests
    r = requests.get(f"https://rss.blog.naver.com/{BLOG_ID}.xml", timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    n = 0
    for it in ET.fromstring(r.content).iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").split("?")[0].strip()
        try:
            at = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST).isoformat(timespec="minutes")
        except (TypeError, ValueError):
            at = None
        if not link:
            continue
        n += add(f"blog:{link.rstrip('/').rsplit('/', 1)[-1]}", "블로그", _blog_kind(title, it.findtext("category") or ""), title, link, at)
    return n


POST_LIST = Path(__file__).resolve().parent.parent / "data" / "blog_posts.json"


def sync_post_list() -> int:
    """블로그 전체 글 목록(제목·주소·발행일) → data/blog_posts.json. RSS는 최신 글만 줘서,
    총정리 📝 링크가 예전 글까지 바로 연결되도록 전체 목록을 따로 둔다 (사용자 12/13)."""
    import re
    import requests
    from urllib.parse import unquote_plus
    rows, seen = [], set()
    for page in range(1, 40):
        r = requests.get("https://blog.naver.com/PostTitleListAsync.naver", timeout=30,
                         params={"blogId": BLOG_ID, "currentPage": page, "categoryNo": 0,
                                 "parentCategoryNo": 0, "countPerPage": 30},
                         headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        items = json.loads(r.text.replace("\\'", "'")).get("postList") or []
        new = [x for x in items if x.get("logNo") not in seen]
        if not new:
            break
        for x in new:
            seen.add(x["logNo"])
            m = re.match(r"(\d{4})\. ?(\d{1,2})\. ?(\d{1,2})", x.get("addDate", ""))
            day = f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}" if m else datetime.now(KST).date().isoformat()
            rows.append({"title": unquote_plus(x.get("title", "")), "at": day,
                         "link": f"https://blog.naver.com/{BLOG_ID}/{x['logNo']}"})
    if rows:
        POST_LIST.write_text(json.dumps(rows, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    return len(rows)


def main(argv: list[str]) -> None:
    if not argv or argv[0] != "sync":
        sys.exit(__doc__)
    print(f"인스타 기록 보충 {sync_instagram()}건")
    try:
        print(f"블로그 새 글 {sync_blog()}건")
    except Exception as e:   # noqa: BLE001
        print(f"블로그 RSS 확인 실패: {e}")
    try:
        print(f"블로그 전체 글 목록 {sync_post_list()}건")
    except Exception as e:   # noqa: BLE001
        print(f"블로그 글 목록 확인 실패: {e}")
    if not LOG_MD.exists():
        _save(_load())


if __name__ == "__main__":
    main(sys.argv[1:])
