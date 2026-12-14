@echo off
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
  echo Missing .venv. Please follow the setup steps in README.md.
  pause
  exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0tools\asr_lab\app.py" --integration
