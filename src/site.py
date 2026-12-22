"""매일 확인용 웹페이지 생성 (GitHub Pages, docs/ 폴더).

- 네이버 블로그에 붙여넣을 글 (복사 버튼)
- 인스타 캡션 (복사 버튼)
- 카드뉴스 이미지 미리보기/다운로드
"""
from __future__ import annotations

import html
import re
import json
from datetime import date, timedelta
from pathlib import Path

from .models import CATEGORIES, Job
from .render import d_day
from .blog import SUMMARY_TAGS, SUMMARY_CATEGORY, blog_category, _emp, _org, blog_tags, picks, post_html, post_title, summary_html, summary_title
from .render import blog_thumb, summary_thumb, thumb

STYLE = """
:root{--bg:#f8fafc;--card:#fff;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--accent:#2563eb}
@media (prefers-color-scheme:dark){:root{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--line:#1e293b;--accent:#60a5fa}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,"Apple SD Gothic Neo","Noto Sans KR",sans-serif;line-height:1.6}
main{max-width:860px;margin:0 auto;padding:24px 16px 80px}h1{font-size:1.6rem;margin:.2em 0}
.box{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin:18px 0}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;justify-content:space-between}
button{background:var(--accent);color:#fff;border:0;border-radius:10px;padding:10px 16px;font-size:1rem;font-weight:600;cursor:pointer}
button.done{background:#16a34a}.muted{color:var(--muted);font-size:.9rem}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}.cards img{width:100%;border-radius:8px;border:1px solid var(--line)}
pre{white-space:pre-wrap;background:var(--bg);padding:12px;border-radius:8px;font-family:inherit;margin:8px 0 0}
#post,.post{background:#fff;color:#111;padding:16px;border-radius:8px;}
h2{font-size:1.2rem;margin:28px 0 4px}
a{color:var(--accent)}ul.days{padding-left:1.2em}
"""

SCRIPT = """
async function copyHtml(id, btn){
  const el=document.getElementById(id);
  try{await navigator.clipboard.write([new ClipboardItem({
    'text/html':new Blob([el.innerHTML],{type:'text/html'}),
    'text/plain':new Blob([el.innerText],{type:'text/plain'})})]);}
  catch(e){const r=document.createRange();r.selectNodeContents(el);const s=getSelection();s.removeAllRanges();s.addRange(r);document.execCommand('copy');s.removeAllRanges();}
  done(btn);}
async function copyText(id, btn){
  const t=document.getElementById(id).innerText;
  try{await navigator.clipboard.writeText(t);}catch(e){}
  done(btn);}
function done(btn){const o=btn.textContent;btn.textContent='복사됨 ✓';btn.classList.add('done');setTimeout(()=>{btn.textContent=o;btn.classList.remove('done')},1500);}
"""


def _e(s) -> str:
    return html.escape(str(s or ""))


def blog_title(jobs: list[Job], today: date) -> str:
    roles = []
    for j in jobs:
        if j.job_role and j.job_role not in roles:
            roles.append(j.job_role)
    return f"[{today.month}/{today.day}] 탈임상 간호사 채용 {len(jobs)}건 ({', '.join(roles[:3])} 외)"


