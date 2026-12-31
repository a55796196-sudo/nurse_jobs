"""가이드북 조사용: 주소 목록의 페이지(와 첨부)를 GitHub Actions 서버에서 받아 글자로 저장.

운영 방(Claude) 작업 환경에서 접속이 끊기는 공식 사이트(알리오·법령정보센터·심평원 등)를
.github/workflows/fetch.yml 로 대신 받아 오기 위한 도구. 수집(src/)과는 관계없다.

사용: python scripts/fetch_pages.py <저장 이름> <주소1> <주소2> ... [--attach]
     주소 대신 alio-ids:시작-끝 → 알리오 기관 코드(C0001…)별 기관명 목록을 ids.txt 로 저장
결과: data/ebook/raw/<저장 이름>/NN.txt (첫 줄에 주소)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.sources.attach import download_from_page, extract, tidy  # noqa: E402

FILE_URL = re.compile(r"\.(pdf|hwpx?|docx|zip)(\?|$)|flDownload|fileDown|download", re.I)


def page_text(page) -> str:
    parts = []
    for fr in page.frames:
        try:
            parts.append(fr.evaluate("() => document.body ? document.body.innerText : ''"))
        except Exception:  # noqa: BLE001
            continue
    return tidy("\n".join(p for p in parts if p))


def alio_ids(ctx, spec: str, out: Path) -> None:
    """알리오 직원 평균보수 페이지를 코드 범위대로 받아 '코드<TAB>기관명' 목록을 만든다."""
    a, b = (int(x) for x in spec.split(":", 1)[1].split("-"))
    rows = []
    for i in range(a, b + 1):
        code = f"C{i:04d}"
        url = f"https://www.alio.go.kr/item/itemReportTerm.do?apbaId={code}&disclosureNo=&reportFormRootNo=2060"
        try:
            html = ctx.request.get(url, timeout=30000).text()
        except Exception:  # noqa: BLE001
            continue
        html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
        k = text.find("보고서명")
        if k > 0:
            rows.append(f"{code}\t{text[max(0, k - 60):k].strip()}")
    (out / "ids.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"[alio-ids] {len(rows)}개 → {out.name}/ids.txt")


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--attach"]
    want_attach = "--attach" in sys.argv
    name, urls = args[0], [u for u in args[1:] if u.startswith(("http", "alio-ids:"))]
    out = ROOT / "data" / "ebook" / "raw" / re.sub(r"[^\w가-힣.-]+", "_", name)
    out.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright
    n = len(list(out.glob("*.txt")))
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(accept_downloads=True, locale="ko-KR")
        page = ctx.new_page()
        for url in urls:
            if url.startswith("alio-ids:"):
                alio_ids(ctx, url, out)
                continue
            texts: list[tuple[str, str]] = []
            try:
                if FILE_URL.search(url):
                    r = ctx.request.get(url, timeout=60000)
                    texts = extract(url.rsplit("/", 1)[-1], r.body())
                else:
                    page.goto(url, wait_until="networkidle", timeout=90000)
                    page.wait_for_timeout(2500)
                    texts = [("page", page_text(page))]
                    if want_attach:
                        for fname, data in download_from_page(page, url):
                            texts += extract(fname, data)
            except Exception as e:  # noqa: BLE001
                texts = [("error", f"받기 실패: {e}")]
            for label, t in texts:
                n += 1
                (out / f"{n:02d}.txt").write_text(f"{url}\n[{label}]\n\n{t}\n", encoding="utf-8")
                print(f"[fetch] {url} [{label}] {len(t)}자 → {out.name}/{n:02d}.txt")
        b.close()


if __name__ == "__main__":
    main()
