"""인스타 계정 수치(팔로워·게시물 수)를 하루 한 번 data/ops/ig_stats.json 에 기록 (사용자 12/12: 수치 보고 다음 단계 리마인드용).
읽기 전용 호출 1번뿐 (게시·수정 없음). 실패해도 업로드에는 영향 없음."""
from __future__ import annotations

import json
import os
from pathlib import Path

import requests

from .instagram import _graph, today_kst

OUT = Path(__file__).resolve().parent.parent / "data" / "ops" / "ig_stats.json"


def snapshot() -> None:
    day = today_kst().isoformat()
    try:
        rows = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rows = []
    if any(r.get("date") == day for r in rows):
        print("오늘 수치는 이미 기록함")
        return
    r = requests.get(f"{_graph()}/{os.environ['IG_USER_ID']}",
                     params={"fields": "followers_count,media_count", "access_token": os.environ["IG_ACCESS_TOKEN"]}, timeout=30)
    data = r.json()
    if "followers_count" not in data:
        print(f"수치를 읽지 못함: {str(data)[:200]}")
        return
    rows.append({"date": day, "followers": data["followers_count"], "media": data.get("media_count")})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{day} 팔로워 {data['followers_count']} · 게시물 {data.get('media_count')}")




def probe() -> None:
    """권한 확인만 (내용은 저장하지 않음): 계정 인사이트·게시물 인사이트·댓글 읽기가 되는지 출력."""
    g, ig, tok = _graph(), os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
    def show(name, r):
        d = r.json()
        print(f"[{name}] {'OK' if 'error' not in d else '안 됨: ' + str(d['error'].get('message'))[:150]}")
        return d
    print("접속 주소:", g.split("/")[2], "/ 토큰 종류:", tok[:3])
    for h in ("graph.facebook.com", "graph.instagram.com"):
        r = requests.get(f"https://{h}/v23.0/{ig}/media", params={"fields": "id", "limit": 1, "access_token": tok}, timeout=30).json()
        print(f"[{h}] 게시물 읽기:", "OK" if "data" in r else str(r.get("error", {}).get("message"))[:100])
        r = requests.get(f"https://{h}/v23.0/me", params={"fields": "id,username,name", "access_token": tok}, timeout=30).json()
        print(f"[{h}] me:", {k: (v if k != "id" else ("IG_USER_ID와 같음" if v == ig else "다름 " + v[:4] + "…")) for k, v in r.items()} if "error" not in r else str(r["error"].get("message"))[:100])
    perm = requests.get(f"{g}/me/permissions", params={"access_token": tok}, timeout=30).json()
    print("토큰 권한:", [p["permission"] for p in perm.get("data", []) if p.get("status") == "granted"] or str(perm)[:200])
    if tok.startswith("EAA"):
        from datetime import datetime as _dt
        dbg = requests.get(f"{g}/debug_token", params={"input_token": tok, "access_token": tok}, timeout=30).json().get("data", {})
        exp = dbg.get("expires_at") or dbg.get("data_access_expires_at")
        print("토큰 만료:", _dt.fromtimestamp(dbg["expires_at"]).strftime("%Y-%m-%d %H:%M UTC") if dbg.get("expires_at") else f"없음/확인불가 ({str(dbg)[:120]})")
    acc = requests.get(f"{g}/me/accounts", params={"fields": "name,instagram_business_account{id,username}", "access_token": tok}, timeout=30).json()
    print("연결된 페이지·인스타:", [(a.get("name"), (a.get("instagram_business_account") or {}).get("username"),
           "ID 일치" if (a.get("instagram_business_account") or {}).get("id") == ig else "ID 다름") for a in acc.get("data", [])] or str(acc)[:200])
    print("IG_USER_ID 길이·앞자리:", len(ig), ig[:4])
    show("계정 인사이트(도달)", requests.get(f"{g}/{ig}/insights", params={"metric": "reach", "period": "day", "access_token": tok}, timeout=30))
    media = show("게시물 목록", requests.get(f"{g}/{ig}/media", params={"fields": "id,comments_count,like_count", "limit": 5, "access_token": tok}, timeout=30))
    items = media.get("data") or []
    if items:
        mid = items[0]["id"]
        show("게시물 인사이트(도달·저장)", requests.get(f"{g}/{mid}/insights", params={"metric": "reach,saved", "access_token": tok}, timeout=30))
        show("댓글 읽기", requests.get(f"{g}/{mid}/comments", params={"fields": "id,timestamp", "access_token": tok}, timeout=30))
        print("최근 5개 게시물 댓글 수:", [m.get("comments_count") for m in items], "좋아요:", [m.get("like_count") for m in items])


MEDIA = OUT.parent / "ig_media.json"
FEED_METRICS = ["reach", "saved", "shares", "likes", "comments", "total_interactions", "views"]
STORY_METRICS = ["reach", "replies", "shares", "total_interactions", "views"]


def _insights(mid: str, metrics: list[str]) -> dict:
    g, tok = _graph(), os.environ["IG_ACCESS_TOKEN"]
    out = {}
    r = requests.get(f"{g}/{mid}/insights", params={"metric": ",".join(metrics), "access_token": tok}, timeout=30).json()
    if "error" in r:   # 지원 안 하는 지표가 섞이면 전체가 실패 → 하나씩
        for m in metrics:
            one = requests.get(f"{g}/{mid}/insights", params={"metric": m, "access_token": tok}, timeout=30).json()
            for x in one.get("data", []):
                out[x["name"]] = (x.get("values") or [{}])[0].get("value", x.get("total_value", {}).get("value"))
        return out
    for x in r.get("data", []):
        out[x["name"]] = (x.get("values") or [{}])[0].get("value", x.get("total_value", {}).get("value"))
    return out