def blog_html(jobs: list[Job], today: date) -> str:
    """네이버 블로그 에디터에 붙여넣었을 때 서식이 유지되는 단순 HTML."""
    out = [
        f"<p>안녕하세요! {today.month}월 {today.day}일 새로 올라온 <b>탈임상 간호사 채용공고 {len(jobs)}건</b>을 정리했어요.</p>",
        "<p>병원 밖에서 일하고 싶은 간호사분들께 도움이 되길 바랍니다 :)</p><p>&nbsp;</p>",
    ]
    for cat, meta in CATEGORIES.items():
        group = [j for j in jobs if j.category == cat]
        if not group:
            continue
        out.append(f"<h2>{meta['emoji']} {cat} ({len(group)}건)</h2>")
        for j in group:
            out.append(f"<h3>{_e(j.org)} · {_e(j.title)}</h3><ul>")
            out.append(f"<li><b>직무</b>: {_e(j.job_role)}</li>")
            out.append(f"<li><b>마감</b>: {_e(d_day(j.deadline, today))}</li>")
            if j.location:
                out.append(f"<li><b>지역</b>: {_e(j.location)}</li>")
            if j.employment_type:
                out.append(f"<li><b>고용형태</b>: {_e(j.employment_type)}</li>")
            out.append("</ul>")
            if j.summary:
                out.append(f"<p>{_e(j.summary)}</p>")
            if j.requirements:
                out.append("<p><b>자격요건</b><br>" + "<br>".join("· " + _e(r) for r in j.requirements) + "</p>")
            out.append(f'<p>👉 <a href="{_e(j.url)}">공고 원문 보기</a></p><p>&nbsp;</p>')
    out.append("<p>※ 공고 내용은 요약본이며, 지원 전 반드시 원문을 확인해주세요.</p>")
    tags = {"탈임상", "간호사채용", "간호사이직", "탈임상간호사"}
    for j in jobs:
        tags.update(t.replace(" ", "") for t in j.tags)
    # 해시태그는 본문에 넣지 않고 발행할 때 태그 칸에만 (사용자 12/6) — 작업실 #stg [태그 복사]
    return "\n".join(out)


def ig_caption(job: Job, today: date) -> str:
    """인스타 게시물 1개(공고 1개)용 캡션."""
    dl = d_day(job.deadline, today).split(" ·")[0]
    when = f"{int(job.deadline[5:7])}/{int(job.deadline[8:10])}" + (f" {job.deadline_time}" if job.deadline_time else "") if job.deadline else "상시"
    role = " ".join(x for x in (job.department, job.job_role) if x)
    import re
    lines = [f"📌 {re.sub(r'\s*\((~[\d/]+|상시)\)$', '', post_title(job))}", ""]
    lines.append(f"📍 근무지: {job.location or '공고 확인'}")
    lines.append(f"⏰ 마감: {when}까지 ({dl})")
    if job.salary:
        lines.append(f"💰 급여: {job.salary}")
    if job.work_hours:
        lines.append(f"🕘 근무: {job.work_hours}")
    if job.requirements:
        lines.append("✅ 자격: " + " / ".join(job.requirements[:3]))
    if job.ig_tip or job.summary:
        lines += ["", "💡 " + (job.ig_tip or job.summary)]
    lines += ["", "🔗 우대 사항·전형·지원 링크는 프로필 링크(블로그)에서", "💾 저장해두고 마감 체크", ""]
    tags = ["탈임상", "탈임상간호사", "간호사채용", "간호사이직", "간호사취업"]
    tags += [t.replace(" ", "") for t in (job.tags or [])][:6]
    lines.append(" ".join("#" + t for t in dict.fromkeys(tags)))
    return "\n".join(lines)


def picks_caption(jobs: list[Job], today: date) -> str:
    """인스타 피드 '오늘 블로그에 올라간 공고 모음' 캡션."""
    lines = [f"📌 {today.month}/{today.day} 오늘의 탈임상 공고 {len(jobs)}건", ""]
    for j in jobs:
        dl = d_day(j.deadline, today).split(" ·")[0] if j.deadline else "상시"
        role = " ".join(x for x in (j.department, j.job_role) if x)
        loc = (j.location or "").split(",")[0]
        lines.append(f"· {_org(j)} {role}" + (f" | {loc}" if loc else "") + f" ({dl})")
    lines += ["", "👉 옆으로 넘겨서 공고별 카드 보기", "🔗 급여·자격요건·지원 링크는 프로필 링크(블로그)에서", "💾 저장해두고 마감 체크", ""]
    tags = ["탈임상", "탈임상간호사", "간호사채용", "간호사이직", "간호사취업", "간호사채용공고"]
    subs = {"보건관리자": "보건관리자", "보험심사": "보험심사간호사", "임상연구": "CRC", "보건교사": "보건교사", "보건소/지자체": "보건소간호사", "공공기관": "공공기관채용"}
    tags += [subs[j.subcategory] for j in jobs if j.subcategory in subs]
    lines.append(" ".join("#" + t for t in dict.fromkeys(tags)))
    return "\n".join(lines)


