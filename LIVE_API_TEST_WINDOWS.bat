@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Running REAL API checks in the existing project environment...
echo Ensure this .bat and live_api_proof.py are next to dashboard.py and .env.
echo.
python live_api_proof.py
set EXIT_CODE=%ERRORLEVEL%
echo.
echo API verification finished. Record successful results only if VERIFIED LIVE.
pause
exit /b %EXIT_CODE%
