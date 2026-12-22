# 사용자가 직접 고른 공고 추가

## 공고 캡처를 보냈을 때
0. **캡처는 원문을 찾는 단서로 쓴다** (사용자 12/17, 책임 문제 예방): 캡처 속 기관명으로 **기관 채용 홈페이지·고용24 등 원문을 먼저 찾아** `url`과 내용을 원문 기준으로 채운다.
   원문이 없으면 캡처 속 **사실(자격·급여·근무시간·마감 등)만 내 문장으로 다시 써서** 쓴다 — 캡처의 문장·표·이미지를 그대로 옮기지 않고, 카페·너스케입 등 캡처 출처 이름이나 캡처 이미지는 글·저장소에 남기지 않는다(`extra.source_name`은 원문 출처, 못 찾았으면 "기관 공고"). 캡처 이미지 파일은 커밋하지 않는다.
1. 캡처에서 **보이는 내용만** 읽어 공고 1개를 JSON으로 (안 보이는 값은 `null`, 추정 금지).
   필드: `title, org, department, job_role, category, subcategory, location, deadline(YYYY-MM-DD), deadline_time, employment_type, url`(보이면),
   CLAUDE.md '블로그 필드' 전부(`intro, salary, salary_detail, work_hours, contract_period, headcount, education, qualifications, preferred, process, benefits, duties, requirements, summary, tags, ig_tip`),
   `extra: {"source_name": "출처 이름(예: 사람인, 기관 홈페이지)"}`. 마감일이 안 보이면 사용자에게 물어본다.
2. 파일로 저장 후 `python -m src.main manual YYYY-MM-DD 파일.json` (날짜 = 올릴 날). 그날 inbox가 있으면 추가되고, 이미 만든 날이면 작업실 페이지를 바로 다시 만든다.
3. 커밋·푸시 후 작업실 주소를 알려준다. 그날 개수(5~7개)와 별도로 추가해도 된다.

## '이번에 안 고른 공고'에서 번호를 골랐을 때
작업실 페이지 "이번에 안 고른 공고"의 번호(`source:source_id`)를 주며 추가해 달라고 하면:
그 공고가 있는 `data/jobs/YYYY-MM-DD.json`(또는 inbox)에서 `blog_pick: true`로 바꾸고 블로그 필드를 채운 뒤,
이미 만든 날이면 `python -c "from pathlib import Path; from src.main import build; build(Path('data/jobs/YYYY-MM-DD.json'), 'YYYY-MM-DD', archive=False)"`로 다시 만들고 커밋·푸시.
(제외된 공고도 사용자가 원하면 `is_target: true`로 바꿔 같은 방법으로 추가)