def _job_rows(jobs: list[Job], show_role: bool = True) -> str:
    rows = []
    for j in sorted(jobs, key=lambda x: x.deadline or "9999"):
        link = j.extra.get("alio_url") or j.url or ""
        name = _e(j.org) + (f" · {_e(j.job_role)}" if show_role and j.job_role else "")
        dl = f"~{int(j.deadline[5:7])}/{int(j.deadline[8:10])}" if j.deadline else "-"
        title = f'<a href="{_e(link)}" target="_blank">{_e(j.title[:60])}</a>' if link else _e(j.title[:60])
        rows.append(f"<tr><td>{dl}</td><td><b>{name}</b><br><span class='muted'>{title}</span></td>"
                    f"<td>{_e(j.location or '')}</td><td class='muted' style='font-size:12px'>{_e(j.key)}</td></tr>")
    return ('<table style="width:100%;border-collapse:collapse;font-size:14px">'
            '<tr><th align=left>마감</th><th align=left>기관 · 공고</th><th align=left>근무지</th><th align=left>번호</th></tr>'
            + "".join(rows) + "</table>")


def roundup_caption(jobs: list[Job], today: date) -> str:
    """피드용 총정리 캡션."""
    from .render import _dedupe
    open_jobs = _dedupe(sorted([j for j in jobs if not j.deadline or j.deadline >= today.isoformat()], key=lambda j: j.deadline or "9999"))
    lines = [f"📋 {today.month}/{today.day} 기준 탈임상 간호사 채용공고 {len(open_jobs)}건", ""]
    for j in open_jobs[:12]:
        dl = d_day(j.deadline, today).split(" ·")[0] if j.deadline else "상시"
        lines.append(f"· {_org(j)} {j.job_role or ''} ({dl})")
    if len(open_jobs) > 12:
        lines.append(f"…외 {len(open_jobs) - 12}건")
    lines += ["", "🔗 전체 목록·원문 링크는 프로필 링크(블로그)에서", "💾 저장해두고 마감 체크", "",
              "#탈임상 #탈임상간호사 #간호사채용 #간호사이직 #간호사취업 #보건관리자 #보험심사간호사 #보건소간호사 #CRC #간호사채용공고"]
    return "\n".join(lines)


def place_query(j: Job) -> str:
    """네이버 지도 '장소' 검색어: 기관명 (네이버 장소 검색은 기관명이 가장 잘 맞음). 근무지가 여러 곳·전국이면 빈칸."""
    loc = j.location or ""
    if re.search(r"전국|외$|·|,|현장", loc) and not j.address:
        return ""
    org = re.sub(r"^\((재|사|주|의|학)\)|\(주\)|㈜|주식회사|\s*\(.*?\)$", "", j.org or "").strip()
    addr = re.sub(r"\s*\(.*$", "", j.address or "").strip()
    # 기관명으로 먼저 찾고, 안 나오면 주소로 (노트북 프로그램이 '|' 앞에서부터 차례로 검색)
    return " | ".join(x for x in (org, addr) if x)


