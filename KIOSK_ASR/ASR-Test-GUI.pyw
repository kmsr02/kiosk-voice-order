"""Double-click launcher. Always use the project's virtual environment."""
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox

root = Path(__file__).resolve().parent
python = root / ".venv" / "Scripts" / "pythonw.exe"
if not python.is_file():
    window = tk.Tk()
    window.withdraw()
    messagebox.showerror("ASR Lab", "가상환경이 없습니다. README의 설치 단계를 먼저 실행하세요.")
    window.destroy()
else:
    subprocess.Popen([str(python), str(root / "tools" / "asr_lab" / "app.py")], cwd=root)
