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


if __name__ == "__main__":
    snapshot()