def build_day(jobs: list[Job], today: date, docs: Path, card_paths: list[list[Path]], all_open: list[Job] | None = None, post_day: date | None = None,
              excluded: list[Job] | None = None) -> Path:
    day_dir = docs / today.isoformat()
    day_dir.mkdir(parents=True, exist_ok=True)
    title = blog_title(jobs, today)
    ig = []
    for n, (j, ps) in enumerate(zip(picks(jobs), card_paths), start=1):
        imgs = "".join(f'<a href="{p.name}" download><img src="{p.name}" alt="인스타 {n}-{k}" style="width:150px;border-radius:8px;border:1px solid var(--line);margin:0 6px 6px 0"></a>' for k, p in enumerate(ps, start=1))
        ig.append(f"""<div class="box"><div style="display:flex;flex-wrap:wrap">{imgs}</div>
<div><b>인스타 {n}. {_e(j.org)}</b> <span class="muted">({len(ps)}장 · 순서대로 올리세요)</span>
<pre id="ic{n}" style="margin:8px 0">{_e(ig_caption(j, post_day or today))}</pre>
<button onclick="copyText('ic{n}',this)">캡션 복사</button></div></div>""")
    ig_html = ""   # 인스타 영역은 아래(총정리 카드 생성 뒤)에서 만듦
    ig_job_html = ("<details><summary class='muted' style='cursor:pointer'>공고별 카드뉴스(예전 형식, 필요할 때만)</summary>" + "".join(ig) + "</details>") if ig else ""
    posts = []
    for n, j in enumerate(picks(jobs), start=1):
        role = " ".join(x for x in (j.department, j.job_role) if x)
        loc = (j.location or "").replace(",", " · ")
        emp_txt = _emp(j) + (" (상근)" if (j.work_hours or "").startswith("상근") else "")
        blog_thumb(j, post_day or today).save(day_dir / f"thumb-{n:02d}.png")  # 인스타 표지와 같은 색·형광펜
        tags = " ".join("#" + t for t in blog_tags(j))
        posts.append(f"""<div class="box"><div class="row"><b>글 {n}. {_e(j.org)} · {_e(j.job_role)}</b>
<span class="muted">카테고리: <span id="ct{n}">{_e(blog_category(j))}</span></span></div>
<pre id="pl{n}" style="display:none">{_e(place_query(j))}</pre>
<div class="row" style="margin-top:8px"><pre id="pt{n}" style="flex:1;margin:0">{_e(post_title(j))}</pre>
<button onclick="copyText('pt{n}',this)">제목 복사</button></div>
<details open><summary class="muted" style="margin:10px 0;cursor:pointer">본문 미리보기 (접기)</summary>
<div id="pb{n}" class="post">{post_html(j, today)}</div></details>
<div class="row"><span class="muted">네이버 글쓰기에 제목 → 본문 순서로 붙여넣으세요</span>
<button onclick="copyHtml('pb{n}',this)">본문 복사</button></div>
<div class="row" style="margin-top:10px"><pre id="tg{n}" style="flex:1;margin:0">{_e(tags)}</pre>
<button onclick="copyText('tg{n}',this)">태그 복사</button></div>
<div class="row" style="margin-top:10px;align-items:flex-start"><a href="thumb-{n:02d}.png" download><img src="thumb-{n:02d}.png" alt="썸네일 {n}" style="width:160px;border-radius:8px;border:1px solid var(--line)"></a>
<span class="muted">썸네일: 이미지를 눌러 저장 후 글 맨 위에 넣으세요</span></div></div>""")
    open_jobs = all_open if all_open is not None else [j for j in jobs if j.is_target]
    cats = [(c, c) for c in CATEGORIES]
    soon_n = sum(1 for j in open_jobs if j.deadline and (date.fromisoformat(j.deadline) - today).days <= 3)
    summary_thumb(today, len(open_jobs), [(n, sum(1 for j in open_jobs if j.category == c)) for c, n in cats], soon_n).save(day_dir / "thumb-summary.png")
    # 인스타: 피드용 총정리 카드 + 스토리용 공고 이미지
    from .render import ig_story, roundup_cards
    for old_f in list(day_dir.glob("roundup-*.jpg")) + list(day_dir.glob("story-*.jpg")) + list(day_dir.glob("remind-*.jpg")):
        old_f.unlink()
    rcards = roundup_cards(open_jobs, post_day or today, max_pages=9)   # 인스타 한 게시물 최대 10장(표지+9) — 사용자 요청으로 최대한 넣음 (12/2)
    for k, im in enumerate(rcards, start=1):
        im.save(day_dir / f"roundup-{k}.jpg", quality=92)
    for n, j in enumerate(picks(jobs), start=1):
        ig_story(j, post_day or today).save(day_dir / f"story-{n:02d}.jpg", quality=92)
    # 인스타 피드 '오늘 블로그에 올라간 공고 모음' 표지·캡션 (사용자 12/22, 마지막 공고 글 발행 뒤 올라감)
    from .render import picks_cover
    for old_f in day_dir.glob("picks-*.jpg"):
        old_f.unlink()
    if picks(jobs):
        picks_cover(picks(jobs), post_day or today).save(day_dir / "picks-cover.jpg", quality=92)
        (day_dir / "picks_caption.txt").write_text(picks_caption(picks(jobs), post_day or today), encoding="utf-8")
    # 내일 마감 알림 스토리: 총정리에 있는 공고 중 내일 마감 전부를 목록 카드로 (사용자 12/10, 이전엔 블로그 글 공고만 1장씩)
    from .main import load_posted
    from .render import deadline_stories
    posted = load_posted()
    blog_keys = {k for k in posted} | {j.key for j in picks(jobs)}
    for old in day_dir.glob("remind-*.jpg"):
        old.unlink()
    for n, im in enumerate(deadline_stories(open_jobs, (post_day or today) + timedelta(days=1), blog_keys), start=1):
        im.save(day_dir / f"remind-{n:02d}.jpg", quality=92)
    (day_dir / "roundup_caption.txt").write_text(roundup_caption(open_jobs, post_day or today), encoding="utf-8")
    rc_imgs = "".join(f'<a href="roundup-{k}.jpg" download><img src="roundup-{k}.jpg" style="width:150px;border-radius:8px;border:1px solid var(--line);margin:0 6px 6px 0"></a>' for k in range(1, len(rcards) + 1))
    st_imgs = "".join(f'<a href="story-{n:02d}.jpg" download><img src="story-{n:02d}.jpg" style="width:110px;border-radius:8px;border:1px solid var(--line);margin:0 6px 6px 0"></a>' for n in range(1, len(picks(jobs)) + 1))
    ig_html = f"""<h2>📷 인스타</h2>
<div class="box"><b>피드: 진행 중 공고 총정리</b> <span class="muted">({len(rcards)}장 · 순서대로)</span>
<div style="display:flex;flex-wrap:wrap;margin-top:8px">{rc_imgs}</div>
<pre id="rcap" style="margin:8px 0">{_e(roundup_caption(open_jobs, post_day or today))}</pre><button onclick="copyText('rcap',this)">캡션 복사</button></div>
<div class="box"><b>피드: 오늘 블로그 공고 모음</b> <span class="muted">(마지막 공고 글 발행 뒤 자동 업로드 · 표지 + 공고별 카드)</span>
<div style="display:flex;flex-wrap:wrap;margin-top:8px">{('<img src="picks-cover.jpg" style="width:150px;border-radius:8px;border:1px solid var(--line);margin:0 6px 6px 0">' if (day_dir / "picks-cover.jpg").exists() else "")}</div>
<pre id="pcap" style="margin:8px 0">{_e((day_dir / "picks_caption.txt").read_text(encoding="utf-8") if (day_dir / "picks_caption.txt").exists() else "")}</pre></div>
<div class="box"><b>스토리: 오늘 공고</b> <span class="muted">(링크 스티커로 블로그 글 연결)</span>
<div style="display:flex;flex-wrap:wrap;margin-top:8px">{st_imgs}</div></div>
{ig_job_html}"""
    not_picked = [j for j in jobs if j.is_target and not j.blog_pick]
    others_html = ""
    if not_picked or excluded:
        others_html = '<h2>🗂️ 이번에 안 고른 공고</h2><div class="box">'
        others_html += '<p class="muted">마음에 드는 공고가 있으면 번호와 함께 "이거 추가해줘"라고 말해주세요.</p>'
        if not_picked:
            others_html += f"<details open><summary><b>탈임상인데 글로 안 고른 공고 {len(not_picked)}건</b></summary>{_job_rows(not_picked)}</details>"
        if excluded:
            others_html += f'<details style="margin-top:12px"><summary><b>임상·교대근무 등으로 제외한 공고 {len(excluded)}건</b></summary>{_job_rows(excluded, False)}</details>'
        others_html += "</div>"
    posts_html = "".join(posts) or '<div class="box"><p class="muted">오늘은 개별 글로 올릴 공고가 없어요.</p></div>'
    page = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{today.isoformat()} 탈임상 공고</title>
