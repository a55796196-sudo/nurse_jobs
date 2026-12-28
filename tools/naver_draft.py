"""네이버 블로그 임시저장 자동화 (노트북에서 실행).

작업실 페이지(GitHub Pages)의 [제목 복사]·[본문 복사] 버튼을 눌러 네이버 글쓰기에 붙여넣고
썸네일을 맨 위에 넣은 뒤 '저장'(임시저장)까지만 한다. 발행 버튼은 사람이 직접 누른다.
진행 중 공고 총정리 글만은 다음 날 09:00 예약 발행까지 한다 (실패하면 임시저장으로 남김).

처음 한 번:
    pip install playwright
    python -m playwright install chromium        (크롬이 깔려 있으면 생략 가능)
    python naver_draft.py login             → 열린 창에서 네이버 로그인 ('로그인 상태 유지' 체크) 후 창 닫기

매일 (작업 스케줄러/launchd 로 예약하거나 직접):
    python tools/naver_draft.py                   어제·오늘 글(+그날 주말 가이드) 중 아직 안 한 것 전부 임시저장
    python tools/naver_draft.py 2026-11-20        특정 날짜
    python tools/naver_draft.py --only 1          글 1번만 (시험용)
    python tools/naver_draft.py 2026-12-04 --redo --no-summary --only 1,3,5   그날 1·3·5번 글만 다시
    python tools/naver_draft.py 2026-12-06 --redo --only 0         그날 총정리만 다시 (0 = 총정리)
    python tools/naver_draft.py 2026-12-28 --redo --guide          그날 가이드 글만 다시
    python tools/naver_draft.py --no-summary      전체 정리 글은 빼고 (기본: 함께 저장)
    python tools/naver_draft.py 2026-11-22 --redo 이미 임시저장한 날짜를 다시 저장 (글이 수정됐을 때)
    python tools/naver_draft.py --time 08:30      예약 발행 시각 바꾸기 (기본 09:00, 10분 단위)

설정 (환경변수 또는 아래 기본값):
    NAVER_BLOG_ID   네이버 블로그 아이디 (blog.naver.com/아이디)
    PAGES_BASE_URL  작업실 주소
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# 발행일 글은 전부 예약 발행 (사용자 12/8: 임시저장엔 예약 시간이 안 남음). 임시저장만 하려면 NAVER_AUTO_PUBLISH=0
#   09:00 총정리 → 공고 글 1시간 간격 10·11·12…시 → 가이드: 실무/직장생활 11:00, 자격증/시험 15:00,
#   취업준비·직무알아보기는 그날 마지막 공고 글 다음 시각
AUTO_PUBLISH = os.environ.get("NAVER_AUTO_PUBLISH", "1") == "1"
GUIDE_SLOT_HOUR = {"실무/직장생활": 11, "지원금": 12, "자격증/시험": 15}   # 지원금: 월요일 점심 (12/18)   # 그 밖(취업준비·직무알아보기)은 그날 맨 마지막
# 진행 중 공고 총정리 글은 기본으로 다음 날 09:00 예약 발행 (끄려면 NAVER_AUTO_PUBLISH_SUMMARY=0)
AUTO_PUBLISH_SUMMARY = os.environ.get("NAVER_AUTO_PUBLISH_SUMMARY", "1") == "1"
# 예약 발행 시각 (기본 09:00). 실행할 때 --time 08:30 으로 바꾸거나 환경변수 NAVER_PUBLISH_TIME.
# 네이버 예약은 분을 10분 단위로만 고를 수 있어 10분 단위로 내림.
PUBLISH_TIME = os.environ.get("NAVER_PUBLISH_TIME", "09:00")


# 공고 글 시각 (총정리 기준 시각 h0에서 몇 시간 뒤인지): 1시간 간격 10·11·12…시 (사용자 12/22, 이전엔 2시간 간격)
#   가이드 고정 자리(GUIDE_SLOT_HOUR)는 피함. src/schedule.py 와 같은 규칙 (인스타 피드가 이 시각 뒤에 올라감)
JOB_BASE = list(range(1, 15))
JOB_EXTRA: list[int] = []


def _slot_hm(key: str, n_posts: int, gslot: str = "") -> tuple[str, str]:
    """글 종류·순서별 예약 시각. 같은 시각에 두 글이 나가지 않게 한다.
    총정리 = 기준 시각(기본 09:00) / 공고 글 = 1시간 간격, 빠른 시각부터 1번 순서대로 /
    가이드 실무/직장생활 11시·자격증/시험 15시 자리는 공고 글이 피함 / 취업준비·직무알아보기 가이드는 마지막 공고 글 다음 빈 시각."""
    h0, m0 = (int(x) for x in _pub_hm())
    reserved = GUIDE_SLOT_HOUR.get(gslot)
    cands = [h0 + d for d in JOB_BASE + JOB_EXTRA if h0 + d <= 23 and h0 + d != reserved]
    hours = sorted(cands[:max(n_posts, 0)])
    while len(hours) < n_posts:          # 그래도 모자라면 23시까지 남은 빈 시각
        h = next((x for x in range(h0 + 1, 24) if x not in hours and x != reserved), 23)
        hours = sorted(hours + [h])
    last = max(hours) if hours else h0
    if key.endswith("/summary"):
        hour = h0
    elif key.startswith("guides/"):
        hour = reserved if reserved is not None else next((x for x in range(last + 1, 24) if x not in hours), 23)
    else:
        n = int(key.rsplit("/", 1)[1])
        hour = hours[n - 1] if 0 < n <= len(hours) else min(h0 + n, 23)
    return f"{min(hour, 23):02d}", f"{m0:02d}"


def _pub_hm() -> tuple[str, str]:
    try:
        h, m = (int(x) for x in PUBLISH_TIME.strip().split(":"))
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError
    except ValueError:
        h, m = 9, 0
    return f"{h:02d}", f"{m // 10 * 10:02d}"

BLOG_ID = os.environ.get("NAVER_BLOG_ID", "live_in_fact")
PAGES = os.environ.get("PAGES_BASE_URL", "https://a55796196-sudo.github.io/nurse_jobs").rstrip("/")
HOME = Path.home() / ".nurse_jobs_naver"
PROFILE = HOME / "browser"
DONE = HOME / "drafted.json"
LEFT_DRAFT: list[str] = []   # 예약 발행하려다 임시저장으로만 남은 글 (끝에 크게 알림, 사용자 12/24)
SHOTS = HOME / "screenshots"
KST = timezone(timedelta(hours=9))
MOD = "Meta" if sys.platform == "darwin" else "Control"


def log(msg: str) -> None:
    line = f"[{datetime.now(KST):%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    HOME.mkdir(parents=True, exist_ok=True)
    with open(HOME / "log.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def pause(a: float = 0.8, b: float = 1.8) -> None:
    time.sleep(random.uniform(a, b))


def _done() -> dict:
    try:
        return json.loads(DONE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _mark(key: str, title: str) -> None:
    d = _done()
    d[key] = {"title": title, "at": datetime.now(KST).isoformat(timespec="minutes")}
    DONE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def launch(p):
    PROFILE.mkdir(parents=True, exist_ok=True)
    kw = dict(user_data_dir=str(PROFILE), headless=False, viewport={"width": 1400, "height": 900},
              locale="ko-KR", permissions=["clipboard-read", "clipboard-write"])
    try:
        return p.chromium.launch_persistent_context(channel="chrome", **kw)   # 설치된 크롬 사용
    except Exception:
        return p.chromium.launch_persistent_context(**kw)


# ---------- 네이버 에디터 ----------
def editor_frame(page):
    """에디터가 들어있는 프레임 (mainFrame iframe 이거나 페이지 자체)."""
    for _ in range(40):
        for fr in [page.main_frame, *page.frames]:
            try:
                if fr.locator(".se-documentTitle").count():
                    return fr
            except Exception:
                pass
        time.sleep(0.5)
    raise RuntimeError("글쓰기 에디터를 찾지 못했습니다 (로그인이 풀렸을 수 있어요: login 다시 실행)")


def close_popups(fr) -> None:
    # '작성 중인 글이 있습니다' → 취소 (이어쓰기 안 함), 도움말 패널 닫기
    for sel in (".se-popup-button-cancel", ".se-help-panel-close-button", "button.se-popup-close-button"):
        try:
            loc = fr.locator(sel)
            if loc.count() and loc.first.is_visible():
                loc.first.click()
                pause(0.5, 1)
        except Exception:
            pass


def open_writer(ctx):
    page = ctx.new_page()
    page.goto(f"https://blog.naver.com/{BLOG_ID}?Redirect=Write", wait_until="domcontentloaded")
    for _ in range(4):   # 자정 무렵 첫 접속에 로그인 화면으로 잠깐 튕기던 문제(12/9: 앞 3개만 실패, 이후 정상) → 잠깐 뒤 다시
        if "nid.naver.com" not in page.url:
            break
        time.sleep(8)
        page.goto(f"https://www.naver.com", wait_until="domcontentloaded")
        pause(2, 3)
        page.goto(f"https://blog.naver.com/{BLOG_ID}?Redirect=Write", wait_until="domcontentloaded")
    if "nid.naver.com" in page.url:
        page.close()
        raise RuntimeError("네이버 로그인이 필요합니다: python naver_draft.py login")
    fr = editor_frame(page)
    pause(2, 3)
    close_popups(fr)
    return page, fr


def insert_image(page, fr, path: Path) -> None:
    btn = fr.locator("button.se-image-toolbar-button, button[data-name='image']").first
    with page.expect_file_chooser(timeout=15000) as fc:
        btn.click()
    fc.value.set_files(str(path))
    # 업로드 끝날 때까지 대기
    for _ in range(60):
        if fr.locator(".se-component.se-image img").count():
            break
        time.sleep(0.5)
    pause(1.5, 2.5)


def _place_debug(page, fr, tag: str) -> None:
    """장소 넣기 실패 시 원인을 볼 수 있게 화면과 장소 창 HTML을 저장."""
    try:
        SHOTS.mkdir(parents=True, exist_ok=True)
        stamp = f"{datetime.now(KST):%m%d_%H%M%S}"
        page.screenshot(path=str(SHOTS / f"place_{tag}_{stamp}.png"))
        pop = fr.locator(".se-popup, [class*='place']").first
        if pop.count():
            (SHOTS / f"place_{tag}_{stamp}.html").write_text(pop.evaluate("e => e.outerHTML"), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


CTA_TEXT = "매일 탈임상 채용공고를 정리해"   # src/blog.py ig_cta_html 의 '📌 매일 탈임상…' 안내 문단


def _place_cursor(page, fr, first: bool) -> None:
    """지도 넣을 자리로 커서 이동: '🔗 지원하기'와 '📌 매일 탈임상…' 사이 (사용자 요청 12/10).
    안내 문단을 못 찾으면 예전처럼 글 맨 아래."""
    try:
        para = fr.locator(".se-text-paragraph", has_text=CTA_TEXT).first
        if para.count() and para.is_visible():
            para.scroll_into_view_if_needed()
            para.click(position={"x": 3, "y": 4})   # 문단 첫 줄 맨 앞쪽
            page.keyboard.press("Home")
            if first:   # 안내 문단 위에 빈 줄을 하나 만들고 그 줄로 올라감 (다시 시도할 때는 이미 있는 빈 줄 사용)
                page.keyboard.press("Enter")
            page.keyboard.press("ArrowUp")
            pause(0.3, 0.6)
            return
    except Exception as e:  # noqa: BLE001
        log(f"  안내 문단 위치 못 찾음 → 글 맨 아래에 넣음 ({str(e)[:40]})")
    page.keyboard.press(f"{MOD}+End")
    if first:
        page.keyboard.press("Enter")


def insert_place(page, fr, queries: list[str]) -> bool:
    """'지원하기'와 '📌 매일 탈임상…' 안내 사이에 네이버 지도 '장소'를 넣음 (블로그 지도에 글이 표시됨). 못 찾으면 건너뜀."""
    for i, q in enumerate(queries):
        try:
            _place_cursor(page, fr, first=(i == 0))
            fr.locator("button.se-map-toolbar-button, button[data-name='map']").first.click()
            pause(1.5, 2.5)
            box = fr.locator("input[placeholder*='장소'], input[placeholder*='검색'], .se-place-search-input input, .react-autosuggest__input").first
            box.click()
            box.fill("")
            box.press_sequentially(q, delay=60)   # 한 번에 채우면 검색이 안 걸리는 경우가 있어 사람처럼 입력
            pause(0.5, 0.8)
            page.keyboard.press("Enter")
            # 검색 결과 첫 항목 찾기. '추가' 버튼은 항목에 마우스를 올려야 보이는 경우가 많아서
            # (보이는 버튼만 찾던 예전 방식은 결과가 떠도 그냥 넘어갔음) 항목을 먼저 찾고 hover 한 뒤 누른다.
            item = None
            for _ in range(20):   # 검색 결과가 늦게 뜨는 경우 최대 10초 기다림
                for loc in (fr.locator(".se-place-map-search-result-item"),
                            fr.locator("[class*='place'] [class*='result'] li, [class*='place'] li[class*='item']"),
                            fr.locator("[class*='place'] [class*='list'] li")):
                    if loc.count() and loc.first.is_visible():
                        item = loc.first
                        break
                if item:
                    break
                time.sleep(0.5)
            if not item:
                _place_debug(page, fr, "noresult")
                raise RuntimeError("검색 결과 없음")
            before = fr.locator(".se-component").count()
            item.scroll_into_view_if_needed()
            item.hover()
            pause(0.6, 1)
            added = False
            for loc in (item.locator("button.se-place-add-button, button[class*='add']"),
                        item.get_by_role("button", name="추가"), item.get_by_role("button", name="선택"),
                        item.locator("button")):
                if loc.count():
                    loc.first.click(force=True)   # hover 후에도 숨김 처리된 버튼이 있어 force
                    added = True
                    break
            if not added:   # 버튼이 없는 화면: 항목 자체를 눌러 선택
                item.click()
            pause(1, 1.5)
            confirmed = False
            for loc in (fr.locator("button.se-popup-button-confirm, .se-place-confirm-button"),
                        fr.get_by_role("button", name="확인")):
                if loc.count() and loc.first.is_visible():
                    loc.first.click()
                    confirmed = True
                    break
            pause(1.5, 2)
            # 정말 들어갔는지 확인: 본문에 지도/장소 컴포넌트가 생겼는지
            if fr.locator(".se-component").count() <= before:
                _place_debug(page, fr, "notinserted")
                raise RuntimeError(f"결과는 찾았지만 본문에 안 들어감 (추가버튼={'O' if added else 'X'}, 확인={'O' if confirmed else 'X'})")
            log(f"  장소 추가: {q}")
            return True
        except Exception as e:  # noqa: BLE001
            log(f"  장소 '{q[:40]}' 못 넣음 ({str(e)[:60]})")
            try:   # 장소 창이 열린 채 남으면 다음 단계('저장' 버튼)가 막힘
                page.keyboard.press("Escape")
                pause(0.5, 0.8)
            except Exception:  # noqa: BLE001
                pass
            for sel in ("button.se-popup-close-button", ".se-popup-button-cancel"):
                try:
                    if fr.locator(sel).count() and fr.locator(sel).first.is_visible():
                        fr.locator(sel).first.click()
                        pause(0.5, 1)
                except Exception:  # noqa: BLE001
                    pass
    return False


def fill_tags(page, fr, tags: str) -> None:
    """발행 창의 태그 칸에 태그 입력 (본문에는 해시태그를 넣지 않음, 사용자 12/6). 실패해도 발행은 계속.
    실패하면 발행 창 화면·HTML을 screenshots/tag_*.png/html 로 저장 (칸 위치 확인용)."""
    # 네이버 태그는 한글·영문·숫자·_만 (& / · 괄호 등이 섞이면 입력이 안 됨, 사용자 12/13)
    words = [w for w in (re.sub(r"[^0-9A-Za-z가-힣_]", "", t) for t in (tags or "").split()) if w]
    words = list(dict.fromkeys(words))[:30]
    if not words:
        return
    sels = ["input[placeholder*='태그']", "input[class*='tag_input']", "input[id*='tag']",
            "[class*='tag'] input", "[class*='tag'] [contenteditable='true']", "textarea[placeholder*='태그']"]
    box = None
    for _ in range(10):   # 발행 창이 뜨는 동안 기다리며 찾기 (iframe 안·밖 모두)
        for root in (fr, page):
            for sel in sels:
                loc = root.locator(sel)
                for k in range(loc.count()):
                    if loc.nth(k).is_visible():
                        box = loc.nth(k)
                        break
                if box:
                    break
            if box:
                break
        if box:
            break
        time.sleep(0.5)
    try:
        if not box:
            raise RuntimeError("태그 칸을 찾지 못함")
        box.scroll_into_view_if_needed()
        box.click(force=True)
        for w in words:
            page.keyboard.type(w, delay=40)
            page.keyboard.press("Enter")
            pause(0.2, 0.4)
        log(f"  태그 {len(words)}개 입력")
    except Exception as e:  # noqa: BLE001
        log(f"  태그 입력 못 함 ({str(e)[:60]}) — 발행할 때 [태그 복사]로 넣으세요")
        try:
            SHOTS.mkdir(parents=True, exist_ok=True)
            stamp = f"{datetime.now(KST):%m%d_%H%M%S}"
            page.screenshot(path=str(SHOTS / f"tag_{stamp}.png"))
            lay = fr.locator("[class*='layer_publish'], [class*='publish_layer'], [class*='layer_popup']").first
            if lay.count():
                (SHOTS / f"tag_{stamp}.html").write_text(lay.evaluate("e => e.outerHTML"), encoding="utf-8")
            log(f"  발행 창 화면 저장: {SHOTS / f'tag_{stamp}.png'}")
        except Exception:  # noqa: BLE001
            pass


def select_category(fr, category: str) -> str:
    """발행 창이 열린 상태에서 블로그 카테고리 선택. 'A > B' 이면 마지막 이름(B)으로 고름. 고른 이름을 돌려줌.
    목록이 늦게 뜨거나 하위 카테고리가 아래쪽에 있어 못 찾던 문제(12/24·12/29 '직무알아보기') → 최대 3번 다시 열고, 목록을 스크롤해 찾음."""
    base = category.split(">")[-1].strip()
    names = list(dict.fromkeys([base, base.replace("·", "/"), base.replace("/", "·"), base.replace("·", "")]))
    key = base.replace(" ", "").replace("·", "").replace("/", "")
    btn = lambda: fr.locator("button[class*='selectbox_button'], [class*='option_category'] button").first
    name = None
    for attempt in range(3):
        if attempt:
            pause(1.5, 2.5)
        btn().click()
        pause(1.2 + attempt, 1.8 + attempt)   # 목록이 다 뜰 때까지 (다시 열 때마다 더 기다림)
        for nm in names:   # 블로그 카테고리 이름이 '산업간호사/기업'처럼 다른 구분자일 수 있음
            item = fr.locator(f"[class*='option_list'] :text-is('{nm}'), label:text-is('{nm}'), span:text-is('{nm}')").first
            if item.count():
                item.scroll_into_view_if_needed(timeout=3000)
                item.click()
                name = nm
                break
        if not name:   # 띄어쓰기만 다른 경우('직무알아보기' vs '직무 알아보기'), 글 수 표시가 붙은 경우
            items = fr.locator("[class*='option_list'] label, [class*='option_list'] span, [class*='option_list'] li")
            for i in range(items.count()):
                it = items.nth(i)
                t = (it.inner_text() or "").strip()
                tk = re.sub(r"\(\d+\)$", "", t).replace(" ", "").replace("·", "").replace("/", "")
                if t and tk == key:
                    it.scroll_into_view_if_needed(timeout=3000)
                    it.click()
                    name = t
                    break
        if name:
            break
        try:   # 다음 시도 전에 열린 목록 닫기
            btn().click()
        except Exception:  # noqa: BLE001
            pass
    if not name:
        raise RuntimeError(f"카테고리 '{base}'를 목록에서 못 찾음 (3번 시도)")
    pause(0.8, 1.2)
    shown = btn().inner_text()
    if re.sub(r"\s", "", name) not in re.sub(r"\s", "", shown):
        raise RuntimeError(f"카테고리 선택 확인 실패 ({shown.strip()[:20]})")
    return name


def _pick_reserve(page, fr) -> None:
    """발행 창의 '예약' 라디오 선택. 라디오가 숨겨져 있어 label 클릭이 안 먹던 문제(12/8) → 후보를 차례로, force·JS 클릭까지."""
    import re
    def ok() -> bool:
        return fr.locator("input[class*='input_date'], button[class*='input_date'], select[class*='hour_option']").first.count() > 0 and \
            fr.locator("select[class*='hour_option']").first.is_visible()
    tries = [
        lambda: fr.locator("label[for*='radio_time2']").first.click(force=True, timeout=4000),
        lambda: fr.locator("input[id*='radio_time2']").first.check(force=True, timeout=4000),
        lambda: fr.locator("label, span, button").filter(has_text=re.compile(r"^\s*예약\s*$")).last.click(force=True, timeout=4000),
        lambda: fr.locator("input[type='radio'][value*='pre'], input[type='radio'][value*='reserve']").first.check(force=True, timeout=4000),
        lambda: fr.evaluate("""() => { const r=[...document.querySelectorAll("input[type=radio]")];
            const t=r.find(e=>/time2|reserve|pre/i.test(e.id+e.value+e.name)) || r.find(e=>{const l=document.querySelector(`label[for='${e.id}']`); return l && l.textContent.trim()==='예약';});
            if(!t) return false; t.click(); t.dispatchEvent(new Event('change',{bubbles:true})); return true; }"""),
    ]
    for f in tries:
        try:
            f()
            pause(0.8, 1.2)
            if ok():
                return
        except Exception:  # noqa: BLE001
            continue
    SHOTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(KST).strftime("%H%M%S")
    page.screenshot(path=str(SHOTS / f"reserve_{stamp}.png"))
    try:
        (SHOTS / f"reserve_{stamp}.html").write_text(fr.locator("body").inner_html(), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    raise RuntimeError(f"'예약' 선택 못 함 (화면: screenshots/reserve_{stamp}.png)")


def _shot(page, fr, tag: str) -> str:
    """진단용 화면·HTML 저장. 파일 이름을 돌려줌."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(KST).strftime("%m%d_%H%M%S")
    try:
        page.screenshot(path=str(SHOTS / f"{tag}_{stamp}.png"))
        (SHOTS / f"{tag}_{stamp}.html").write_text(fr.locator("body").inner_html(), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return f"{tag}_{stamp}.png"


def _visible(loc):
    """보이는 첫 요소 (숨은 요소를 눌러 30초씩 멈추던 문제, 12/8)."""
    for k in range(loc.count()):
        try:
            if loc.nth(k).is_visible():
                return loc.nth(k)
        except Exception:  # noqa: BLE001
            pass
    return None


def set_reservation(page, fr, day: str, hm: tuple[str, str] | None = None) -> str:
    """발행 창이 열린 상태에서 '예약' → 날짜·시각 지정. 화면 값을 확인하고 'YYYY-MM-DD HH:MM'을 돌려줌.
    실패하면 어느 단계인지 짧게 알리고 screenshots/reserve_*.png/html 저장."""
    import re
    y, m, d = (int(x) for x in day.split("-"))
    hh, mm = hm or _pub_hm()
    step = "예약 선택"
    try:
        _pick_reserve(page, fr)
        step = "날짜 칸"
        date_box = _visible(fr.locator("input[class*='input_date'], button[class*='input_date'], [class*='date'] input[readonly]"))
        if not date_box:
            raise RuntimeError("없음")
        cur = date_box.evaluate("e=>e.value||e.innerText") or ""
        if not re.search(rf"{y}\D+0?{m}\D+0?{d}(\D|$)", cur):   # 이미 발행일이면 달력 건드리지 않음
            date_box.click(timeout=8000)
            pause(0.8, 1.2)
            step = "달력 월 이동"
            for _ in range(3):
                head = _visible(fr.locator("[class*='ui-datepicker-title'], [class*='calendar_title'], [class*='datepicker'] [class*='title']"))
                nums = [int(x) for x in re.findall(r"\d+", head.inner_text() if head else "")]
                if (y in nums and m in nums) or (len(nums) >= 2 and nums[-1] == m):
                    break
                nxt = _visible(fr.locator("[class*='ui-datepicker-next'], [class*='datepicker'] [class*='next'], button[class*='next']"))
                if not nxt:
                    break
                nxt.click(timeout=8000)
                pause(0.5, 0.8)
            step = f"달력 {d}일"
            cell = _visible(fr.locator(f"[class*='ui-datepicker-calendar'] td:not([class*='other-month']) a:text-is('{d}'), "
                                       f"[class*='datepicker'] td:not([class*='other']) :text-is('{d}'), [class*='calendar'] button:text-is('{d}')"))
            if not cell:
                raise RuntimeError("없음")
            cell.click(timeout=8000)
            pause(0.8, 1.2)
        step = "시각 선택"
        fr.locator("select[class*='hour_option']").first.select_option(hh, timeout=8000)
        fr.locator("select[class*='minute_option']").first.select_option(mm, timeout=8000)
        pause(0.8, 1.2)
        step = "확인"
        date_txt = date_box.evaluate("e=>e.value||e.innerText")
        hour = fr.locator("select[class*='hour_option']").first.input_value()
        if not re.search(rf"{y}\D+0?{m}\D+0?{d}(\D|$)", date_txt or "") or hour != hh:
            raise RuntimeError(f"화면 값 {date_txt} {hour}시")
    except Exception as e:  # noqa: BLE001
        msg = str(e).split("\n")[0][:50]
        raise RuntimeError(f"{step} 실패: {msg} (화면: {_shot(page, fr, 'reserve')})") from None
    return f"{day} {hh}:{mm}"


def schedule_publish(page, fr, day: str, category: str, tags: str = "", hm: tuple[str, str] | None = None) -> bool:
    """실제 예약 발행 (NAVER_AUTO_PUBLISH=1일 때만). 기본은 draft_tags(예약 시간만 정해 두고 임시저장)."""
    try:
        open_publish(fr)
        pause(1.5, 2.5)
        name = select_category(fr, category)
        fill_tags(page, fr, tags)   # 임시저장 때 잘 되던 순서대로: 카테고리 → 태그 → 예약
        when = set_reservation(page, fr, day, hm)
        ok_btn = _visible(fr.locator("button[class*='confirm_btn'], [class*='layer_btn_area'] button").filter(has_text="발행"))
        if not ok_btn:
            raise RuntimeError(f"최종 발행 버튼 없음 (화면: {_shot(page, fr, 'reserve')})")
        ok_btn.click(timeout=8000)
        pause(3, 5)
        log(f"  {when} 예약 발행 완료 ({name})")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"  예약 발행 못 함 → 임시저장으로 남김 ({str(e).splitlines()[0][:120]})")
        page.keyboard.press("Escape")
        pause(1, 1.5)
        return False


