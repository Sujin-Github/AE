@echo off
cd /d "%~dp0"
REM Only creates drafts. Never publishes products, ads or orders.
python agent.py run-once >> auto_agent.log 2>&1