<style>{STYLE}</style></head><body><main>
<p class="muted"><a href="../">← 날짜 목록</a></p>
<h1>{today.isoformat()} 탈임상 공고 {len(jobs)}건</h1>

<h2>📝 오늘 올릴 블로그 글 {len(picks(jobs))}개</h2>
{posts_html}

{others_html}

<h2>📋 진행 중 공고 전체 정리 (1개)</h2>
<div class="box"><div class="row"><b>전체 정리 글</b><span class="muted">카테고리: <span id="sct">{SUMMARY_CATEGORY}</span></span></div>
<div class="row" style="margin-top:8px"><pre id="st" style="flex:1;margin:0">{_e(summary_title(open_jobs, today))}</pre>
<button onclick="copyText('st',this)">제목 복사</button></div>
<details><summary class="muted" style="margin:10px 0;cursor:pointer">본문 미리보기</summary>
<div id="sb" class="post">{summary_html(open_jobs, today)}</div></details>
<div class="row"><span class="muted">이 글은 매일 새로 올리거나, 기존 글을 수정해서 갱신해도 돼요</span>
<button onclick="copyHtml('sb',this)">본문 복사</button></div>
<div class="row" style="margin-top:10px"><pre id="stg" style="flex:1;margin:0">{_e(SUMMARY_TAGS)}</pre>
<button onclick="copyText('stg',this)">태그 복사</button></div>
<div class="row" style="margin-top:10px;align-items:flex-start"><a href="thumb-summary.png" download><img src="thumb-summary.png" alt="정리 썸네일" style="width:160px;border-radius:8px;border:1px solid var(--line)"></a>
<span class="muted">썸네일: 이미지를 눌러 저장</span></div></div>