def open_publish(fr) -> None:
    """맨 위 '발행' 버튼만 누름. '예약 발행 3건'(예약 글 목록)도 '발행'이 들어가 잘못 눌리던 문제 (12/6)."""
    import re
    btn = fr.locator("button").filter(has_text=re.compile(r"^\s*발행\s*$"))   # 글자가 정확히 '발행'인 버튼 우선
    if not btn.count():
        btn = fr.locator("button[class*='publish_btn']").filter(has_not_text="예약")
    if not btn.count():
        raise RuntimeError("'발행' 버튼을 찾지 못함")
    btn.first.click()


def draft_tags(page, fr, tags: str, category: str = "", day: str = "", hm: tuple[str, str] | None = None) -> None:
    """임시저장 글에도 카테고리·태그를 미리 넣어 둠: 발행 창을 열어 카테고리 선택·태그 입력 → 발행하지 않고 창만 닫음.
    (네이버가 임시저장에 같이 저장하는 경우에만 남음. 실패해도 저장은 계속)"""
    if not tags and not category and not day:
        return
    try:
        open_publish(fr)
        pause(1.5, 2.5)
        if category:
            try:
                log(f"  카테고리 선택: {select_category(fr, category)}")
            except Exception as e:  # noqa: BLE001
                log(f"  카테고리 선택 못 함 ({str(e)[:60]}) — 발행할 때 직접 고르세요 (작업실에 표시된 카테고리)")
        if tags:
            fill_tags(page, fr, tags)
        if day:   # 예약 시간만 정해 두고 발행 버튼은 누르지 않음 (사용자 12/8: '예약 시간 정해두고 임시저장')
            try:
                log(f"  예약 시간 지정: {set_reservation(page, fr, day, hm)} (발행은 안 누름)")
            except Exception as e:  # noqa: BLE001
                log(f"  예약 시간 지정 못 함 ({str(e).splitlines()[0][:120]}) — 발행할 때 직접 정하세요")
        closed = False
        for sel in ("[class*='layer_publish'] button[class*='close']", "button[class*='btn_close']", "button[aria-label*='닫기']"):
            b = _visible(fr.locator(sel))
            if b:
                try:
                    b.click(timeout=5000)
                    closed = True
                    break
                except Exception:  # noqa: BLE001
                    continue
        if not closed:
            page.keyboard.press("Escape")
        pause(1, 1.5)
    except Exception as e:  # noqa: BLE001
        log(f"  임시저장 글 태그 넣기 못 함 ({str(e)[:60]}) — 발행할 때 [태그 복사]로 넣으세요")
        page.keyboard.press("Escape")
        pause(1, 1.5)


