@echo off
setlocal
rem Keep the dashboard and voice worker in separate interactive terminals.
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Missing Python environment. Run uv sync in the project folder first.
    pause
    exit /b 1
)
if not exist "%~dp0.env.local" (
    echo Missing .env.local. Follow the Windows setup steps in README.md first.
    pause
    exit /b 1
)

"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0scripts\local_database.py" start
if errorlevel 1 exit /b 1
"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0scripts\local_database.py" check
if errorlevel 1 exit /b 1

echo Starting Vaani in two windows. Keep both windows open.
echo Dashboard: http://127.0.0.1:8002/home/
echo Stop with Ctrl+C in each window when no call is active.
start "Vaani dashboard - localhost:8002" /D "%~dp0" "%ComSpec%" /k ""%~dp0.venv\Scripts\python.exe" -X utf8 manage.py runserver 127.0.0.1:8002"
start "Vaani voice worker" /D "%~dp0" "%ComSpec%" /k ""%~dp0.venv\Scripts\python.exe" -X utf8 -m voice_agent.agent dev"
endlocal
