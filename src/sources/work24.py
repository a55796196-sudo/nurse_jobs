"""고용24(구 워크넷) 채용정보 검색 화면에서 보건관리자·산업간호사·연구간호사·CRC 등 민간 공고 수집.

공개 검색 결과(로그인 불필요)를 읽는다. GitHub Actions(국내 사이트 접속 가능)에서만 동작. Playwright 필요.
"""
from __future__ import annotations

import datetime as dt
import html as H
import re
import time
from urllib.parse import quote

from ..models import Job

BASE = "https://www.work24.go.kr"
LIST = BASE + "/wk/a/b/1200/retriveDtlEmpSrchList.do"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
# 검색어 → 제목에 꼭 들어가야 하는 말 (검색이 직무내용까지 넓게 잡아서 제목으로 한 번 더 거름)
KEYWORDS = {
    "보건관리자": r"보건관리자|보건\s*관리",
    "산업간호사": r"산업\s*간호|보건관리자",
    "산업보건": r"산업\s*보건|보건관리|산업\s*간호",
    "연구간호사": r"연구\s*간호|CRC|임상연구|임상시험",
    "CRC": r"CRC|코디네이터|임상연구|연구\s*간호",
    "임상연구코디네이터": r"CRC|코디네이터|임상연구",
    "임상시험 간호사": r"임상시험|임상연구|연구\s*간호|CRC",
    "임상시험센터": r"임상시험|임상연구|연구\s*간호|CRC",
    # 제약·CRO·의료기기 회사 연구직 (CRA·임상운영). 간호사 지원 가능 여부는 분류 때 본문으로 판단
    "CRA": r"CRA|모니터링|Clinical\s*Research|임상\s*운영",
    "CRO": r"CRA|CRC|임상\s*운영|모니터링|연구\s*간호",
    "임상연구": r"CRA|CRC|연구\s*간호|임상\s*연구\s*(원|팀|간호|코디|관리)|임상\s*시험\s*(지원|센터|간호|코디)",
    "임상시험": r"CRA|CRC|연구\s*간호|임상\s*시험\s*(지원|센터|간호|코디|담당|운영)|임상\s*운영|Clinical\s*Operation",
    "의료기기 임상": r"의료기기\s*임상\s*(연구|시험)|임상\s*시험\s*운영|CRA",
    "보험심사 간호사": r"보험\s*심사|심사\s*간호|청구",
    "심사간호사": r"심사|청구|적정성",
    "간호사 사무": r"간호사",
    # 제약·의료기기 RA(인허가)·의료기기 회사 임상직 — 임상 경력자가 옮겨 가는 직무 후보 (분류 때 본문으로 판단)
    "의료기기 인허가": r"인허가|(?<![A-Z])RA(?![A-Z])|Regulatory",
    "RA 담당": r"인허가|(?<![A-Z])RA(?![A-Z])|Regulatory",
    "Regulatory Affairs": r"인허가|(?<![A-Z])RA(?![A-Z])|Regulatory",
    "의료기기 임상연구": r"임상|CRA|Clinical|인허가|(?<![A-Z])RA(?![A-Z])",
    "약물감시": r"약물\s*감시|(?<![A-Z])PV(?![A-Z])|Pharmacovigilance|안전성",
    "PV 담당": r"약물\s*감시|(?<![A-Z])PV(?![A-Z])|Pharmacovigilance|안전성",
    "의료기기 QA": r"(?<![A-Z])QA(?![A-Z])|품질\s*(보증|관리)|GMP|Quality",
}
# 연구직 검색어는 공고가 적어 더 오래 거슬러 봄(이미 본 공고는 seen.json 으로 걸러짐)
RESEARCH_KW = {"연구간호사", "CRC", "임상연구코디네이터", "임상시험 간호사", "임상시험센터", "CRA", "CRO", "임상연구", "임상시험", "의료기기 임상",
               "의료기기 인허가", "RA 담당", "Regulatory Affairs", "의료기기 임상연구",
               "약물감시", "PV 담당", "의료기기 QA"}
RESEARCH_DAYS = 10
# 간호사와 무관한 연구·임상 직무 (병리사·방사선사·심리사·화장품·통계·영업 등)
RESEARCH_EXCLUDE = re.compile(r"병리|방사선|심리|화장품|피부\s*임상|통계|Writer|BD|영업|Data|데이터|동물|실험\s*보조|약물전달|생산|Biostat|과학자|전략", re.I)
NOT_CLINICAL_HINT = re.compile(r"병동|외래|수술실|응급실|중환자|요양병원|3교대|2교대|야간전담|간호조무")