def save_draft(fr) -> None:
    for loc in (fr.get_by_role("button", name="저장", exact=True), fr.locator("button[class*='save_btn']")):
        try:
            if loc.count():
                loc.first.click()
                pause(2, 3)
                return
        except Exception:
            pass
    raise RuntimeError("'저장' 버튼을 찾지 못했습니다")


# ---------- 작업실 페이지 ----------
def copy_from_workroom(work, button_onclick: str) -> None:
    """작업실의 복사 버튼을 눌러 시스템 클립보드에 넣음 (사람이 누르는 것과 동일)."""
    work.bring_to_front()
    btn = work.locator(f"button[onclick=\"{button_onclick}\"]")
    btn.scroll_into_view_if_needed()
    btn.click()
    pause(0.6, 1.2)


def download(url: str) -> Path:
    tmp = Path(tempfile.gettempdir()) / ("nj_" + url.rsplit("/", 1)[-1])
    urllib.request.urlretrieve(f"{url}?t={int(time.time())}", tmp)   # 캐시된 예전 썸네일 말고 최신 파일
    return tmp


def draft_one(ctx, work, day: str, key: str, title_btn: str, body_btn: str, thumb: str, hm: tuple[str, str] | None = None) -> None:
    title = work.locator(f"#{title_btn.split(chr(39))[1]}").inner_text().strip()
    log(f"▶ {key}: {title}")
    page, fr = open_writer(ctx)
    try:
        # 1) 제목
        copy_from_workroom(work, title_btn)
        page.bring_to_front()
        fr.locator(".se-documentTitle .se-text-paragraph").first.click()
        pause()
        page.keyboard.press(f"{MOD}+V")
        pause()
        # 2) 본문 첫 줄로 이동 → 썸네일
        fr.locator(".se-component.se-text .se-text-paragraph").first.click()
        pause()
        insert_image(page, fr, download(f"{PAGES}/{day}/{thumb}"))
        # 3) 본문 붙여넣기 (이미지 아래)
        page.keyboard.press(f"{MOD}+End")
        page.keyboard.press("Enter")
        copy_from_workroom(work, body_btn)
        page.bring_to_front()
        pause()
        page.keyboard.press(f"{MOD}+V")
        pause(3, 5)
        # 4) '지원하기' 아래·'📌 매일 탈임상' 안내 위에 지도 '장소' (작업실의 숨은 검색어 pl{n}; 실패해도 저장은 계속)
        bid = body_btn.split(chr(39))[1]
        qs = []
        if bid.startswith("pb"):   # 공고 글만 (총정리 sb·가이드에는 장소 검색어가 없음 — 본문 전체를 검색하던 문제)
            try:
                pl = work.locator(f"#pl{bid[2:]}")
                qs = [x.strip() for x in (pl.text_content() or "").split("|") if x.strip()] if pl.count() else []
            except Exception:  # noqa: BLE001
                qs = []
        if qs:
            page.bring_to_front()
            insert_place(page, fr, qs)
        # 5) 다음 날 발행용이면 09:00 예약 발행, 아니면(또는 실패하면) 임시저장
        cat = ""
        try:
            cid = "sct" if body_btn.startswith("copyHtml('sb'") else ("ct" + body_btn.split(chr(39))[1][2:])
            loc = work.locator(f"#{cid}")
            cat = (loc.text_content() or "").strip() if loc.count() else ""
        except Exception:  # noqa: BLE001
            pass
        pub_day = day.split("/")[-1]
        is_summary = body_btn.startswith("copyHtml('sb'")
        tags = ""
        try:
            tid = "stg" if is_summary else ("tg" + (bid[2:] if bid.startswith("pb") else ""))
            tl = work.locator(f"#{tid}")
            tags = (tl.text_content() or "").strip() if tl.count() else ""
        except Exception:  # noqa: BLE001
            pass
        now = datetime.now(KST)
        # 발행일이 오늘이어도 예약 시각이 아직 15분 넘게 남았으면 예약 (12/7: 자정 넘어 돌리면 시간 없이 임시저장만 되던 문제)
        future = pub_day > now.date().isoformat() or (
            pub_day == now.date().isoformat() and (int(hm[0]), int(hm[1])) > ((now + timedelta(minutes=15)).hour, (now + timedelta(minutes=15)).minute)
            and (now + timedelta(minutes=15)).date() == now.date())
        if cat and not future and AUTO_PUBLISH:
            # 예약 시각이 이미 지난 글(늦게 돌렸거나 다시 저장)은 임시저장 대신 지금부터 30분 뒤로 예약 (사용자 12/28)
            later = now + timedelta(minutes=30)
            later = later + timedelta(minutes=(10 - later.minute % 10) % 10)
            log(f"  예약 시각 {hm[0]}:{hm[1]}이 이미 지나 {later:%m/%d %H:%M}로 예약합니다")
            pub_day, hm, future = later.date().isoformat(), (f"{later.hour:02d}", f"{later.minute:02d}"), True
        if not cat:
            log("  카테고리를 못 읽어 예약하지 않고 임시저장만 합니다")
        elif not future:
            log(f"  예약 시각 {hm[0]}:{hm[1]}이 이미 지나 시간 지정 없이 임시저장합니다")
        if (AUTO_PUBLISH or (is_summary and AUTO_PUBLISH_SUMMARY)) and cat and future:
            page.bring_to_front()
            if schedule_publish(page, fr, pub_day, cat, tags, hm):
                _mark(key, title)
                return
        page.bring_to_front()
        draft_tags(page, fr, tags, cat, pub_day if future else "", hm)
        save_draft(fr)
        _mark(key, title)
        log(f"  임시저장 완료")
        if AUTO_PUBLISH or is_summary:
            LEFT_DRAFT.append(title or key)
    except Exception:
        SHOTS.mkdir(parents=True, exist_ok=True)
        shot = SHOTS / f"{key.replace('/', '_')}_{datetime.now(KST):%H%M%S}.png"
        page.screenshot(path=str(shot))
        log(f"  실패 — 화면 저장: {shot}")
        raise
    finally:
        pause(1, 2)
        page.close()