def collect() -> None:
    """게시물·스토리 반응 수치를 data/ops/ig_media.json 에 갱신 (읽기 전용 호출만, 사용자 12/13).
    스토리 통계는 올라가 있는 24시간 동안만 읽을 수 있어서 인스타 업로드가 돌 때마다 같이 읽어 둔다.
    댓글 내용·댓글 단 사람은 저장하지 않는다 (공개 저장소) — 댓글 수만."""
    from datetime import datetime, timedelta, timezone
    g, ig, tok = _graph(), os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
    try:
        db = json.loads(MEDIA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        db = {}
    root = OUT.parent.parent
    try:
        posted = {v["media_id"]: k for k, v in json.loads((root / "ig_posted.json").read_text(encoding="utf-8")).items() if v.get("media_id")}
    except (OSError, ValueError):
        posted = {}
    try:
        titles = {x["key"][3:]: x["title"] for x in json.loads((root / "upload_log.json").read_text(encoding="utf-8")) if x["key"].startswith("ig:")}
    except (OSError, ValueError):
        titles = {}
    now = datetime.now(timezone.utc)
    stamp = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="minutes")
    n = 0
    feed = requests.get(f"{g}/{ig}/media", params={"fields": "id,caption,media_product_type,timestamp,like_count,comments_count",
                                                     "limit": 30, "access_token": tok}, timeout=30).json().get("data", [])
    stories = requests.get(f"{g}/{ig}/stories", params={"fields": "id,timestamp", "access_token": tok}, timeout=30).json().get("data", [])
    for m, kind in [(x, "feed") for x in feed] + [(x, "story") for x in stories]:
        ts = datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00"))
        if kind == "feed" and now - ts > timedelta(days=21):
            continue   # 3주 지난 피드는 더 안 갱신 (마지막 값 유지)
        pid = posted.get(m["id"], "")
        row = db.get(m["id"], {})
        row.update({"kind": kind, "post": pid, "title": titles.get(pid) or (m.get("caption") or "").split("\n")[0][:40],
                    "at": m["timestamp"][:16], "updated": stamp})
        if kind == "feed":
            row["comments_count"] = m.get("comments_count", 0)
        row.update({k: v for k, v in _insights(m["id"], FEED_METRICS if kind == "feed" else STORY_METRICS).items() if v is not None})
        db[m["id"]] = row
        n += 1
    MEDIA.write_text(json.dumps(db, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    # 계정: 어제 하루 도달 (팔로워 기록 줄에 붙임)
    try:
        rows = json.loads(OUT.read_text(encoding="utf-8"))
        r = requests.get(f"{g}/{ig}/insights", params={"metric": "reach", "period": "day", "access_token": tok}, timeout=30).json()
        vals = (r.get("data") or [{}])[0].get("values") or []
        if rows and vals:
            rows[-1]["reach_day"] = vals[-1].get("value")
            OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    except (OSError, ValueError, IndexError):
        pass
    print(f"게시물·스토리 {n}개 수치 갱신")


def weekly(day: str | None = None) -> str:
    """저녁 세션 보고용 주간 요약 (최근 7일). python -m src.igstats --weekly"""
    from datetime import date, timedelta
    end = date.fromisoformat(day) if day else today_kst()
    start = (end - timedelta(days=7)).isoformat()
    try:
        db = json.loads(MEDIA.read_text(encoding="utf-8"))
        rows = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "인스타 수치 기록이 아직 없습니다."
    recent = [v for v in db.values() if v.get("at", "")[:10] >= start]
    feed = sorted([v for v in recent if v["kind"] == "feed"], key=lambda v: -(v.get("reach") or 0))
    st = [v for v in recent if v["kind"] == "story"]
    fl = [r for r in rows if r["date"] >= start]
    lines = []
    if fl:
        lines.append(f"팔로워 {fl[0]['followers']} → {rows[-1]['followers']} ({rows[-1]['followers'] - fl[0]['followers']:+d}, 7일)")
    if feed:
        lines.append("피드 도달 상위: " + " / ".join(f"{v['title'][:18]} 도달 {v.get('reach', '?')}·저장 {v.get('saved', 0)}" for v in feed[:3]))
    if st:
        avg = sum(v.get("reach") or 0 for v in st) / len(st)
        top = max(st, key=lambda v: v.get("reach") or 0)
        lines.append(f"스토리 {len(st)}개 평균 도달 {avg:.0f} (최고: {top['title'][:18]} {top.get('reach')})")
    new_c = sum(v.get("comments_count", 0) for v in feed)
    if new_c:
        lines.append(f"최근 피드 댓글 {new_c}개 — 인스타 앱에서 확인 (내용 알려 주시면 답글 초안 작성)")
    return "\n".join(lines) or "최근 7일 수치가 없습니다."


if __name__ == "__main__":
    import sys
    if "--probe" in sys.argv:
        probe()
    elif "--weekly" in sys.argv:
        print(weekly())
    else:
        snapshot()
        collect()
