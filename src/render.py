"""인스타그램 카드뉴스 이미지 생성 (1080x1350, 4:5 비율).

카드 구성: 표지 1장 + 공고 카드 최대 8장 + 전체 정리 1장 (인스타 캐러셀 최대 10장)
폰트: fonts/ 폴더의 Pretendard (SIL OFL 1.1)
"""
from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .models import CATEGORIES, SUBCATEGORIES, Job, subcat

W, H = 1080, 1350
PAD = 80
FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"

BRAND = os.environ.get("BRAND_NAME") or "탈임상 채용노트"
HANDLE = os.environ.get("IG_HANDLE", "")

# 색상: 크림 바탕 + 검정 글자 + 노란 형광펜
BG = "#FFFCF3"
INK = "#111111"
SUB = "#4A4A4A"
MUTED = "#9B988F"
LINE = "#E8E3D3"
MARK = "#FFE24D"   # 형광펜
RED = "#F03E3E"    # 마감 임박


_cache: dict = {}


def font(size: int, weight: str = "Regular") -> ImageFont.FreeTypeFont:
    k = (size, weight)
    if k not in _cache:
        name = "BlackHanSans-Regular.ttf" if weight == "Title" else f"Pretendard-{weight}.otf"
        path = FONT_DIR / name
        _cache[k] = ImageFont.truetype(str(path), size)
    return _cache[k]


def wrap(draw: ImageDraw.ImageDraw, text: str, f, max_w: int, max_lines: int) -> list[str]:
    """공백 기준 줄바꿈, 너무 긴 단어는 글자 단위. 넘치면 말줄임표."""
    text = " ".join((text or "").split())
    words, lines, cur = text.split(" "), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=f) <= max_w:
            cur = trial
            continue
        if cur:
            lines.append(cur)
        cur = ""
        for ch in w:  # 단어 자체가 너무 길면 글자 단위로
            if draw.textlength(cur + ch, font=f) <= max_w:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and draw.textlength(last + "…", font=f) > max_w:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


def d_day(deadline: str | None, today: date) -> str:
    """블로그·캡션용 마감 표기. 예: 'D-4 · 11/9 마감'"""
    label, dl = d_label(deadline, today)
    if dl is None:
        return label if deadline is None or label != deadline else deadline
    return f"{label} · {dl.month}/{dl.day} 마감"


def d_label(deadline: str | None, today: date) -> tuple[str, date | None]:
    if not deadline:
        return "상시채용", None
    try:
        dl = date.fromisoformat(deadline)
    except ValueError:
        return deadline, None
    n = (dl - today).days
    return ("D-DAY" if n == 0 else f"D-{n}" if n > 0 else "마감"), dl


# ---------- 그리기 도우미 ----------

def _header(d: ImageDraw.ImageDraw, left: str, right: str):
    d.text((PAD, 90), left, font=font(30, "SemiBold"), fill=MUTED, anchor="lm")
    d.text((W - PAD, 90), right, font=font(30, "SemiBold"), fill=MUTED, anchor="rm")


def _marked(d: ImageDraw.ImageDraw, x, y, text, f, fill=INK):
    """형광펜 칠한 제목 한 줄."""
    bb = d.textbbox((x, y), text, font=f)
    h = bb[3] - bb[1]
    d.rectangle([bb[0] - 10, bb[3] - h * 0.42, bb[2] + 10, bb[3] + 10], fill=MARK)
    d.text((x, y), text, font=f, fill=fill)


def _short_loc(loc: str | None) -> str:
    if not loc:
        return "공고 참고"
    parts = [x.strip() for x in loc.replace(">", " ").split(",") if x.strip()]
    if not parts:
        return "공고 참고"
    return parts[0][:10] + (f" 외 {len(parts) - 1}곳" if len(parts) > 1 else "")


def _is_urgent(label: str) -> bool:
    return label == "D-DAY" or (label.startswith("D-") and label[2:].isdigit() and int(label[2:]) <= 3)


# ---------- 카드 ----------

def cover(jobs: list[Job], today: date, total: int) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _header(d, BRAND, f"{today.month}.{today.day:02d}")

    t = font(128, "Title")
    d.text((PAD, 250), "오늘의", font=t, fill=INK)
    _marked(d, PAD, 400, "탈임상 공고", t)

    num = f"{len(jobs)}건"
    d.text((PAD, 590), num, font=font(250, "Title"), fill=INK)

    counts = [f"{c} {sum(1 for j in jobs if j.category == c)}" for c in CATEGORIES if any(j.category == c for j in jobs)]
    d.text((PAD, 900), "  ·  ".join(counts), font=font(42, "Bold"), fill=SUB)

    orgs = []
    for j in jobs:
        o = j.org.replace("(주)", "").strip()
        if o not in orgs:
            orgs.append(o)
    preview = ", ".join(orgs[:3]) + (" 외" if len(orgs) > 3 else "")
    for i, line in enumerate(wrap(d, preview, font(34, "Medium"), W - PAD * 2, 2)):
        d.text((PAD, 975 + i * 50), line, font=font(34, "Medium"), fill=MUTED)

    d.text((PAD, H - 100), "넘겨서 확인하기 →", font=font(36, "Bold"), fill=INK, anchor="lm")
    return img