{ig_html}

</main><script>{SCRIPT}</script></body></html>"""
    (day_dir / "index.html").write_text(page, encoding="utf-8")
    (day_dir / "jobs.json").write_text(json.dumps([j.to_dict() for j in jobs], ensure_ascii=False, indent=1), encoding="utf-8")
    return day_dir


def build_index(docs: Path) -> None:
    days = sorted((p.name for p in docs.iterdir() if p.is_dir() and p.name[:2] == "20"), reverse=True)
    items = []
    for d in days[:60]:
        try:
            n = len(json.loads((docs / d / "jobs.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            n = "?"
        items.append(f'<li><a href="{d}/">{d}</a> <span class="muted">· {n}건</span></li>')
    from .guide import index_items
    guides = index_items(docs)
    guide_box = f'<h2>💡 탈임상 가이드 (수·토·일)</h2><div class="box"><ul class="days">{"".join(guides)}</ul></div>' if guides else ""
    from .guide import REVIEW_HTML, REVIEW_JS, draft_items
    review_html, review_js = (REVIEW_HTML, REVIEW_JS) if guides else ("", "")
    drafts = draft_items(docs)
    if drafts:
        guide_box = f'<h2>✏️ 작성 대기 (사진·후기 필요)</h2><div class="box"><ul class="days">{"".join(drafts)}</ul></div>' + guide_box
    page = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>탈임상 공고 작업실</title>
<style>{STYLE}</style></head><body><main><h1>탈임상 공고 작업실</h1>
<p class="muted">매일 아침 자동으로 업데이트됩니다. 날짜를 눌러 블로그 글과 카드뉴스를 확인하세요.</p>
{review_html}{guide_box}
<h2>📅 날짜별 공고</h2>
<div class="box"><ul class="days">{''.join(items) or '<li>아직 데이터가 없어요</li>'}</ul></div>
</main><script>{review_js}</script></body></html>"""
    (docs / "index.html").write_text(page, encoding="utf-8")
    (docs / ".nojekyll").write_text("", encoding="utf-8")
