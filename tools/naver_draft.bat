@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
cd /d "%~dp0"
set "LOGF=%USERPROFILE%\.nurse_jobs_naver\run.txt"
if not exist "%USERPROFILE%\.nurse_jobs_naver" mkdir "%USERPROFILE%\.nurse_jobs_naver"
rem 괄호 블록은 한 번에 읽혀서, git pull 이 이 .bat 파일 자체를 바꿔도 안전함
(
  rem 실행할 때마다 최신 코드를 먼저 받음 (실패해도 지금 있는 코드로 계속 진행)
  echo [%date% %time%] 최신 코드 받는 중>> "%LOGF%"
  git -C .. pull --ff-only -q >> "%LOGF%" 2>&1 || echo [%date% %time%] 최신 코드 받기 실패 - 기존 코드로 실행>> "%LOGF%"
  python naver_draft.py %* >> "%LOGF%" 2>&1
)
