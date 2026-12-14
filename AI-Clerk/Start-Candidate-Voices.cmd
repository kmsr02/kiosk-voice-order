@echo off
if not exist "%~dp0.venv-speech\Scripts\pythonw.exe" (
  echo Missing .venv-speech. See README.md.
  pause
  exit /b 1
)
start "" "%~dp0.venv-speech\Scripts\pythonw.exe" "%~dp0scripts\candidate_voice_lab.py"
