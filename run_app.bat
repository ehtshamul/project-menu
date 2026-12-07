@echo off
REM Launch the FPSC Library Assistant on this PC (local only).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Virtual environment not found. Run setup first ^(see docs\SETUP.md^).
  pause
  exit /b 1
)
set PYTHONPATH=%~dp0src
".venv\Scripts\python.exe" -m streamlit run app.py
pause