def run(day: str, only: int | None, with_summary: bool, redo: bool = False, guide_only: bool = False) -> None:
    from playwright.sync_api import sync_playwright
    if not BLOG_ID:
        sys.exit("NAVER_BLOG_ID 환경변수에 블로그 아이디를 넣어주세요.")
    done = {} if redo else _done()   # --redo: 이미 임시저장한 글도 다시 저장
    # 서버 쪽 검토(ready.json)가 끝난 날만 저장. 아직이면 10분마다 확인하며 최대 3시간 기다림
    for k in range(19):
        try:
            with urllib.request.urlopen(f"{PAGES}/{day}/ready.json?t={int(time.time())}", timeout=20) as r:
                if r.status == 200:
                    break
        except Exception:  # noqa: BLE001
            pass
        if day < datetime.now(KST).date().isoformat():
            log(f"{day} 검토 완료 표시가 없어 건너뜁니다 (지난 날짜)")
            return
        if k == 0:
            log(f"{day} 아직 검토 전이라 기다립니다 (검토가 끝나면 자동으로 시작)")
        if k == 18:
            log(f"{day} 3시간 기다려도 검토가 끝나지 않아 건너뜁니다")
            return
        time.sleep(600)
    with sync_playwright() as p:
        ctx = launch(p)
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=PAGES.split("/nurse_jobs")[0])
        if not logged_in(ctx):   # 세션 쿠키(NID_SES)만 만료된 경우: 네이버를 한 번 열면 '로그인 상태 유지'로 다시 생김 (12/9)
            try:
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                for url in ("https://www.naver.com", f"https://blog.naver.com/{BLOG_ID}"):
                    pg.goto(url, wait_until="domcontentloaded")
                    pause(3, 4)
            except Exception:  # noqa: BLE001
                pass
        if not logged_in(ctx):
            ctx.close()
            sys.exit("네이버 로그인이 필요합니다: naver_draft.bat login")
        work = ctx.pages[0] if ctx.pages else ctx.new_page()
        ok = fail = 0
        n_posts = 0   # 그날 공고 글 수 (가이드 '맨 마지막' 시각 계산용)
        # 가이드 예약 자리(11시·15시)를 공고 글이 피해 가도록, 그날 가이드 종류를 먼저 확인
        gslot = ""
        try:
            work.goto(f"{PAGES}/guides/{day}/", wait_until="domcontentloaded")
            gl = work.locator("#gslot")
            gslot = (gl.text_content() or "").strip() if gl.count() else ""
        except Exception:  # noqa: BLE001
            gslot = ""
        # 1) 그날 공고 글  2) 그날 날짜의 주말 가이드 글 (미리 써둔 다음 주 가이드는 그 날짜가 되면 저장)
        for path in (day, f"guides/{day}"):
            if path.startswith("guides/") and only is not None:
                continue
            if guide_only and not path.startswith("guides/"):   # --guide: 그날 가이드 글만 (12/28)
                continue
            work.goto(f"{PAGES}/{path}/", wait_until="domcontentloaded")
            if work.locator("button[onclick^=\"copyText('pt\"]").count() == 0:
                if not path.startswith("guides/"):
                    log(f"{day} 작업실 페이지에 글이 없습니다 ({PAGES}/{path}/)")
                continue
            jobs = []
            if path.startswith("guides/"):
                jobs.append((path, "copyText('pt',this)", "copyHtml('pb',this)", "thumb.png"))
            else:
                n_posts = work.locator("button[onclick^=\"copyText('pt\"]").count()
                for n in range(1, n_posts + 1):
                    if only is None or n in only:
                        jobs.append((f"{day}/{n}", f"copyText('pt{n}',this)", f"copyHtml('pb{n}',this)", f"thumb-{n:02d}.png"))
                if with_summary and (only is None or 0 in only):   # --only 0 = 총정리
                    jobs.append((f"{day}/summary", "copyText('st',this)", "copyHtml('sb',this)", "thumb-summary.png"))
            todo = [x for x in jobs if x[0] not in done]
            for x in jobs:
                if x[0] in done:
                    log(f"이미 임시저장함: {x[0]}")
            for i, (key, tb, bb, th) in enumerate(todo):
                if ok + fail:
                    log("  다음 글까지 대기…")
                    pause(20, 50)   # 글 사이 간격
                try:
                    hm = _slot_hm(key, n_posts, gslot)
                    log(f"  예약 시각: {hm[0]}:{hm[1]}")
                    draft_one(ctx, work, path, key, tb, bb, th, hm)
                    ok += 1
                except Exception as e:
                    log(f"  오류: {e}")
                    fail += 1
        log(f"끝: 예약·임시저장 {ok}개, 실패 {fail}개")
        if LEFT_DRAFT:
            log("⚠️ 예약 발행이 안 되고 임시저장에만 남은 글 — 네이버 '임시저장 글'에서 직접 예약/발행하세요:")
            for t in LEFT_DRAFT:
                log(f"   · {t}")
        ctx.close()


