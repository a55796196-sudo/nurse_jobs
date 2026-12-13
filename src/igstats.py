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


if __name__ == "__main__":
    import sys
    probe() if "--probe" in sys.argv else snapshot()
