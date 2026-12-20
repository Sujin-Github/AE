@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt
if errorlevel 1 (echo INSTALL FAILED. Make sure Python 3.10+ is installed. & pause & exit /b 1)
python agent.py init
if errorlevel 1 (pause & exit /b 1)
python -m streamlit run dashboard.py --server.address localhost
pause
