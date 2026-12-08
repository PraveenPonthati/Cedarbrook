@echo off
rem Cedarbrook voice agent: double-click to start. The first run sets everything up (a few minutes).
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 run.py %*
) else (
  python run.py %*
)
echo.
pause
