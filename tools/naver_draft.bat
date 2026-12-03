@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
cd /d "%~dp0"
set "LOGF=%USERPROFILE%\.nurse_jobs_naver\run.txt"
if not exist "%USERPROFILE%\.nurse_jobs_naver" mkdir "%USERPROFILE%\.nurse_jobs_naver"
set "RAW=https://raw.githubusercontent.com/a55796196-sudo/nurse_jobs/main/tools"
rem Update naver_draft.py to the latest version before every run (no git needed).
rem If the download fails, keep running with the current file.
(
  echo [%date% %time%] update naver_draft.py>> "%LOGF%"
  curl.exe -fsSL -o naver_draft.py.new "%RAW%/naver_draft.py" >> "%LOGF%" 2>&1 && move /y naver_draft.py.new naver_draft.py >nul || echo [%date% %time%] update failed - using current file>> "%LOGF%"
  if exist naver_draft.py.new del naver_draft.py.new
  python naver_draft.py %* >> "%LOGF%" 2>&1
)