def _clean(s: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S)
    return " ".join(H.unescape(re.sub(r"<[^>]+>", " ", s)).split()).lstrip("> ").strip()


def _clean_url(u: str) -> str:
    """원문 주소에서 추적용 파라미터(utm_*, Oem_Code) 제거."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    sp = urlsplit(u)
    q = [(k, v) for k, v in parse_qsl(sp.query) if not k.startswith("utm_") and k != "Oem_Code"]
    return urlunsplit((sp.scheme, sp.netloc, sp.path, urlencode(q), ""))


def _rows(html: str) -> list[dict]:
    out = []
    for chunk in re.split(r'<tr id="list\d+"', html)[1:]:
        chunk = chunk.split("</tr>")[0]
        auth = re.search(r"wantedAuthNo=([A-Za-z0-9]+)", chunk)
        if not auth:
            continue
        # 공고마다 정보제공처 코드가 다름 (고용24 자체 VALIDATION, 잡코리아 CJK, 사람인 CSI 등) → 목록의 링크를 그대로 씀
        href = re.search(r'href="(/wk/a/b/1500/empDetailAuthView\.do\?[^"]*wantedAuthNo=' + auth.group(1) + r'[^"]*)"', chunk)
        links = re.findall(r"<a[^>]*wantedAuthNo=[^>]*>(.*?)</a>", chunk, re.S)
        title = _clean(links[0]) if links else ""
        text = _clean(chunk)
        dl = re.search(r"마감일\s*:\s*(20\d\d-\d\d-\d\d)", text)
        reg = re.search(r"등록일\s*:\s*(20\d\d-\d\d-\d\d)", text)
        out.append({"auth": auth.group(1), "title": title, "text": text,
                    "href": BASE + H.unescape(href.group(1)) if href else None,
                    "deadline": dl.group(1) if dl else None, "posted": reg.group(1) if reg else None})
    return out


def fetch(days: int = 3, pages: int = 3, max_detail: int = 40) -> list[Job]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[work24] playwright 없음 → 건너뜀")
        return []
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    since_r = (dt.date.today() - dt.timedelta(days=max(days, RESEARCH_DAYS))).isoformat()
    found: dict[str, dict] = {}
    try:   # 이미 본 공고는 상세를 다시 열지 않음 (연구직은 10일치를 거슬러 보므로)
        import json
        from pathlib import Path
        seen = {k.split(":", 1)[1] for k in json.loads(Path("data/seen.json").read_text(encoding="utf-8")) if k.startswith("work24:")}
    except Exception:  # noqa: BLE001
        seen = set()
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, locale="ko-KR")
        page = ctx.new_page()
        for kw, need in KEYWORDS.items():
            hit, total = 0, 0
            for pg_no in range(1, pages + 1):
                # keywordWantedTitle=Y: 제목에서만 검색 (안 먹히면 전체 검색 결과를 제목으로 거름)
                url = (f"{LIST}?srcKeyword={quote(kw)}&keywordWantedTitle=Y&keywordFlag=&pageIndex={pg_no}"
                       f"&sortField=DATE&sortOrderBy=DESC")
                try:
                    page.goto(url, wait_until="networkidle", timeout=90000)
                    page.wait_for_timeout(1500)
                    rows = _rows(page.content())
                except Exception as e:  # noqa: BLE001
                    print(f"[work24] 검색 실패 {kw} p{pg_no}: {e}")
                    break
                total += len(rows)
                old_seen = False
                for r in rows:
                    if r["posted"] and r["posted"] < (since_r if kw in RESEARCH_KW else since):
                        old_seen = True
                        continue
                    if not re.search(need, r["title"], re.I) or r["auth"] in found or r["auth"] in seen:
                        continue
                    if kw in RESEARCH_KW and RESEARCH_EXCLUDE.search(r["title"]):
                        continue
                    if kw == "간호사 사무" and NOT_CLINICAL_HINT.search(r["title"]):
                        continue
                    r["kw"] = kw
                    found[r["auth"]] = r
                    hit += 1
                time.sleep(2)
                if len(rows) < 10 or old_seen:
                    break
            print(f"[work24] {kw}: 목록 {total}건 중 {hit}건")
        jobs: list[Job] = []
        n_origin, max_origin = 0, 15
        for n, (auth, r) in enumerate(found.items()):
            url = r.get("href") or f"{BASE}/wk/a/b/1500/empDetailAuthView.do?wantedAuthNo={auth}&infoTypeCd=VALIDATION&infoTypeGroup=tb_workinfoworknet"
            body = ""
            if n < max_detail:
                try:
                    page.goto(url, wait_until="networkidle", timeout=90000)
                    page.wait_for_timeout(1200)
                    body = " ".join(page.inner_text("body").split())
                    i = body.find(r["title"][:15])
                    body = body[i:] if i > 0 else ""
                    # 사람인·잡코리아 등에서 온 공고는 '채용사이트 바로가기'에 원문 주소가 있음 → 원문 링크·본문도 확보
                    m_o = re.search(r"f_goMove\('([^']+)'\)", page.content())
                    # 원문이 인크루트·널스빌리지·네이버 카페·너스케입이면 열지 않고 고용24 상세를 링크로 씀 (약관, 사용자 12/17)
                    if m_o and re.search(r"incruit\.com|nursevillage\.com|cafe\.naver\.com|nurscape\.net", m_o.group(1)):
                        m_o = None
                    if m_o:
                        r["origin"] = _clean_url(H.unescape(m_o.group(1)))
                        if n_origin < max_origin:
                            try:
                                page.goto(H.unescape(m_o.group(1)), wait_until="domcontentloaded", timeout=45000)
                                page.wait_for_timeout(2500)
                                page.wait_for_timeout(2500)
                                parts = []
                                for fr in page.frames:   # 잡코리아 등은 상세요강이 iframe(GI_Read_Comt_Ifrm) 안에 있음
                                    try:
                                        parts.append(" ".join(fr.inner_text("body").split()))
                                    except Exception:  # noqa: BLE001
                                        pass
                                body_o = max(parts[1:], key=len) if len(parts) > 1 and max(map(len, parts[1:])) > 300 else ""
                                txt = parts[0] if parts else ""
                                k = txt.find(r["title"][:12])
                                main_o = (txt[k:] if k > 0 else txt)
                                cut = main_o.find("로그인하고 비슷한 조건")
                                r["origin_text"] = ((body_o + " || " if body_o else "") + main_o[:cut if cut > 0 else 4000])[:9000]
                                n_origin += 1
                            except Exception as e:  # noqa: BLE001
                                print(f"[work24] 원문 실패 {auth}: {e}")
                                page.close()   # 멈춘 탭을 계속 쓰면 다음 공고까지 줄줄이 실패함
                                page = ctx.new_page()
                    time.sleep(1.5)
                except Exception as e:  # noqa: BLE001
                    print(f"[work24] 상세 실패 {auth}: {e}")
                    page.close()
                    page = ctx.new_page()
            text = r["text"]
            company = text.split(r["title"][:10])[0].strip() if r["title"] else ""
            company = re.sub(r"\s+\S*\(주\)\S*$|\s+$", "", company)
            # 목록에 붙는 기업 구분 표시(대기업·코스피·가족 등) 제거
            company = re.sub(r"(\s+(대기업|중견|중소|강소|코스피|코스닥|코넥스|가족|외국계|공기업|공공기관|벤처|스타트업|일반기업|청년친화|인증기업))+\s*$", "", company).strip()[:40] or "기업"
            after = text.split(r["title"][:15], 1)[-1]
            after = re.sub(r"채용시까지|채용시", " ", after)
            loc = re.search(r"(서울|경기|인천|부산|대구|광주|대전|울산|세종|강원|충북|충남|충청|전북|전남|전라|경북|경남|경상|제주)\S*\s+(\S+[시군구])", after)
            emp = re.search(r"고용\s*형태\s+(정규직|계약직|기간의 정함이 없는 근로계약|기간의 정함이 있는 근로계약|파견근로|시간\(선택\)제|인턴)", body)
            emp_t = {"기간의 정함이 없는 근로계약": "정규직", "기간의 정함이 있는 근로계약": "계약직"}.get(emp.group(1), emp.group(1)) if emp else None
            jobs.append(Job(
                source="work24", source_id=auth, title=r["title"][:150], url=r.get("origin") or url,
                org=company, deadline=r["deadline"], start_date=r["posted"],
                location=" ".join(loc.groups()) if loc else None, employment_type=emp_t,
                raw_text=(r["title"] + " " + text + " " + body)[:3000],
                extra={"list_text": text[:1500], "site_text": body[:8000], "detail_url": url,
                       "origin_url": r.get("origin"), "origin_text": r.get("origin_text", ""),
                       "search_kw": r["kw"], "source_name": "고용24"},
            ))
        b.close()
    print(f"[work24] 관련 {len(jobs)}건")
    return jobs
