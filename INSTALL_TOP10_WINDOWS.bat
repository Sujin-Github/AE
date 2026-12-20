@echo off
chcp 65001 >nul
cd /d "%~dp0"
python INSTALL_TOP10_PATCH.py
if errorlevel 1 (
  echo TOP10 installation failed. No live product uploads were attempted.
) else (
  echo Installation done. Start START_WINDOWS.bat to launch dashboard.
)
pause
