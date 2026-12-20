@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".env" (
  copy /y ".env.example" ".env" >nul
  echo Local .env template created. Add your API credentials privately.
) else (
  echo Existing .env found. It will NOT be overwritten.
)
echo Opening local API configuration in Notepad.
echo DO NOT show this window in any recording, and NEVER upload .env.
notepad ".env"
echo.
echo Then double-click START_WINDOWS.bat to run the dashboard.
pause