def job_card(job: Job, today: date, idx: int, total: int) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _header(d, f"{idx - 1:02d}  {SUBCATEGORIES[subcat(job)][1]}", f"{idx} / {total}")

    # 기관명 + 직무명(형광펜)
    y = 190
    t = font(92, "Title")
    for line in wrap(d, job.org.replace("(주)", "").strip(), t, W - PAD * 2, 2):
        d.text((PAD, y), line, font=t, fill=INK)
        y += 118
    role_lines = wrap(d, job.job_role or job.title, t, W - PAD * 2 - 20, 2)
    for line in role_lines:
        _marked(d, PAD, y, line, t)
        y += 118

    # 마감
    y += 30
    label, dl = d_label(job.deadline, today)
    dtxt = label + (f"  ·  {dl.month}월 {dl.day}일 마감" if dl else "")
    d.text((PAD, y), dtxt, font=font(44, "ExtraBold"), fill=RED if _is_urgent(label) else INK)
    y += 90

    # 근무지 / 고용형태
    for k, v in (("근무지", _short_loc(job.location)), ("고용형태", (job.employment_type or "공고 참고").split(",")[0])):
        d.text((PAD, y), k, font=font(36, "Medium"), fill=MUTED)
        d.text((PAD + 190, y), v, font=font(36, "SemiBold"), fill=INK)
        y += 60

    d.line([(PAD, y + 30), (W - PAD, y + 30)], fill=LINE, width=3)
    y += 75

    # 요약 + 지원 자격 (남은 공간에 맞춰 줄 수 조절)
    bottom = H - 150
    reqs = job.requirements[:3]
    req_h = lambda n: (60 + 56 * n) if n else 0  # noqa: E731
    while reqs and y + 2 * 54 + 30 + req_h(len(reqs)) > bottom:
        reqs = reqs[:-1]
    sum_f = font(35, "Regular")
    max_lines = max(1, min(4, (bottom - y - 30 - req_h(len(reqs))) // 54))
    for line in wrap(d, job.summary or "", sum_f, W - PAD * 2, max_lines):
        d.text((PAD, y), line, font=sum_f, fill=SUB)
        y += 54
    if reqs:
        y += 30
        d.text((PAD, y), "지원 자격", font=font(34, "Bold"), fill=INK)
        y += 60
        for r in reqs:
            d.text((PAD, y), "·", font=font(36, "Bold"), fill=INK)
            d.text((PAD + 30, y), wrap(d, r, font(34, "Medium"), W - PAD * 2 - 30, 1)[0], font=font(34, "Medium"), fill=SUB)
            y += 56

    d.text((W / 2, H - 80), "원문 링크는 프로필에서 확인하세요", font=font(28, "Medium"), fill=MUTED, anchor="mm")
    return img


def summary(jobs: list[Job], today: date, total: int) -> Image.Image:
    """마지막 장: 전체 공고 한눈에 정리 (마감 빠른 순)."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _header(d, BRAND, f"{total} / {total}")
    _marked(d, PAD, 160, "한눈에 정리", font(96, "Title"))

    rows = sorted(jobs, key=lambda j: j.deadline or "9999")
    top, bottom = 330, H - 200
    max_rows = 18
    extra = 0
    if len(rows) > max_rows:
        extra = len(rows) - (max_rows - 1)
        rows = rows[: max_rows - 1]
    n = len(rows) + (1 if extra else 0)
    row_h = min(92, (bottom - top) / max(n, 1))
    fs = max(26, min(36, int(row_h * 0.46)))
    f_d, f_org, f_role, f_date = font(fs, "ExtraBold"), font(fs, "Bold"), font(fs, "Medium"), font(fs, "SemiBold")
    d_w = d.textlength("D-DAY", font=f_d) + 28
    date_w = d.textlength("12/31", font=f_date)

    y = top
    for j in rows:
        label, dl = d_label(j.deadline, today)
        cy = y + row_h / 2
        d.text((PAD, cy), label if dl else "상시", font=f_d, fill=RED if _is_urgent(label) else INK, anchor="lm")
        org = j.org.replace("(주)", "").strip()
        x = PAD + d_w
        room = W - PAD - date_w - 30 - x
        org_txt = wrap(d, org, f_org, room * 0.62, 1)[0]
        d.text((x, cy), org_txt, font=f_org, fill=INK, anchor="lm")
        x2 = x + d.textlength(org_txt, font=f_org) + 16
        if j.job_role and room - (x2 - x) > 60:
            d.text((x2, cy), wrap(d, j.job_role, f_role, room - (x2 - x), 1)[0], font=f_role, fill=MUTED, anchor="lm")
        if dl:
            d.text((W - PAD, cy), f"{dl.month}/{dl.day}", font=f_date, fill=SUB, anchor="rm")
        y += row_h
        d.line([(PAD, y), (W - PAD, y)], fill=LINE, width=2)
    if extra:
        d.text((PAD, y + row_h / 2), f"외 {extra}건은 블로그에서 확인하세요", font=f_role, fill=MUTED, anchor="lm")

    d.text((PAD, H - 140), "저장해두고 마감 놓치지 마세요", font=font(40, "Title"), fill=INK, anchor="lm")
    d.text((PAD, H - 82), "원문 링크는 프로필에서" + (f"  ·  @{HANDLE}" if HANDLE else ""), font=font(30, "Medium"), fill=MUTED, anchor="lm")
    return img


def render_all(jobs: list[Job], today: date, out_dir: Path, limit: int = 8) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    # 카테고리별로 번갈아 뽑아 한 분야만 카드를 차지하지 않게 함 (마감 빠른 순 유지)
    queues = {c: [j for j in jobs if j.category == c] for c in CATEGORIES}
    picked: list[Job] = []
    while len(picked) < limit and any(queues.values()):
        for c in CATEGORIES:
            if queues[c] and len(picked) < limit:
                picked.append(queues[c].pop(0))
    order = list(CATEGORIES)
    picked.sort(key=lambda j: (order.index(j.category), j.deadline or "9999"))

    total = len(picked) + 2
    images = [cover(jobs, today, total)]
    images += [job_card(j, today, i, total) for i, j in enumerate(picked, start=2)]
    images.append(summary(jobs, today, total))
    paths = []
    for i, im in enumerate(images):
        p = out_dir / f"card-{i:02d}.jpg"
        im.save(p, quality=93)
        paths.append(p)
    return paths


# ---------- 블로그 썸네일 (1080x1080): 기관·직무·마감·근무지·고용형태만 ----------
WEEK = "월화수목금토일"


def thumb(org: str, role: str, deadline: str | None, deadline_time: str | None, loc: str, emp: str) -> Image.Image:
    S, P = 1080, 90
    img = Image.new("RGB", (S, S), BG)
    d = ImageDraw.Draw(img)
    for size in (100, 90, 80, 72, 64):
        t = font(size, "Title")
        org_l = wrap(d, org, t, S - P * 2, 2)
        role_l = wrap(d, role, t, S - P * 2 - 20, 2)
        if len(org_l) + len(role_l) <= 4 and not any(x.endswith("…") for x in org_l + role_l):
            break
    y, lh = 130, int(size * 1.28)
    for x in org_l:
        d.text((P, y), x, font=t, fill=INK)
        y += lh
    for x in role_l:
        _marked(d, P, y, x, t)
        y += lh
    if deadline:
        dt = date.fromisoformat(deadline)
        dl = f"{dt.month}.{dt.day} ({WEEK[dt.weekday()]})" + (f" {deadline_time}" if deadline_time else "")
    else:
        dl = "상시 (채용 시 마감)"
    rows = [("마감", dl, RED), ("근무지", loc, INK), ("고용형태", emp, INK)]
    y = S - 130 - 3 * 92
    d.line([(P, y - 40), (S - P, y - 40)], fill=LINE, width=3)
    for k, v, c in rows:
        d.text((P, y + 34), k, font=font(38, "Medium"), fill=MUTED, anchor="lm")
        d.text((P + 220, y + 34), wrap(d, v, font(48, "Bold"), S - P * 2 - 220, 1)[0], font=font(48, "Bold"), fill=c, anchor="lm")
        y += 92
    return img


# ---------- 인스타 게시물 (공고 1개 = 1장, 1080x1350): 파스텔 + 형광펜 ----------
# (배경, 형광펜·장식, 포인트색, 칩 이름) — 주로 나오는 기업·공공이 분홍·노랑
IG_PAL = {
    "기업": ("#FDE1E4", "#FFC2CB", "#E0556D", "기업"),
    "공공": ("#FFF1C9", "#FFE07A", "#E08A1E", "공공기관"),
    "연구": ("#DCEEFB", "#B3DAF7", "#2F86C8", "임상연구"),
    "학교": ("#DDF0E6", "#B8E6CF", "#2E9E6E", "학교 보건실"),
    "기타": ("#EEEBE4", "#DCD5C8", "#857760", "기타"),
}


def _pal(job: Job) -> tuple:
    """(배경, 무늬, 강조색, 칩 글자): 색은 큰 분류(공공=노랑 등), 칩 글자는 세부 분류(보험심사 등)."""
    cat, chip = SUBCATEGORIES[subcat(job)]
    bg, mark, pt, _ = IG_PAL.get(cat, IG_PAL["기타"])
    return bg, mark, pt, chip


SUMMARY_PAL = ("#E6E3FA", "#CFC7FF", "#6C5CE0")  # 총정리 글 전용 보라
IG_SOURCE = {"alio": "잡알리오", "sen": "서울시교육청 교육일자리포털", "goe": "경기도교육청 구인정보",
             "gojobs": "나라일터", "konect": "KoNECT 구인게시판", "work24": "고용24", "incruit": "인크루트", "nursevillage": "널스빌리지", "nurscape": "너스케입", "kaohn": "직업건강협회", "hongseong": "홍성군 고시공고", "site": "기관 채용 홈페이지", "saramin": "사람인"}


def _ig_source(job: Job) -> str:
    """카드 아래 '출처': 찾기 용도 사이트(너스케입·인크루트 등)나 고용24에서 찾았어도 링크가 원문이면 원문 기준 (사용자 12/17)."""
    if job.source in ("nurscape", "incruit", "navercafe", "nursevillage", "work24"):
        from .blog import BOARDS
        u = job.url or ""
        name = next((v for k, v in BOARDS.items() if k in u), None)
        if name in ("너스케입", "인크루트", "네이버 카페", "널스빌리지"):
            return ""
        return name or "기관 채용 홈페이지"
    return IG_SOURCE.get(job.source) or str((job.extra or {}).get("source_name") or "")


def _sparkle(d: ImageDraw.ImageDraw, x: float, y: float, r: float, col: str) -> None:
    import math
    pts = []
    for i in range(8):
        a = math.pi / 4 * i - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.32
        pts.append((x + rr * math.cos(a), y + rr * math.sin(a)))
    d.polygon(pts, fill=col)


def _title_block(d: ImageDraw.ImageDraw, job: Job, X: int, y: int, maxw: int, big: int, mark: str, pt: str) -> int:
    """기관·부서·직무는 같은 크기(첫 줄 형광펜), 고용형태·채용만 포인트색으로 구분. 끝난 y를 돌려줌."""
    from .blog import _emp, _org
    role = job.job_role or "간호사"
    emp = "" if "강사" in role else _emp(job)
    if emp and emp in role:
        emp = ""
    # 제목체(Black Han Sans)에 가운뎃점(·)이 없어 빈칸처럼 보임 → '/'로 표시
    segs = [x.replace("·", "/ ").replace("ㆍ", "/ ") for x in (_org(job), job.department or "", role) if x]
    for size in (big, int(big * 0.9), int(big * 0.8), int(big * 0.72), int(big * 0.65)):
        ft = font(size, "Title")
        lines: list[str] = []
        for sg in segs:
            lines += wrap(d, sg, ft, maxw, 3)
        words_fit = all(d.textlength(w, font=ft) <= maxw for sg in segs for w in sg.split())   # 단어 중간에서 줄이 끊기지 않게
        if len(lines) <= 4 and words_fit:
            break
    lines = lines[:4]
    for i, ln in enumerate(lines):
        if i == 0:
            tw = d.textlength(ln, font=ft)
            d.rounded_rectangle((X - 8, y + size * 0.55, X + tw + 8, y + size * 1.05), 12, fill=mark)
        d.text((X, y), ln, font=ft, fill="#1E1E1E"); y += int(size * 1.25)
    # 고용형태 줄: 괄호 설명은 빼고 짧게, 그래도 길면 글씨를 줄여 한 줄에 맞춤
    short = re.sub(r"\s*\([^)]*\)?", "", emp or "").strip()
    if "임기제" in short:
        short = "임기제공무원"
    line = " ".join(f"{short} 채용".split())
    esz = int(size * 0.62)
    while esz > 26 and d.textlength(line, font=font(esz, "ExtraBold")) > maxw:
        esz -= 2
    d.text((X, y + 6), line, font=font(esz, "ExtraBold"), fill=pt)
    return y + int(size * 0.9)


def ig_post(job: Job, today: date, h: int = H) -> Image.Image:
    """h=1350 인스타 표지, h=1080 블로그 썸네일(정사각형)."""
    sq = h < H
    from .blog import _emp, _org  # 순환 import 방지
    bg, mark, pt, lab = _pal(job)
    role = job.job_role or ""
    emp = "" if "강사" in role else _emp(job)
    segs = [_org(job), job.department or "", " ".join(f"{role} {emp if emp not in role else ''} 채용".split())]
    segs = [s for s in segs if s]
    dl = date.fromisoformat(job.deadline) if job.deadline else None
    left = (dl - today).days if dl else None
    when = f"~{dl.month}/{dl.day}({WEEK[dl.weekday()]})" if dl else "상시 채용"
    dd = ("D-DAY" if left == 0 else f"D-{left}") if dl else "상시"
    loc = (job.location or "").split(",")[0].replace("특별시", "").replace("광역시", "").strip()

    img = Image.new("RGB", (W, h), bg)
    d = ImageDraw.Draw(img)
    for i in range(0, W + 80, 120):  # 물방울 무늬
        for j in range(0, h + 80, 120):
            if (i // 120 + j // 120) % 2 == 0:
                d.ellipse((i - 7, j - 7, i + 7, j + 7), fill=mark)
    x0, y0, x1, y1 = (80, 100, W - 80, h - 130) if sq else (80, 150, W - 80, H - 150)
    d.rounded_rectangle((x0, y0 + 12, x1, y1 + 12), 56, fill=mark)
    d.rounded_rectangle((x0, y0, x1, y1), 56, fill="white")
    # 칩: 카테고리 / 지역
    f = font(38, "Bold")
    cx = x0 + 70
    for txt, fill, col in ((lab, pt, "white"), (loc, bg, pt)):
        if not txt:
            continue
        tw = d.textlength(txt, font=f)
        d.rounded_rectangle((cx, y0 + 70, cx + tw + 52, y0 + 136), 33, fill=fill)
        d.text((cx + 26, y0 + 103), txt, font=f, fill=col, anchor="lm")
        cx += tw + 52 + 16
    # 제목: 기관(작게) / 직무(크게) / 고용형태
    _title_block(d, job, x0 + 70, y0 + (190 if sq else 220), x1 - x0 - 140, 84 if sq else 96, mark, pt)
    _sparkle(d, x1 - 95, y0 + 210, 26, mark)
    _sparkle(d, x1 - 140, y0 + 260, 14, mark)
    # 마감: 날짜 + D-day 스티커 (3일 이내면 '마감임박' 꼬리표)
    scx, scy, r = x1 - 150, y1 - 170, (100 if sq else 112)
    d.ellipse((scx - r + 8, scy - r + 10, scx + r + 8, scy + r + 10), fill=mark)
    d.ellipse((scx - r, scy - r, scx + r, scy + r), fill=pt)
    d.text((scx, scy - 4), dd, font=font(68 if len(dd) <= 4 else 56, "Title"), fill="white", anchor="mm")
    if left is not None and left <= 3:
        ft2 = font(30, "ExtraBold")
        tw = d.textlength("마감임박", font=ft2)
        d.rounded_rectangle((scx - tw / 2 - 20, scy - r - 30, scx + tw / 2 + 20, scy - r + 18), 24, fill="#1E1E1E")
        d.text((scx, scy - r - 6), "마감임박", font=ft2, fill="white", anchor="mm")
    label = "접수 마감" + (f" {job.deadline_time}까지" if job.deadline_time else "")
    d.text((x0 + 70, y1 - 225), label, font=font(36, "SemiBold"), fill="#8C8C8C")
    d.text((x0 + 70, y1 - 175), when, font=font(70, "ExtraBold"), fill="#1E1E1E")
    src = _ig_source(job)
    d.text((W / 2, h - 65 if sq else H - 85), BRAND + (f"  ·  출처 {src}" if src else ""), font=font(30, "SemiBold"), fill=pt, anchor="mm")
    return img


def ig_posts(jobs: list[Job], today: date, out_dir: Path) -> list[list[Path]]:
    """블로그 글로 고른 공고마다 인스타 게시물 1개 (ig-01-1.jpg 표지, ig-01-2.jpg … 상세)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("ig-*.jpg"):  # 다시 만들 때 남은 예전 장 정리
        old.unlink()
    posts = []
    for n, j in enumerate(jobs, start=1):
        paths = []
        for k, im in enumerate(ig_slides(j, today), start=1):
            pth = out_dir / f"ig-{n:02d}-{k}.jpg"
            im.save(pth, quality=93)
            paths.append(pth)
        posts.append(paths)
    return posts


# ---------- 인스타 상세 장 (표지 뒤에 넘겨보는 장) ----------
def _ig_frame(job: Job):
    bg, mark, pt, lab = _pal(job)
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    for i in range(0, W + 80, 120):
        for j in range(0, H + 80, 120):
            if (i // 120 + j // 120) % 2 == 0:
                d.ellipse((i - 7, j - 7, i + 7, j + 7), fill=mark)
    box = (80, 110, W - 80, H - 150)
    d.rounded_rectangle((box[0], box[1] + 12, box[2], box[3] + 12), 56, fill=mark)
    d.rounded_rectangle(box, 56, fill="white")
    return img, d, box, (bg, mark, pt)


def _ig_footer(d, job, pal, page: int, total: int) -> None:
    src = _ig_source(job)
    d.text((W / 2, H - 85), BRAND + (f"  ·  출처 {src}" if src else ""), font=font(30, "SemiBold"), fill=pal[2], anchor="mm")
    d.text((W - 110, 160), f"{page}/{total}", font=font(30, "Bold"), fill="#B0B0B0", anchor="ra")


def _ig_heading(d, x, y, text, pal) -> int:
    ft = font(64, "Title")
    tw = d.textlength(text, font=ft)
    d.rounded_rectangle((x - 8, y + 36, x + tw + 8, y + 70), 10, fill=pal[1])
    d.text((x, y), text, font=ft, fill="#1E1E1E")
    return y + 120


def _ig_page(job: Job, sections: list[tuple[str, list[tuple[str, str]]]], compact: bool = False):
    """한 장에 섹션 여러 개. 공간이 모자라면 남은 항목은 생략 (자세한 건 블로그)."""
    img, d, box, pal = _ig_frame(job)
    fv, fl = (font(42, "SemiBold"), font(38, "Bold")) if compact else (font(50, "SemiBold"), font(42, "Bold"))
    LH, GAP = (56, 22) if compact else (68, 40)
    x0, ylim = box[0] + 70, box[3] - (30 if compact else 60)
    maxw = box[2] - box[0] - 140
    y = box[1] + 110
    for si, (title, rows) in enumerate(sections):
        if si:
            y += 12 if compact else 40
        first = wrap(d, rows[0][1], fv, maxw - (200 if rows[0][0] else 44), 4) if rows else []
        if y + (100 if compact else 120) + len(first) * LH > ylim:
            break
        y = _ig_heading(d, x0, y, title, pal) - (20 if compact else 0)
        for label, val in rows:
            tx = x0 + (200 if label else 44)
            lines = wrap(d, val, fv, maxw - (tx - x0), 4)
            if y + len(lines) * LH > ylim:
                break
            if label:
                d.text((x0, y + 6), label, font=fl, fill=pal[2])
            else:
                d.ellipse((x0 + 4, y + 24, x0 + 24, y + 44), fill=pal[1])
            for ln in lines:
                d.text((tx, y), ln, font=fv, fill="#2A2A2A"); y += LH
            y += GAP
    return img, d, pal


def ig_slides(job: Job, today: date) -> list[Image.Image]:
    """표지 / 근무 조건 / 지원 자격·우대 / (주요 업무) / 한줄 TIP + 블로그에 있는 것.
    판단에 필요한 정보는 인스타에 충분히, 지원 링크·전형·복리후생은 블로그로."""
    from .blog import _org
    from .blog import _emp
    emp = _emp(job) or job.employment_type or ""
    career = str((job.extra or {}).get("recrutSeNm") or "")
    cond = [(k, v) for k, v in (
        ("급여", job.salary or ""), ("근무", job.work_hours or ""), ("계약", job.contract_period or ""),
        ("고용", emp), ("경력", career), ("근무지", job.address or job.location or ""),
        ("인원", job.headcount or ""), ("학력", job.education or "")) if v]
    cond += [("", x) for x in (job.salary_detail or [])[:2]]
    qual = [("", q) for q in (job.qualifications or job.requirements or [])[:5]]
    pref = [("", q) for q in (job.preferred or [])[:3]]
    duties = [("", q) for q in (job.duties or [])[:6]]
    pages = []
    if len(cond) <= 3:  # 조건이 적으면 자격과 한 장에
        pages.append(_ig_page(job, [(t, r) for t, r in (("근무 조건", cond), ("지원 자격", qual), ("우대 사항", pref)) if r], compact=True))
    else:
        pages.append(_ig_page(job, [("근무 조건", cond)]))
        if qual or pref:
            pages.append(_ig_page(job, [(t, r) for t, r in (("지원 자격", qual), ("우대 사항", pref)) if r]))
    if len(duties) >= 2:
        pages.append(_ig_page(job, [("주요 업무", duties)]))
    # 마지막 장: 한줄 TIP + 블로그에 정리된 것
    img, d, box, pal = _ig_frame(job)
    x0 = box[0] + 70
    y = _ig_heading(d, x0, box[1] + 110, "한줄 TIP", pal)
    tip = job.ig_tip or (job.summary or "").split(". ")[0]
    for ln in wrap(d, tip, font(50, "Bold"), box[2] - box[0] - 140, 5):
        d.text((x0, y), ln, font=font(50, "Bold"), fill="#1E1E1E"); y += 76
    on_blog = [x for x, v in (("지원 링크", True), ("전형 절차", job.process), ("복리후생", job.benefits),
                              ("급여 세부", job.salary_detail), ("직무 상세", job.duties)) if v][:4]
    key = _org(job).split()[-1] if _org(job) else ""
    bx0, bx1, by1 = x0, box[2] - 70, box[3] - 70
    by0 = by1 - 290
    d.rounded_rectangle((bx0, by0, bx1, by1), 36, fill=pal[0])
    cxm = (bx0 + bx1) / 2
    d.text((cxm, by0 + 58), "블로그에서 더 볼 수 있어요", font=font(36, "SemiBold"), fill="#777", anchor="mm")
    def fit(txt, size, weight, maxw):
        while size > 26 and d.textlength(txt, font=font(size, weight)) > maxw:
            size -= 2
        return font(size, weight)
    checks = "   ".join("✓ " + x for x in on_blog)
    d.text((cxm, by0 + 128), checks, font=fit(checks, 40, "Bold", bx1 - bx0 - 80), fill="#1E1E1E", anchor="mm")
    d.line((bx0 + 60, by0 + 185, bx1 - 60, by0 + 185), fill=pal[1], width=3)
    cta = "프로필 링크에서 바로 확인하세요"
    d.text((cxm, by0 + 238), cta, font=fit(cta, 40, "ExtraBold", bx1 - bx0 - 80), fill=pal[2], anchor="mm")
    _sparkle(d, box[2] - 95, box[1] + 150, 26, pal[1])
    pages.append((img, d, pal))
    total = len(pages) + 1
    out = [ig_post(job, today)]
    for n, (img, d, pal) in enumerate(pages, start=2):
        _ig_footer(d, job, pal, n, total)
        out.append(img)
    return out


def blog_thumb(job: Job, today: date) -> Image.Image:
    """블로그 목록용 정사각형 썸네일: 인스타 표지와 같은 색·형광펜, 목록 크기에서도 읽히게 제목을 크게."""
    from .blog import _emp, _org
    S = 1080
    bg, mark, pt, lab = _pal(job)
    role = job.job_role or ""
    emp = "" if "강사" in role else _emp(job)
    segs = [s for s in (_org(job), job.department or "", " ".join(f"{role} {emp if emp not in role else ''} 채용".split())) if s]
    dl = date.fromisoformat(job.deadline) if job.deadline else None
    img = Image.new("RGB", (S, S), bg)
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = 50, 50, S - 50, S - 50
    d.rounded_rectangle((x0, y0 + 10, x1, y1 + 10), 48, fill=mark)
    d.rounded_rectangle((x0, y0, x1, y1), 48, fill="white")
    X = x0 + 70
    # 제목 묶음 높이를 재서 위쪽 영역 가운데에 배치
    probe = ImageDraw.Draw(Image.new("RGB", (S, S)))
    avail = (y1 - 190 - 30) - (y0 + 160)
    for big in (112, 100, 90, 80, 72):
        hgt = _title_block(probe, job, X, 0, x1 - X - 60, big, mark, pt)
        if hgt <= avail:
            break
    top = y0 + 160 + max(0, (avail - hgt) // 2)
    _title_block(d, job, X, top, x1 - X - 60, big, mark, pt)
    _sparkle(d, x1 - 90, y0 + 90, 30, mark)
    fc = font(44, "Bold")
    cw = d.textlength(lab, font=fc)
    d.rounded_rectangle((X - 6, y0 + 60, X + cw + 46, y0 + 132), 36, fill=pt)
    d.text((X + 20, y0 + 96), lab, font=fc, fill="white", anchor="lm")
    # 하단: 마감일(크게) + 지역
    when = f"~{dl.month}/{dl.day}({WEEK[dl.weekday()]})" if dl else "상시 채용"
    loc = (job.location or "").split(",")[0].replace("특별시", "").replace("광역시", "").strip()
    fb = font(76, "ExtraBold")
    tw = d.textlength(when, font=fb)
    by = y1 - 190
    d.rounded_rectangle((X - 10, by, X + tw + 50, by + 120), 60, fill=pt)
    d.text((X + 20, by + 60), when + " 마감", font=fb, fill="white", anchor="lm") if False else d.text((X + 20, by + 60), when, font=fb, fill="white", anchor="lm")
    left = (dl - today).days if dl else None
    if left is not None:
        dd = "D-DAY" if left == 0 else f"D-{left}"
        d.text((x1 - 70, by + 60), dd, font=font(96, "Title"), fill="#E5383B" if left <= 3 else pt, anchor="rm")
    if loc:
        lw = d.textlength(loc, font=font(44, "Bold"))
        lx = X + d.textlength(lab, font=font(44, "Bold")) + 66
        d.rounded_rectangle((lx, y0 + 60, lx + lw + 52, y0 + 132), 36, fill=bg)
        d.text((lx + 26, y0 + 96), loc, font=font(44, "Bold"), fill=pt, anchor="lm")
    return img


def summary_thumb(today: date, total: int, counts: list[tuple[str, int]], soon: int, height: int = 1080) -> Image.Image:
    """'진행 중 공고 전체 정리' 글 썸네일(1080x1080) / 인스타 총정리 표지(height=1350): 보라색 + 분야별 색 칩."""
    S = 1080
    bg, mark, pt = SUMMARY_PAL
    img = Image.new("RGB", (S, height), bg)
    d = ImageDraw.Draw(img)
    tall = height > S
    # 4:5 표지는 뒤쪽 목록 장과 같은 카드 크기
    x0, y0, x1, y1 = (60, 70, S - 60, height - 110) if tall else (50, 50, S - 50, S - 50)
    d.rounded_rectangle((x0, y0 + 10, x1, y1 + 10), 48, fill=mark)
    d.rounded_rectangle((x0, y0, x1, y1), 48, fill="white")
    X = x0 + 70
    fc = font(44, "Bold")
    lab = f"{today.month}/{today.day} 기준"
    cw = d.textlength(lab, font=fc)
    d.rounded_rectangle((X - 6, y0 + 60, X + cw + 46, y0 + 132), 36, fill=pt)
    d.text((X + 20, y0 + 96), lab, font=fc, fill="white", anchor="lm")
    _sparkle(d, x1 - 90, y0 + 90, 30, mark)
    t = font(112, "Title")
    y = y0 + 190
    for i, ln in enumerate(("탈임상 간호사", "채용공고 총정리")):
        if i == 1:
            tw = d.textlength(ln, font=t)
            d.rounded_rectangle((X - 8, y + 112 * 0.55, X + tw + 8, y + 112 * 1.05), 12, fill=mark)
        d.text((X, y), ln, font=t, fill="#1E1E1E"); y += 140
    d.text((X, y + 10), f"진행 중 {total}건", font=font(70, "ExtraBold"), fill=pt)
    if tall:   # 늘어난 공간: 안내 한 줄 + 아래 출처 줄 (목록 장과 같은 위치)
        d.text((X, y + 140), "마감 임박 순 · 분야별로 정리했습니다", font=font(40, "SemiBold"), fill=MUTED)
        d.text((X, y + 200), "옆으로 넘겨서 전체 목록 보기  →", font=font(40, "SemiBold"), fill=MUTED)
        d.text((S / 2, height - 55), "탈임상 채용노트  ·  전체 목록·링크는 프로필 링크(블로그)", font=font(30, "SemiBold"), fill=pt, anchor="mm")
    # 분야별 칩 (카테고리 색)
    names = {"기업": "기업", "공공": "공공", "연구": "연구", "학교": "학교", "기타": "기타"}
    cx, cy = X, y1 - 250
    fchip = font(42, "Bold")
    for k, v in counts:
        if not v:
            continue
        c = IG_PAL.get(k, IG_PAL["기타"])
        txt = f"{names.get(k, k)} {v}"
        w = d.textlength(txt, font=fchip) + 52
        if cx + w > x1 - 60:
            break
        d.rounded_rectangle((cx, cy, cx + w, cy + 76), 38, fill=c[0])
        d.text((cx + 26, cy + 38), txt, font=fchip, fill=c[2], anchor="lm")
        cx += w + 14
    if soon:
        d.text((X, y1 - 120), f"3일 안에 마감 {soon}건", font=font(52, "ExtraBold"), fill="#E5383B", anchor="lm")
    return img


def picks_cover(jobs: list[Job], today: date) -> Image.Image:
    """인스타 피드 '오늘 블로그에 올라간 공고 모음' 표지(1080x1350): 기관 · 직무 · 근무지 · D-day 목록 (사용자 12/22)."""
    bg, mark, pt = SUMMARY_PAL
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = 60, 70, W - 60, H - 110
    d.rounded_rectangle((x0, y0 + 10, x1, y1 + 10), 48, fill=mark)
    d.rounded_rectangle((x0, y0, x1, y1), 48, fill="white")
    X = x0 + 70
    fc = font(44, "Bold")
    lab = f"{today.month}/{today.day}"
    cw = d.textlength(lab, font=fc)
    d.rounded_rectangle((X - 6, y0 + 60, X + cw + 46, y0 + 132), 36, fill=pt)
    d.text((X + 20, y0 + 96), lab, font=fc, fill="white", anchor="lm")
    _sparkle(d, x1 - 90, y0 + 90, 30, mark)
    t = font(92, "Title")
    y = y0 + 170
    for i, ln in enumerate(("오늘의", "탈임상 공고")):
        if i == 1:
            tw = d.textlength(ln, font=t)
            d.rounded_rectangle((X - 8, y + 92 * 0.55, X + tw + 8, y + 92 * 1.05), 12, fill=mark)
        d.text((X, y), ln, font=t, fill="#1E1E1E"); y += 116
    d.text((X, y + 6), f"블로그 정리글 {len(jobs)}건", font=font(50, "ExtraBold"), fill=pt)
    y += 100
    ROW, show = 104, 6 if len(jobs) > 6 else len(jobs)
    for j in jobs[:show]:
        c = _pal(j)
        left = (date.fromisoformat(j.deadline) - today).days if j.deadline else None
        dd = ("D-DAY" if left == 0 else f"D-{left}") if left is not None else "상시"
        urgent = left is not None and left <= 3
        d.rounded_rectangle((X - 10, y + 16, X + 142, y + 76), 30, fill="#E5383B" if urgent else c[2])
        d.text((X + 66, y + 46), dd, font=font(34, "ExtraBold"), fill="white", anchor="mm")
        org = re.sub(r"^\((재|사|주)\)|\(주\)|㈜", "", j.org).strip()
        fr = font(40, "Bold")
        while d.textlength(org, font=fr) > x1 - X - 240 and len(org) > 4:
            org = org[:-2]
        d.text((X + 170, y + 6), org, font=fr, fill="#1E1E1E")
        sub = " · ".join(x for x in (j.job_role or "", (j.location or "").split(",")[0]) if x)
        d.text((X + 170, y + 56), sub, font=font(30, "Medium"), fill="#7A7A7A")
        y += ROW
    if len(jobs) > show:
        d.text((X, y + 10), f"외 {len(jobs) - show}건", font=font(36, "Bold"), fill=MUTED)
    d.text((W / 2, H - 55), BRAND + "  ·  옆으로 넘겨 보기 → 자세한 조건은 프로필 링크(블로그)", font=font(28, "SemiBold"), fill=pt, anchor="mm")
    return img


# ---------- 인스타 스토리 (공고 1개 = 스토리 1장, 1080x1920) ----------
def ig_story(job: Job, today: date, header: str = "오늘의 탈임상 공고") -> Image.Image:
    bg, mark, pt, lab = _pal(job)
    img = Image.new("RGB", (W, 1920), bg)
    d = ImageDraw.Draw(img)
    for i in range(0, W + 80, 120):
        for j in range(0, 1920 + 80, 120):
            if (i // 120 + j // 120) % 2 == 0:
                d.ellipse((i - 7, j - 7, i + 7, j + 7), fill=mark)
    d.text((W / 2, 170), header, font=font(56, "Title"), fill=pt, anchor="mm")
    card = ig_post(job, today)                      # 1080x1350 표지를 가운데에
    img.paste(card.resize((972, 1215)), (54, 260))
    by = 1560
    d.rounded_rectangle((120, by, W - 120, by + 170), 85, fill="white")
    d.text((W / 2, by + 58), "자세한 조건 · 지원 링크는", font=font(40, "SemiBold"), fill="#666", anchor="mm")
    d.text((W / 2, by + 118), "프로필 링크(블로그)에서 확인", font=font(52, "ExtraBold"), fill=pt, anchor="mm")
    d.text((W / 2, 1830), BRAND, font=font(34, "SemiBold"), fill=pt, anchor="mm")
    return img


def deadline_stories(jobs: list[Job], due: date, blog_keys: set | None = None, per_page: int = 8) -> list[Image.Image]:
    """인스타 스토리: 총정리에 있는 공고 중 `due`(내일) 마감 전부를 한 장(많으면 여러 장) 목록으로 (사용자 12/10).
    블로그 글이 있는 공고는 '블로그 글' 표시. 자동 업로드는 링크 스티커를 못 붙이므로 블로그 총정리로 안내."""
    blog_keys = blog_keys or set()
    items = _dedupe([j for j in jobs if j.deadline == due.isoformat()])
    if not items:
        return []
    items.sort(key=lambda j: (j.key not in blog_keys, j.category or "", j.org))
    pages = [items[i:i + per_page] for i in range(0, len(items), per_page)]
    bg, mark, pt = SUMMARY_PAL
    out = []
    for pno, chunk in enumerate(pages, start=1):
        img = Image.new("RGB", (W, 1920), bg)
        d = ImageDraw.Draw(img)
        for i in range(0, W + 80, 120):
            for j in range(0, 1920 + 80, 120):
                if (i // 120 + j // 120) % 2 == 0:
                    d.ellipse((i - 7, j - 7, i + 7, j + 7), fill=mark)
        d.text((W / 2, 175), f"내일({due.month}/{due.day}) 마감", font=font(84, "Title"), fill=pt, anchor="mm")
        d.text((W / 2, 275), f"탈임상 공고 {len(items)}건 · 놓치지 마세요", font=font(46, "Bold"), fill="#1E1E1E", anchor="mm")
        if len(pages) > 1:
            d.text((W - 70, 70), f"{pno}/{len(pages)}", font=font(36, "Bold"), fill=pt, anchor="ra")
        x0, x1, y0, ROW = 60, W - 60, 360, 150
        y1 = y0 + 50 + ROW * len(chunk)
        d.rounded_rectangle((x0, y0 + 10, x1, y1 + 10), 48, fill=mark)
        d.rounded_rectangle((x0, y0, x1, y1), 48, fill="white")
        y = y0 + 25
        for k, j in enumerate(chunk):
            c = _pal(j)
            chip = c[3]
            fc = font(32, "ExtraBold")
            cw = d.textlength(chip, font=fc) + 40
            d.rounded_rectangle((x0 + 45, y + 22, x0 + 45 + cw, y + 74), 26, fill=c[0])
            d.text((x0 + 45 + cw / 2, y + 48), chip, font=fc, fill=c[2], anchor="mm")
            org = re.sub(r"^\((재|사|주)\)|\(주\)|㈜", "", j.org).strip()
            fr = font(44, "Bold")
            badge = j.key in blog_keys
            maxw = x1 - (x0 + 65 + cw) - (210 if badge else 50)
            while d.textlength(org, font=fr) > maxw and len(org) > 4:
                org = org[:-2]
            d.text((x0 + 65 + cw, y + 22), org, font=fr, fill="#1E1E1E")
            sub = " · ".join(x for x in (j.department or "", j.job_role or "", (j.location or "").split(",")[0]) if x)
            fs = font(34, "Medium")
            while d.textlength(sub, font=fs) > x1 - x0 - 110 and len(sub) > 4:
                sub = sub[:-2]
            d.text((x0 + 45, y + 92), sub, font=fs, fill="#7A7A7A")
            if badge:
                d.rounded_rectangle((x1 - 195, y + 24, x1 - 45, y + 72), 24, fill=pt)
                d.text((x1 - 120, y + 48), "블로그 글", font=font(28, "ExtraBold"), fill="white", anchor="mm")
            if k < len(chunk) - 1:
                d.line((x0 + 45, y + ROW - 4, x1 - 45, y + ROW - 4), fill="#F0EEF8", width=2)
            y += ROW
        by = max(y1 + 70, 1560)
        by = min(by, 1640)
        d.rounded_rectangle((120, by, W - 120, by + 170), 85, fill="white")
        d.text((W / 2, by + 58), "자세한 조건 · 지원 링크는", font=font(40, "SemiBold"), fill="#666", anchor="mm")
        d.text((W / 2, by + 118), "프로필 링크(블로그 총정리)에서", font=font(50, "ExtraBold"), fill=pt, anchor="mm")
        d.text((W / 2, 1860), BRAND, font=font(34, "SemiBold"), fill=pt, anchor="mm")
        out.append(img)
    return out


def _dedupe(jobs: list[Job]) -> list[Job]:
    """같은 기관·직무·근무지·마감일이 여러 날 수집된 경우 하나만."""
    seen, out = set(), []
    for j in jobs:
        # 제목까지 봄: 같은 공고가 여러 날 수집된 것만 합치고, 같은 기관의 다른 공고(대전/세종, 다른 공장 등)는 둘 다 남김
        k = (j.org, j.job_role, (j.location or "").split(",")[0], j.deadline, re.sub(r"[\W_]", "", j.title or ""))
        if k not in seen:
            seen.add(k); out.append(j)
    return out


# ---------- 인스타 피드: 진행 중 공고 총정리 카드 (1080x1350, 표지 + 목록 장) ----------
def roundup_cards(jobs: list[Job], today: date, per_page: int = 8, max_pages: int = 9) -> list[Image.Image]:
    bg, mark, pt = SUMMARY_PAL
    open_jobs = _dedupe(sorted([j for j in jobs if not j.deadline or j.deadline >= today.isoformat()], key=lambda j: j.deadline or "9999"))
    soon = sum(1 for j in open_jobs if j.deadline and (date.fromisoformat(j.deadline) - today).days <= 3)
    counts = [(c, sum(1 for j in open_jobs if j.category == c)) for c in CATEGORIES]
    out = [summary_thumb(today, len(open_jobs), counts, soon, height=H)]
    # 분야별로 묶고 각 분야 안에서 D-day 순 → 장마다 (분야 제목 + 줄) 배치
    names = {"기업": "기업 · 보건관리자", "공공": "공공기관 · 보건소", "연구": "임상연구 · CRC", "학교": "학교 보건실", "기타": "기타"}
    ROW, HEAD = 108, 96
    x0, y0, x1, y1 = 60, 70, W - 60, H - 110
    top, bottom = y0 + 150, y1 - 40

    def paginate(listed: list[Job]) -> list[list[tuple]]:
        items: list[tuple] = []
        for c in CATEGORIES:
            group = [j for j in listed if j.category == c]
            if group:
                items.append(("h", c, len(group)))
                items += [("r", j) for j in group]
        pages: list[list[tuple]] = [[]]
        y, cur_cat = top, None
        for it in items:
            need = HEAD if it[0] == "h" else ROW
            if it[0] == "h":
                cur_cat = it
                if y + HEAD + ROW > bottom:          # 제목만 덩그러니 남지 않게
                    pages.append([]); y = top
            elif y + ROW > bottom:
                pages.append([("h", cur_cat[1], cur_cat[2], True)]); y = top + HEAD
            pages[-1].append(it); y += need
        return [p for p in pages if p]

    # 인스타 한 게시물은 최대 10장(표지 1 + 목록 9) → 넘치면 마감이 먼 공고(상시 포함)부터 빼서 맞춤.
    # 빠진 공고는 마지막 장에 '외 N건은 블로그 총정리'로 안내 (블로그 총정리 글에는 전부 나감)
    listed = list(open_jobs)
    pages_items = paginate(listed)
    while len(pages_items) > max_pages and listed:
        listed.pop()                     # open_jobs 는 마감 빠른 순 정렬 → 맨 뒤가 가장 늦은(상시) 공고
        pages_items = paginate(listed)
    hidden = len(open_jobs) - len(listed)
    for pno, chunk in enumerate(pages_items, start=1):
        img = Image.new("RGB", (W, H), bg)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((x0, y0 + 10, x1, y1 + 10), 48, fill=mark)
        d.rounded_rectangle((x0, y0, x1, y1), 48, fill="white")
        d.text((x0 + 60, y0 + 55), "마감 임박 공고" if hidden else "진행 중 공고", font=font(58, "Title"), fill="#1E1E1E")
        d.text((x1 - 60, y0 + 70), f"{pno}/{len(pages_items)}", font=font(34, "Bold"), fill="#B0B0B0", anchor="ra")
        y = top
        for it in chunk:
            if it[0] == "h":
                c = IG_PAL.get(it[1], IG_PAL["기타"])
                label = names.get(it[1], it[1]) + (" (이어서)" if len(it) > 3 else f"  {it[2]}건")
                fl = font(40, "ExtraBold")
                tw = d.textlength(label, font=fl)
                d.rounded_rectangle((x0 + 50, y + 14, x0 + 50 + tw + 56, y + 78), 32, fill=c[0])
                d.text((x0 + 78, y + 46), label, font=fl, fill=c[2], anchor="lm")
                y += HEAD
                continue
            j = it[1]
            c = _pal(j)
            left = (date.fromisoformat(j.deadline) - today).days if j.deadline else None
            dd = ("D-DAY" if left == 0 else f"D-{left}") if left is not None else "상시"
            urgent = left is not None and left <= 3
            d.rounded_rectangle((x0 + 50, y + 14, x0 + 212, y + 78), 32, fill="#E5383B" if urgent else c[2])
            d.text((x0 + 131, y + 46), dd, font=font(36, "ExtraBold"), fill="white", anchor="mm")
            org = re.sub(r"^\((재|사|주)\)|\(주\)|㈜", "", j.org).strip()
            fr = font(42, "Bold")
            maxw = x1 - x0 - 330
            while d.textlength(org, font=fr) > maxw and len(org) > 4:
                org = org[:-2]
            d.text((x0 + 240, y + 8), org, font=fr, fill="#1E1E1E")
            sub = " · ".join(x for x in (j.job_role or "", (j.location or "").split(",")[0]) if x)
            d.text((x0 + 240, y + 60), sub, font=font(32, "Medium"), fill="#7A7A7A")
            if it is not chunk[-1]:
                d.line((x0 + 50, y + ROW - 6, x1 - 50, y + ROW - 6), fill="#F0EEF8", width=2)
            y += ROW
        foot = (f"외 {hidden}건 포함 전체 목록은 프로필 링크(블로그)" if hidden and pno == len(pages_items)
                else BRAND + "  ·  전체 목록·링크는 프로필 링크(블로그)")
        d.text((W / 2, H - 55), foot, font=font(30, "SemiBold"), fill=pt, anchor="mm")
        out.append(img)
    return out