def logged_in(ctx) -> bool:
    names = {c["name"] for c in ctx.cookies("https://www.naver.com")}
    return {"NID_AUT", "NID_SES"} <= names


def login() -> None:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = launch(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        if logged_in(ctx):
            print("이미 로그인되어 있습니다.")
        else:
            page.goto("https://nid.naver.com/nidlogin.login")
            print("열린 창에서 네이버에 로그인하세요 ('로그인 상태 유지' 체크). 창은 닫지 마세요 — 로그인되면 자동으로 닫힙니다.")
            for _ in range(600):          # 최대 10분 대기
                if logged_in(ctx):
                    break
                time.sleep(1)
            else:
                ctx.close()
                sys.exit("10분 안에 로그인이 확인되지 않았습니다. 다시 실행해 주세요.")
            print("로그인 확인! 저장 중...")
            page.goto("https://blog.naver.com/" + BLOG_ID, wait_until="domcontentloaded")
            time.sleep(5)                 # 쿠키가 디스크에 기록될 시간
        ctx.close()
        print("완료. 이제 임시저장을 실행하세요.")


def _main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "login":
        login()
    else:
        if "--time" in args:   # 예: --time 08:30 (예약 발행 시각, 날짜로 잘못 읽지 않게 먼저 빼냄)
            global PUBLISH_TIME
            i = args.index("--time")
            PUBLISH_TIME = args[i + 1] if i + 1 < len(args) else PUBLISH_TIME
            args = args[:i] + args[i + 2:]
            log(f"예약 발행 시각: {':'.join(_pub_hm())}")
        only_arg = args[args.index("--only") + 1] if "--only" in args else None
        only = {int(x) for x in only_arg.split(",") if x.strip().isdigit()} if only_arg else None   # --only 1,3,5
        pos = [a for a in args if not a.startswith("--") and a != only_arg]
        if pos:
            days = [pos[0]]
        else:   # 날짜를 안 주면 어제 + 오늘, 저녁(15시 이후)이면 내일 발행용 글까지
            now = datetime.now(KST)
            t = now.date()
            days = [(t - timedelta(days=1)).isoformat(), t.isoformat()]
            if now.hour >= 15:
                days.append((t + timedelta(days=1)).isoformat())
        for day in days:
            run(day, only, "--no-summary" not in args, "--redo" in args, "--guide" in args)


if __name__ == "__main__":
    import faulthandler
    import traceback
    HOME.mkdir(parents=True, exist_ok=True)
    _fh = open(HOME / "crash.txt", "a", encoding="utf-8")
    faulthandler.enable(_fh)          # 파이썬 자체가 죽어도 기록
    log(f"시작 (인자: {' '.join(sys.argv[1:]) or '없음'})")
    try:
        _main()
    except BaseException as e:        # noqa: BLE001
        log("비정상 종료:\n" + traceback.format_exc())
        raise
