"""Native Windows test UI; deliberately outside the installable ASR package."""
from __future__ import annotations

from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import uuid

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
WORKER = Path(__file__).with_name("worker.py")
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
BG, CARD, INK, MUTED, ACCENT = "#eef2f6", "#ffffff", "#17283e", "#65768b", "#087f8c"
MODES = {"원음 그대로 ASR · 기본": "none", "GTCRN · 비교": "gtcrn", "DPDFNet · 비교": "dpdfnet"}
ASR_PROFILES = {"Nemotron 3.5 Q8 · 기본": "nemotron", "Zipformer · 이전 모델": "zipformer"}
TASKS = {"수화기 인식 테스트": "listen", "WAV 파일 3종 비교": "compare", "AI-Clerk 연동 테스트": "bridge"}
PLAYBACK = {"Windows 기본 출력 · WAV 직접 재생 (권장)": "windows", "왼쪽에서 선택한 출력 장치 · 호환 재생": "device"}
LABELS = {"loading": "모델 준비", "listening": "발화 대기", "speech_start": "발화 감지",
          "partial": "인식 중", "final": "최종 결과", "capture_end": "입력 종료",
          "level": "입력 레벨", "error": "오류", "bridge_error": "연동 오류", "done": "테스트 종료",
          "bridge_state": "주문 상태", "file_result": "비교 결과", "artifact": "녹음 저장",
          "stderr": "엔진 메시지", "kiosk.signal": "키오스크 신호", "asr_ready": "ASR 준비 완료",
          "clerk_request": "텍스트/제어 전송", "clerk_response": "AI-Clerk 응답", "clerk_request_error": "전송 오류"}


def launch_worker(args=()):
    return subprocess.Popen([str(PYTHON), "-u", str(WORKER), *args], cwd=ROOT,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", bufsize=1,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


class Lab(tk.Tk):
    def __init__(self, scan=True):
        super().__init__()
        self.title("ASR Lab | USB 수화기 테스트")
        self.geometry("1280x870")
        self.minsize(1080, 760)
        self.configure(bg=BG)
        self.style = ttk.Style(self)
        self.style.theme_use("clam")
        self.style.configure(".", font=("맑은 고딕", 10))
        self.style.configure("TFrame", background=BG)
        self.style.configure("Card.TFrame", background=CARD)
        self.style.configure("TLabel", background=BG, foreground=INK)
        self.style.configure("Card.TLabel", background=CARD, foreground=INK)
        self.style.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=("맑은 고딕", 9))
        self.style.configure("Title.TLabel", font=("맑은 고딕", 22, "bold"))
        self.style.configure("TButton", font=("맑은 고딕", 10), padding=(10, 7))
        self.style.configure("Accent.TButton", background=ACCENT, foreground="white", borderwidth=0)
        self.style.map("Accent.TButton", background=[("active", "#086e78"), ("disabled", "#9babb6")])
        self.style.configure("TCombobox", padding=5)
        self.style.configure("TEntry", padding=5)
        self.style.configure("TNotebook", background=CARD, borderwidth=0)
        self.style.configure("TNotebook.Tab", padding=(14, 9))
        self.style.map("TNotebook.Tab", background=[("selected", CARD)])
        self.style.configure("Treeview", rowheight=32, background=CARD, fieldbackground=CARD, foreground=INK, borderwidth=0)
        self.style.configure("Treeview.Heading", padding=(6, 8), font=("맑은 고딕", 9, "bold"), background="#e7edf3")
        self.style.map("Treeview", background=[("selected", "#d5edf0")], foreground=[("selected", INK)])
        self.events = queue.Queue()
        self.logs = deque(maxlen=3000)
        self.results = deque(maxlen=500)
        self.process = None
        self.integration = None
        self.customer = None
        self.closing = False
        self.stop_requested = False
        self.stop_deadline = None
        self.saw_error = False
        self.device_map = {}
        self.artifacts = {}
        self.pair_data = None
        self.pair_request = ""
        self.pair_title = tk.StringVar(value="저장을 켜고 테스트한 뒤 녹음 행을 선택하세요. 이전 녹음도 불러올 수 있습니다.")
        self.play_label = tk.StringVar(value="재생 대기 · 음량 자동 보정 없음")
        self.play_backend = tk.StringVar(value=next(iter(PLAYBACK)))
        self.pair_stats = {v: tk.StringVar(value="선택한 녹음 없음") for v in ("raw", "clean")}
        self.pair_canvases = {}
        self.playing = False
        self.play_stop = threading.Event()
        self.run_id = ""
        self.controls = []
        self.started_at = None
        self.log_dirty = False
        self.scanning = False
        self.visible_logs = {}
        self.task = tk.StringVar(value=next(iter(TASKS)))
        self.mode = tk.StringVar(value=next(iter(MODES)))
        self.asr_choices = dict(ASR_PROFILES)
        for profile in sorted((ROOT / "asr-profiles").glob("*.json")):
            self.asr_choices[f"프로필 · {profile.stem}"] = str(profile)
        self.asr_profile = tk.StringVar(value=next(iter(ASR_PROFILES)))
        self.asr_status = tk.StringVar(value="ASR: Nemotron 3.5 Q8")
        self.input = tk.StringVar()
        self.output = tk.StringVar()
        self.gain = tk.StringVar(value="0")
        self.threshold = tk.StringVar(value="0.5")
        self.silence = tk.StringVar(value="700")
        self.threads = tk.StringVar(value="1")
        self.beam = tk.BooleanVar(value=False)
        self.save_audio = tk.BooleanVar(value=False)
        self.record_dir = tk.StringVar(value=str(ROOT / "recordings" / "gui"))
        self.wav = tk.StringVar()
        self.server = tk.StringVar(value="http://127.0.0.1:8787")
        self.kiosk = tk.StringVar(value="demo-kiosk")
        self.clerk_env = tk.StringVar(value=str(ROOT.parent / "AI-Clerk" / ".env"))
        self.filter = tk.StringVar(value="중요 로그")
        self.search = tk.StringVar()
        self.follow_logs = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="준비됨 · 시작 버튼을 누르면 입력을 엽니다")
        self.runtime = tk.StringVar(value="00:00")
        self.current_mode = tk.StringVar(value="GTCRN")
        self.vad_state = tk.StringVar(value="대기")
        self.rtf = tk.StringVar(value="—")
        self.result_count = tk.StringVar(value="0")
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(100, self.poll)
        self.filter.trace_add("write", lambda *_: self.redraw_logs())
        self.search.trace_add("write", lambda *_: self.redraw_logs())
        if scan:
            self.refresh_devices()

    def _label(self, parent, text, **kw):
        w = ttk.Label(parent, text=text, style="Card.TLabel", **kw)
        w.pack(anchor="w", pady=(9, 4))
        return w

    def _entry(self, parent, label, var, choices=None):
        self._label(parent, label)
        w = ttk.Combobox(parent, textvariable=var, values=choices, state="readonly") if choices is not None else ttk.Entry(parent, textvariable=var)
        w.pack(fill="x")
        self.controls.append((w, "readonly" if choices is not None else "normal"))
        return w

    def _button(self, parent, text, command):
        w = ttk.Button(parent, text=text, command=command)
        self.controls.append((w, "normal"))
        return w

    def _build(self):
        header = ttk.Frame(self, padding=(22, 16, 22, 12))
        header.pack(fill="x")
        ttk.Label(header, text="ASR Lab", style="Title.TLabel").pack(side="left")
        ttk.Label(header, textvariable=self.asr_status, foreground=MUTED).pack(side="left", padx=20)
        ttk.Label(header, text="개발용 · 운영 모듈과 분리", foreground=ACCENT).pack(side="right")
        ttk.Button(header, text="AI-Clerk 연동 창", command=self.open_integration).pack(side="right", padx=10)
        self.footer = ttk.Frame(self, padding=(22, 4, 22, 12))
        self.footer.pack(side="bottom", fill="x")
        ttk.Label(self.footer, textvariable=self.status).pack(side="left")
        ttk.Label(self.footer, textvariable=self.runtime, foreground=MUTED).pack(side="right")
        shell = ttk.Frame(self, padding=(20, 0, 20, 12))
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(1, weight=1)
        shell.rowconfigure(0, weight=1)
        side = ttk.Frame(shell, style="Card.TFrame", padding=16, width=330)
        side.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        side.grid_propagate(False)
        # All sidebar children use pack; fixed width keeps long device names from growing the window.
        side.pack_propagate(False)
        self._entry(side, "테스트 방식", self.task, list(TASKS)).bind("<<ComboboxSelected>>", lambda _: self.task_changed())
        self.stop_button = ttk.Button(side, text="■  중지", command=self.stop, state="disabled")
        self.stop_button.pack(side="bottom", fill="x")
        self.start_button = ttk.Button(side, text="▶  테스트 시작", style="Accent.TButton", command=self.start)
        self.start_button.pack(side="bottom", fill="x", pady=6)
        tabs = ttk.Notebook(side)
        tabs.pack(fill="both", expand=True, pady=(12, 6))
        capture_page = ttk.Frame(tabs, style="Card.TFrame")
        settings_canvas = tk.Canvas(capture_page, bg=CARD, highlightthickness=0, width=270, height=1)
        settings_scroll = ttk.Scrollbar(capture_page, orient="vertical", command=settings_canvas.yview)
        settings_scroll.pack(side="right", fill="y")
        settings_canvas.pack(side="left", fill="both", expand=True)
        settings_canvas.configure(yscrollcommand=settings_scroll.set)
        capture = ttk.Frame(settings_canvas, style="Card.TFrame", padding=(4, 2))
        content = settings_canvas.create_window(0, 0, window=capture, anchor="nw")
        capture.bind("<Configure>", lambda _: settings_canvas.configure(scrollregion=settings_canvas.bbox("all")))
        settings_canvas.bind("<Configure>", lambda e: settings_canvas.itemconfigure(content, width=e.width))
        tuning = ttk.Frame(tabs, style="Card.TFrame", padding=(4, 2))
        bridge = ttk.Frame(tabs, style="Card.TFrame", padding=(4, 2))
        tabs.add(capture_page, text="입력")
        tabs.add(tuning, text="조정")
        tabs.add(bridge, text="연동")
        self.asr_combo = self._entry(capture, "음성 인식 모델 (ASR)", self.asr_profile, list(self.asr_choices))
        self._button(capture, "다른 모델 프로필 불러오기…", self.pick_asr_profile).pack(fill="x", pady=4)
        self.input_combo = self._entry(capture, "USB 수화기 입력", self.input, [])
        self.output_combo = self._entry(capture, "출력 · 안내 / 녹음 재생", self.output, [])
        self._button(capture, "장치 목록 새로고침", self.refresh_devices).pack(fill="x", pady=8)
        self.mode_combo = self._entry(capture, "잡음 제거", self.mode, list(MODES))
        self._label(capture, "비교할 WAV 파일 (16-bit PCM)")
        self.wav_entry = ttk.Entry(capture, textvariable=self.wav)
        self.wav_entry.pack(fill="x")
        self.controls.append((self.wav_entry, "normal"))
        row = ttk.Frame(capture, style="Card.TFrame")
        row.pack(fill="x", pady=6)
        self._button(row, "파일 선택", self.pick_wav).pack(side="left", fill="x", expand=True)
        self._button(row, "공개 샘플", self.sample_wav).pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.save_check = ttk.Checkbutton(capture, text="테스트 음성 저장 (원본 + 처리 후)", variable=self.save_audio)
        self.save_check.pack(anchor="w", pady=(10, 4))
        self.controls.append((self.save_check, "normal"))
        self._button(capture, "저장 폴더 선택", self.pick_dir).pack(fill="x", pady=4)
        ttk.Label(capture, textvariable=self.record_dir, style="Muted.TLabel", wraplength=270).pack(anchor="w")
        ttk.Label(capture, text="파일 비교는 같은 입력으로 세 모드를 실행합니다.\n단독 테스트에서는 AI-Clerk로 전송하지 않습니다.",
                  style="Muted.TLabel", wraplength=274).pack(anchor="w", pady=12)
        for label, var in [("소프트웨어 gain (dB)  −12 ~ +24", self.gain),
                           ("VAD 임계값  0 ~ 1", self.threshold),
                           ("발화 종료 무음 (ms)  200 ~ 3000", self.silence),
                           ("VAD·잡음 제거 / Zipformer 스레드", self.threads)]:
            self._entry(tuning, label, var)
        check = ttk.Checkbutton(tuning, text="Zipformer 전용 Beam search", variable=self.beam)
        check.pack(anchor="w", pady=16)
        self.controls.append((check, "normal"))
        ttk.Label(tuning, text="설정은 다음 시작부터 적용됩니다.\nNemotron CPU 스레드는 런타임이 관리합니다.\nRaw 레벨은 증폭 전 신호입니다.\nVAD는 화자 신원을 구분하지 않습니다.", style="Muted.TLabel", wraplength=270).pack(anchor="w")
        self._entry(bridge, "AI-Clerk 서버", self.server)
        self._entry(bridge, "키오스크 ID", self.kiosk)
        self._entry(bridge, "AI-Clerk .env 경로", self.clerk_env)
        ttk.Label(bridge, text="AI-Clerk 서버를 먼저 실행하세요.\n기존 handset.py와 동시에 사용하지 마세요.\n\n연동 테스트는 실제 주문 세션과 Claude API를 사용할 수 있습니다.\n중지를 누르면 이 테스트 세션을 초기화합니다.",
                  style="Muted.TLabel", wraplength=270).pack(anchor="w", pady=16)

        main = ttk.Frame(shell)
        main.grid(row=0, column=1, sticky="nsew")
        cards = ttk.Frame(main)
        cards.pack(fill="x")
        for i, (label, var) in enumerate((("처리 모드", self.current_mode), ("발화 상태", self.vad_state),
                                        ("최근 RTF", self.rtf), ("확정 결과", self.result_count))):
            card = ttk.Frame(cards, style="Card.TFrame", padding=(14, 10))
            card.grid(row=0, column=i, sticky="nsew", padx=(0, 8 if i < 3 else 0))
            cards.columnconfigure(i, weight=1)
            ttk.Label(card, text=label, style="Muted.TLabel").pack(anchor="w")
            ttk.Label(card, textvariable=var, style="Card.TLabel", font=("맑은 고딕", 16, "bold")).pack(anchor="w", pady=(4, 0))
        meter_card = ttk.Frame(main, style="Card.TFrame", padding=14)
        meter_card.pack(fill="x", pady=(12, 12))
        ttk.Label(meter_card, text="입력 레벨  ·  RMS / Peak / Clipping", style="Card.TLabel").pack(anchor="w")
        self.meter = tk.Canvas(meter_card, height=76, bg=CARD, highlightthickness=0)
        self.meter.pack(fill="x", pady=(4, 0))
        self.last_levels = None
        self.meter.bind("<Configure>", lambda _: self.draw_meter(self.last_levels))
        live = ttk.Frame(main, style="Card.TFrame", padding=14)
        live.pack(fill="x", pady=(0, 12))
        ttk.Label(live, text="실시간 인식", style="Muted.TLabel").pack(anchor="w")
        self.transcript = tk.Text(live, height=2, wrap="word", relief="flat", bg=CARD, fg=INK,
                                  font=("맑은 고딕", 18), padx=0, pady=6)
        self.transcript.pack(fill="x")
        self.set_transcript("수화기를 선택하고 테스트를 시작하세요.")
        self.detail_tabs = ttk.Notebook(main)
        self.detail_tabs.pack(fill="both", expand=True)
        self.live_panels = (cards, meter_card, live)
        self.detail_tabs.bind("<<NotebookTabChanged>>", self.tab_changed)
        results = ttk.Frame(self.detail_tabs, padding=10, style="Card.TFrame")
        comparison = ttk.Frame(self.detail_tabs, padding=10, style="Card.TFrame")
        logs = ttk.Frame(self.detail_tabs, padding=10, style="Card.TFrame")
        recordings = ttk.Frame(self.detail_tabs, padding=10, style="Card.TFrame")
        for frame, title in ((results, "인식 기록"), (comparison, "3종 비교"), (logs, "진단 로그"), (recordings, "음성 A/B")):
            self.detail_tabs.add(frame, text=title)
        toolbar = ttk.Frame(results, style="Card.TFrame")
        toolbar.pack(fill="x", pady=(0, 8))
        ttk.Label(toolbar, text="최근 500개 · 행을 더블클릭하면 전체 내용을 확인합니다", style="Muted.TLabel").pack(side="left")
        ttk.Button(toolbar, text="결과 저장", command=self.export_results).pack(side="right")
        self.result_tree = self.tree(results, [("time", "시간", 75), ("mode", "모드", 75), ("text", "최종 인식 문장", 290), ("asr", "ASR 모델", 155)])
        self.result_tree.bind("<Double-1>", lambda _: self.result_detail())
        self.compare_tree = self.tree(comparison, [("mode", "모드", 75), ("rtf", "RTF", 60), ("processing_s", "처리 초", 65), ("text", "동일 입력의 인식 결과", 255), ("asr", "ASR 모델", 155)])
        ttk.Label(comparison, text="RTF = 처리 시간 / 오디오 길이. 모델 로딩 시간은 제외됩니다.", style="Muted.TLabel").pack(anchor="w", pady=8)
        self.compare_tree.bind("<Double-1>", lambda _: self.tree_detail(self.compare_tree))
        log_bar = ttk.Frame(logs, style="Card.TFrame")
        log_bar.pack(fill="x", pady=(0, 8))
        ttk.Combobox(log_bar, textvariable=self.filter, values=["중요 로그", "전체", "인식", "레벨", "오류"], state="readonly", width=11).pack(side="left")
        ttk.Entry(log_bar, textvariable=self.search, width=18).pack(side="left", padx=8)
        ttk.Checkbutton(log_bar, text="자동 스크롤", variable=self.follow_logs).pack(side="left")
        ttk.Button(log_bar, text="로그 내보내기", command=self.export_logs).pack(side="right")
        self.log_tree = self.tree(logs, [("time", "시간", 75), ("kind", "종류", 95), ("message", "내용 · 더블클릭으로 원본 JSON", 440)])
        self.log_tree.bind("<Double-1>", lambda _: self.log_detail())
        ttk.Label(logs, text="메모리에 최근 3,000개 보관 · 화면에는 필터된 최근 300개 표시", style="Muted.TLabel").pack(anchor="w", pady=(6, 0))
        rec_bar = ttk.Frame(recordings, style="Card.TFrame")
        rec_bar.pack(fill="x", pady=(0, 8))
        ttk.Button(rec_bar, text="이전 녹음 불러오기", command=self.import_recording).pack(side="left")
        ttk.Button(rec_bar, text="최근 녹음", command=self.latest_recording).pack(side="left", padx=5)
        ttk.Button(rec_bar, text="이 원본 3종 비교·저장 시작", command=self.compare_recording).pack(side="right")
        ttk.Label(recordings, textvariable=self.pair_title, style="Card.TLabel", wraplength=660).pack(anchor="w", pady=(0, 8))
        pair_row = ttk.Frame(recordings, style="Card.TFrame")
        pair_row.pack(fill="x")
        for i, (version, title) in enumerate((("raw", "A · 원본"), ("clean", "B · 처리 후"))):
            panel = ttk.Frame(pair_row, style="Card.TFrame", padding=10)
            panel.grid(row=0, column=i, sticky="nsew")
            pair_row.columnconfigure(i, weight=1, uniform="pair")
            ttk.Label(panel, text=title, style="Card.TLabel", font=("맑은 고딕", 13, "bold")).pack(anchor="w")
            ttk.Label(panel, textvariable=self.pair_stats[version], style="Muted.TLabel").pack(anchor="w", pady=4)
            canvas = tk.Canvas(panel, height=90, width=100, bg="#f0f5f7", highlightthickness=0)
            canvas.pack(fill="x")
            canvas.bind("<Configure>", lambda _, v=version: self.draw_pair(v))
            self.pair_canvases[version] = canvas
            ttk.Button(panel, text=f"{title} 듣기", command=lambda v=version: self.play_recording(v)).pack(fill="x", pady=(6, 0))
        route_bar = ttk.Frame(recordings, style="Card.TFrame")
        route_bar.pack(fill="x", pady=(6, 0))
        ttk.Label(route_bar, text="A/B 재생 방식  ", style="Card.TLabel").pack(side="left")
        route = ttk.Combobox(route_bar, textvariable=self.play_backend, values=list(PLAYBACK), state="readonly", width=45)
        route.pack(side="left", fill="x", expand=True)
        self.controls.append((route, "readonly"))
        play_bar = ttk.Frame(recordings, style="Card.TFrame")
        play_bar.pack(fill="x", pady=6)
        ttk.Button(play_bar, text="▶  A → B 연속 듣기", command=lambda: self.play_recording("both"), style="Accent.TButton").pack(side="left")
        ttk.Button(play_bar, text="■ 재생 중지", command=self.stop_playback).pack(side="left", padx=6)
        ttk.Label(play_bar, textvariable=self.play_label, style="Muted.TLabel").pack(side="left")
        ttk.Label(recordings, text="권장 방식은 Windows 기본 출력으로 재생합니다 (왼쪽 출력 선택과 별개). 원본 파일은 변경하지 않습니다.\nA: 입력 그대로 / B: gain·16kHz 변환·잡음 제거 후. 음량 보정 없음 · 위치 표시는 근사값.\n3종 비교는 같은 원본·현재 설정으로 다시 인식하고 새 파일을 저장합니다. AI-Clerk 전송 없음.",
                  style="Muted.TLabel", wraplength=680).pack(anchor="w", pady=(0, 8))
        self.record_tree = self.tree(recordings, [("mode", "모드", 75), ("text", "인식 문장 / 상태", 270), ("file", "녹음 파일", 260)])
        self.record_tree.bind("<<TreeviewSelect>>", lambda _: self.inspect_recording())

    def tab_changed(self, _=None):
        if not self.detail_tabs.tabs():
            return
        if self.detail_tabs.index("current") == 3:
            for panel in self.live_panels:
                panel.pack_forget()
        elif not self.live_panels[0].winfo_manager():
            for panel, padding in zip(self.live_panels, (0, (12, 12), (0, 12))):
                panel.pack(fill="x", pady=padding, before=self.detail_tabs)

    def add_recording(self, event):
        stem = event["stem"]
        existing = next((key for key, value in self.artifacts.items() if value == stem), None)
        if existing:
            return existing
        item = self.record_tree.insert("", "end", values=(event.get("denoiser", "—"),
                                       event.get("text") or event.get("status", ""), Path(stem).name))
        self.artifacts[item] = stem
        if not self.record_tree.selection():
            self.record_tree.selection_set(item)
        return item

    def latest_recording(self):
        rows = self.record_tree.get_children()
        if rows:
            self.record_tree.selection_set(rows[-1])
            self.record_tree.see(rows[-1])

    def import_recording(self):
        path = filedialog.askopenfilename(title="원본/처리 후 WAV 또는 녹음 JSON 선택",
                                          filetypes=[("녹음 파일", "*.wav *.json")], initialdir=self.record_dir.get())
        if path:
            try:
                from tools.asr_lab.comparison import pair_stem
                stem = pair_stem(path)
                item = self.add_recording({"stem": stem, "status": "불러온 녹음"})
                self.record_tree.selection_set(item)
                self.record_tree.see(item)
            except (OSError, ValueError) as exc:
                messagebox.showerror("녹음 불러오기", str(exc))

    def inspect_recording(self):
        try:
            stem = self.selected_stem()
        except ValueError:
            return
        if self.playing:
            self.stop_playback()
        request = self.pair_request = uuid.uuid4().hex
        self.pair_data = None
        self.pair_title.set("녹음 분석 중…")
        for version in self.pair_stats:
            self.pair_stats[version].set("분석 중…")
            self.draw_pair(version)
        def inspect():
            try:
                from tools.asr_lab.comparison import describe_pair
                self.events.put(("pair", {"event": "pair_loaded", "request": request, "data": describe_pair(stem)}))
            except Exception as exc:
                self.events.put(("pair", {"event": "pair_failed", "request": request, "message": str(exc)}))
        threading.Thread(target=inspect, daemon=True).start()

    def draw_pair(self, version, seconds=None):
        canvas = self.pair_canvases[version]
        canvas.delete("all")
        width, middle = max(100, canvas.winfo_width()), 38
        canvas.create_line(0, middle, width, middle, fill="#bacad1")
        if not self.pair_data:
            return
        info = self.pair_data[version]
        maximum = max(self.pair_data[v]["seconds"] for v in ("raw", "clean")) or 1
        envelope = info["envelope"]
        for i, (low, high) in enumerate(envelope):
            x = i / max(1, len(envelope)) * info["seconds"] / maximum * width
            canvas.create_line(x, middle - high * 33, x, middle - low * 33, fill=ACCENT if version == "clean" else "#536f9b")
        canvas.create_text(4, 77, text="0 s", anchor="w", fill=MUTED)
        canvas.create_text(width - 4, 77, text=f"{maximum:.2f} s", anchor="e", fill=MUTED)
        if seconds is not None:
            x = min(width, seconds / maximum * width)
            canvas.create_line(x, 0, x, 66, fill="#d06040", width=2)

    def tree(self, parent, columns):
        box = ttk.Frame(parent, style="Card.TFrame")
        box.pack(fill="both", expand=True)
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        tree = ttk.Treeview(box, columns=[c[0] for c in columns], show="headings", selectmode="browse")
        for i, (key, title, width) in enumerate(columns):
            tree.heading(key, text=title)
            tree.column(key, width=width, minwidth=50, stretch=i == len(columns) - 1)
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(box, orient="horizontal", command=tree.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        return tree

    def set_transcript(self, value):
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.insert("1.0", value)
        self.transcript.configure(state="disabled")

    def draw_meter(self, event):
        self.last_levels = event
        c = self.meter
        c.delete("all")
        width = max(c.winfo_width(), 400)
        left, right = 100, max(200, width - 230)
        for i, (key, title) in enumerate((("raw", "원본"), ("after_gain", "증폭 후"))):
            info = (event or {}).get(key, {})
            rms, peak, clipped = info.get("rms_dbfs", -60), info.get("peak_dbfs", -60), info.get("clipped", 0)
            y = 12 + i * 34
            c.create_text(0, y + 8, text=title, anchor="w", fill=MUTED, font=("맑은 고딕", 10))
            c.create_rectangle(left, y, right, y + 16, fill="#e8edf2", outline="")
            extent = left + (right - left) * min(1, max(0, (rms + 60) / 60))
            c.create_rectangle(left, y, extent, y + 16, fill="#dd614e" if clipped else ACCENT, outline="")
            x = left + (right - left) * min(1, max(0, (peak + 60) / 60))
            c.create_line(x, y - 2, x, y + 18, fill="#21344d", width=2)
            detail = f"{rms:.1f} / {peak:.1f} dBFS" if event else "입력 대기"
            if clipped:
                detail += f"  CLIP {clipped}"
            c.create_text(right + 12, y + 8, text=detail, anchor="w", fill="#b34032" if clipped else INK, font=("맑은 고딕", 9))

    def task_changed(self):
        if TASKS[self.task.get()] == "compare":
            self.detail_tabs.select(1)

    def sample_wav(self):
        self.wav.set(str(ROOT / "models" / "sherpa-onnx-streaming-zipformer-korean-2024-06-16" / "test_wavs" / "0.wav"))
        self.task.set("WAV 파일 3종 비교")
        self.task_changed()

    def pick_wav(self):
        p = filedialog.askopenfilename(filetypes=[("PCM WAV", "*.wav")], initialdir=self.record_dir.get())
        if p:
            self.wav.set(p)
            self.task.set("WAV 파일 3종 비교")
            self.task_changed()

    def pick_dir(self):
        p = filedialog.askdirectory(initialdir=self.record_dir.get())
        if p:
            self.record_dir.set(p)

    def refresh_devices(self):
        if self.scanning or self.process or self.playing:
            return
        self.scanning = True
        self.start_button.configure(state="disabled")
        self.status.set("오디오 장치 확인 중…")
        def scan():
            try:
                p = launch_worker(["--devices"])
                output, err = p.communicate(timeout=20)
                if p.returncode:
                    raise RuntimeError(err.strip() or "장치 조회 실패")
                for line in output.splitlines():
                    self.events.put(("scan", json.loads(line)))
            except Exception as e:
                if 'p' in locals() and p.poll() is None:
                    p.kill()
                    p.communicate()
                self.events.put(("scan", {"event": "error", "message": str(e)}))
        threading.Thread(target=scan, daemon=True).start()

    def apply_devices(self, devices):
        choices_in, choices_out = [], []
        old_in, old_out = self.input.get(), self.output.get()
        self.device_map = {}
        preferred = {"in": None, "out": None}
        for d in devices:
            label = f"{d['id']}  {d['name']}  [{d['host']}]"
            self.device_map[label] = d["id"]
            if d["inputs"]:
                choices_in.append(label)
                if "POP" in d["name"] and "WASAPI" in d["host"]:
                    preferred["in"] = label
            if d["outputs"]:
                choices_out.append(label)
                if "POP" in d["name"] and "WASAPI" in d["host"]:
                    preferred["out"] = label
        self.input_combo["values"], self.output_combo["values"] = choices_in, choices_out
        self.input.set(old_in if old_in in choices_in else preferred["in"] or "")
        self.output.set(old_out if old_out in choices_out else preferred["out"] or "")
        self.status.set("장치 확인 완료 · 선택한 장치를 확인하고 시작하세요")

    def pick_asr_profile(self):
        path = filedialog.askopenfilename(title="ASR 모델 프로필", initialdir=ROOT / "asr-profiles",
                                          filetypes=[("ASR profile", "*.json")])
        if path:
            label = f"프로필 · {Path(path).stem} ({Path(path).parent.name})"
            self.asr_choices[label] = str(Path(path).resolve())
            self.asr_combo.configure(values=list(self.asr_choices))
            self.asr_profile.set(label)

    def options(self):
        from kiosk_asr.asr import load_profile
        selection = self.asr_choices[self.asr_profile.get()]
        profile = load_profile(selection, ROOT / "models")
        if self.beam.get() and profile.engine != "sherpa_zipformer":
            raise ValueError("Nemotron은 Beam search를 사용하지 않습니다. 조정 탭에서 체크를 해제하세요.")
        task = TASKS[self.task.get()]
        gain, threshold, silence, threads = float(self.gain.get()), float(self.threshold.get()), int(self.silence.get()), int(self.threads.get())
        if not (-12 <= gain <= 24 and 0 < threshold < 1 and 200 <= silence <= 3000 and 1 <= threads <= 16):
            raise ValueError("조정 값 범위를 확인하세요: gain −12~24, VAD 0~1, 무음 200~3000ms, 스레드 1~16")
        if task != "compare" and self.input.get() not in self.device_map:
            raise ValueError("USB 수화기 입력 장치를 선택하세요.")
        if task == "bridge" and self.output.get() not in self.device_map:
            raise ValueError("안내 재생용 출력 장치를 선택하세요.")
        if task == "compare" and not Path(self.wav.get()).is_file():
            raise ValueError("비교할 PCM WAV 파일을 선택하세요.")
        if task == "bridge" and not Path(self.clerk_env.get()).is_file() and not os.getenv("KIOSK_API_TOKEN"):
            raise ValueError("AI-Clerk .env 경로 또는 KIOSK_API_TOKEN을 확인하세요.")
        folder = None
        if self.save_audio.get():
            if not self.record_dir.get().strip():
                raise ValueError("음성 저장 폴더를 선택하세요.")
            folder = str(Path(self.record_dir.get()) / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]))
        return {"task": task, "models": str(ROOT / "models"), "denoiser": MODES[self.mode.get()],
                "asr_profile": selection,
                "threads": threads, "gain_db": gain, "vad_threshold": threshold, "silence_ms": silence,
                "max_speech_s": 20, "beam": self.beam.get(), "record_dir": folder, "wav": self.wav.get(),
                "input_device": self.device_map.get(self.input.get()), "output_device": self.device_map.get(self.output.get()),
                "server": self.server.get(), "kiosk": self.kiosk.get(), "clerk_env": self.clerk_env.get()}

    def busy(self, active):
        for w, normal in self.controls:
            w.configure(state="disabled" if active else normal)
        self.start_button.configure(state="disabled" if active else "normal")
        self.stop_button.configure(state="normal" if active else "disabled")

    def start(self):
        if self.closing or self.process is not None or self.playing or self.scanning:
            return False
        p = None
        try:
            options = self.options()
            if options["task"] == "bridge" and not messagebox.askyesno(
                    "AI-Clerk 연동", "실제 AI-Clerk 세션으로 텍스트를 전송합니다.\nAPI 비용 및 주문 처리가 발생할 수 있습니다. 계속할까요?",
                    parent=self.customer or self):
                return False
            p = launch_worker()
            p.stdin.write(json.dumps(options, ensure_ascii=False) + "\n")
            p.stdin.flush()
        except Exception as e:
            if p is not None:
                p.kill()
                p.communicate()
            messagebox.showerror("시작할 수 없습니다", str(e), parent=self.customer or self)
            return False
        self.process = p
        self.run_id = uuid.uuid4().hex
        self.stop_requested = self.saw_error = False
        self.stop_deadline = None
        self.started_at = time.monotonic()
        self.busy(True)
        self.current_mode.set("3종 비교" if options["task"] == "compare" else options["denoiser"].upper())
        self.vad_state.set("준비 중")
        self.status.set("모델 로딩 중… 잠시 기다려 주세요")
        self.rtf.set("—")
        self.set_transcript("모델을 준비하고 있습니다…")
        self.draw_meter(None)
        if options["task"] == "compare":
            self.compare_tree.delete(*self.compare_tree.get_children())
        self.handle_event({"event": "run_start", "time": datetime.now().strftime("%H:%M:%S"), "settings": options})
        run_id = self.run_id
        def read_stdout():
            for line in p.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    event = {"event": "stderr", "message": line.rstrip()}
                self.events.put((run_id, event))
            p.stdout.close()
            p.wait()
            self.events.put((run_id, {"event": "process_exit", "returncode": p.returncode}))
        def read_stderr():
            for line in p.stderr:
                self.events.put((run_id, {"event": "stderr", "message": line.rstrip()}))
            p.stderr.close()
        threading.Thread(target=read_stdout, daemon=True).start()
        threading.Thread(target=read_stderr, daemon=True).start()
        return True

    def stop(self):
        if not self.process or self.stop_requested:
            return
        self.stop_requested = True
        self.stop_deadline = time.monotonic() + 8
        self.stop_button.configure(state="disabled")
        self.status.set("중지 중… 녹음 파일 정리 및 연결 종료를 기다립니다")
        try:
            self.process.stdin.write('{"command":"stop"}\n')
            self.process.stdin.flush()
        except (OSError, ValueError):
            pass

    def handle_event(self, event):
        event = {"time": datetime.now().strftime("%H:%M:%S"), **event}
        if self.integration is not None:
            self.integration.observe(event)
        if self.customer is not None:
            self.customer.observe(event)
        kind = event.get("event", "unknown")
        if kind in {"pair_loaded", "pair_failed"}:
            if event["request"] != self.pair_request:
                return
            if kind == "pair_failed":
                self.pair_title.set("녹음 읽기 실패 · " + event["message"])
                for value in self.pair_stats.values():
                    value.set("읽기 실패")
                return
            self.pair_data = event["data"]
            meta = self.pair_data["metadata"]
            text = meta.get("text") or " ".join(e.get("text", "") for e in meta.get("finals", []))
            self.pair_title.set(f"{Path(self.pair_data['stem']).name}\n{meta.get('denoiser', '—')} · gain {meta.get('gain_db', '—')} dB · {text or '(확정 문장 없음)'}")
            for version in ("raw", "clean"):
                info = self.pair_data[version]
                self.pair_stats[version].set(f"{info['seconds']:.2f}초 · {info['rate']:,} Hz\nRMS {info['rms_dbfs']:.1f} / Peak {info['peak_dbfs']:.1f} dBFS · CLIP {info['clipped']}")
                self.draw_pair(version)
            return
        if kind in {"playback_part", "playback_progress"}:
            if event.get("purpose") == "clerk_prompt":
                return  # Prompt progress must not be treated as an A/B recording.
            label = "A · 원본" if event["version"] == "raw" else "B · 처리 후"
            self.play_label.set(f"{label}  {event.get('seconds', 0):.1f} / {event.get('total_s', event.get('seconds', 0)):.1f}초")
            if self.pair_data and self.pair_data["stem"] == event.get("stem"):
                self.draw_pair(event["version"], event.get("seconds", 0) if kind == "playback_progress" else 0)
            return
        if kind == "devices":
            self.apply_devices(event["devices"])
            return
        self.logs.append(event)
        self.log_dirty = self.log_dirty or self.matches(event)
        if kind == "loading":
            self.current_mode.set(event.get("denoiser", "").upper())
            self.status.set(f"{event.get('denoiser', '').upper()} 모델 로딩 중…")
        elif kind == "asr_ready":
            self.asr_status.set(f"ASR: {event['asr']['name']}")
        elif kind == "listening":
            self.vad_state.set("발화 대기")
            self.status.set(f"입력 중 · {event.get('sample_rate', 0):,} Hz · 중지 버튼으로 종료")
        elif kind == "speech_start":
            self.vad_state.set("발화 감지")
            self.set_transcript("말씀을 인식하고 있습니다…")
        elif kind == "level":
            self.draw_meter(event)
        elif kind in {"partial", "final"}:
            self.set_transcript(event.get("text") or "(인식된 텍스트 없음)")
            if kind == "final":
                self.vad_state.set("문장 확정")
                row = {**event, "denoiser": event.get("denoiser", self.current_mode.get().lower()), "run": self.run_id}
                self.results.append(row)
                self.result_tree.insert("", "end", values=(row["time"], row["denoiser"], row.get("text", ""), row.get("asr", {}).get("name", "—")))
                if len(self.result_tree.get_children()) > 500:
                    self.result_tree.delete(self.result_tree.get_children()[0])
                self.result_tree.yview_moveto(1)
                self.result_count.set(str(len(self.results)))
        elif kind in {"capture_end", "file_result"}:
            self.rtf.set(str(event.get("rtf", "—")))
            if kind == "file_result":
                self.compare_tree.insert("", "end", values=(event.get("denoiser"), event.get("rtf"), event.get("processing_s"),
                                                             ("[중지됨] " if event.get("status") == "cancelled" else "") + event.get("text", ""), event.get("asr", {}).get("name", "—")))
            elif event.get("status") == "no_speech":
                self.vad_state.set("무응답")
        elif kind == "artifact":
            self.add_recording(event)
        elif kind == "bridge_state":
            names = {"playing": "안내 재생", "listening": "발화 대기", "processing": "주문 처리", "complete": "주문 완료", "idle": "대기", "error": "연동 오류"}
            self.vad_state.set(names.get(event.get("phase"), event.get("phase", "")))
        elif kind in {"error", "bridge_error"}:
            self.saw_error = True
            self.vad_state.set("오류")
            self.status.set(event.get("message", "오류가 발생했습니다. 진단 로그를 확인하세요.")[:140])
            self.detail_tabs.select(2)
        elif kind == "process_exit":
            code = event["returncode"]
            if code and not self.saw_error:
                self.saw_error = True
                self.status.set(f"처리 프로세스가 종료됐습니다 (코드 {code}). 진단 로그를 확인하세요.")
                self.detail_tabs.select(2)
            elif not self.saw_error:
                self.status.set("테스트 종료 · 설정을 바꾸거나 결과를 확인하세요")
                self.vad_state.set("종료")
            if self.process:
                self.process.stdin.close()
            self.process = None
            self.started_at = None
            self.busy(False)
        elif kind == "playback_end":
            self.playing = False
            self.busy(False)
            self.play_label.set("재생 오류 · 진단 로그 확인" if event.get("failed") else "재생 종료 · 음량 자동 보정 없음")
            if not event.get("failed"):
                self.status.set("재생 종료")

    def poll(self):
        for _ in range(200):
            try:
                run, event = self.events.get_nowait()
            except queue.Empty:
                break
            if run == "scan":
                self.scanning = False
                if not self.process and not self.playing:
                    self.start_button.configure(state="normal")
            if run in {self.run_id, "scan", "play", "pair"}:
                self.handle_event(event)
        if self.log_dirty:
            self.redraw_logs()
        if self.started_at:
            seconds = int(time.monotonic() - self.started_at)
            self.runtime.set(f"{seconds // 60:02d}:{seconds % 60:02d}")
        if self.process is not None and self.stop_deadline and time.monotonic() >= self.stop_deadline:
            self.stop_deadline = None
            if self.process.poll() is None:
                self.process.terminate()  # Only this GUI's worker, never a PID/port scan.
                self.handle_event({"event": "worker_forced_stop", "message": "종료 대기 시간을 초과해 소유한 음성 프로세스를 정리했습니다."})
        if self.closing and self.process is None and not self.playing:
            if self.integration is None or self.integration.shutdown():
                self.destroy()
                return
        self.after(100, self.poll)

    def matches(self, event):
        kind = event.get("event")
        selected = self.filter.get()
        if selected == "중요 로그" and kind in {"partial", "level"}:
            return False
        if selected == "인식" and kind not in {"partial", "final", "speech_start", "file_result"}:
            return False
        if selected == "레벨" and kind != "level":
            return False
        if selected == "오류" and kind not in {"error", "bridge_error", "stderr", "reset_delivery_failed"}:
            return False
        return self.search.get().casefold() in json.dumps(event, ensure_ascii=False).casefold()

    def redraw_logs(self):
        self.log_dirty = False
        selection = self.log_tree.selection()
        position = self.log_tree.yview()[0]
        self.log_tree.delete(*self.log_tree.get_children())
        self.visible_logs = {str(id(e)): e for e in [e for e in self.logs if self.matches(e)][-300:]}
        for key, e in self.visible_logs.items():
            message = e.get("text", e.get("message"))
            if message is None:
                message = json.dumps({k: v for k, v in e.items() if k not in {"event", "time"}}, ensure_ascii=False)
            self.log_tree.insert("", "end", iid=key, values=(e["time"], LABELS.get(e.get("event"), e.get("event")), message))
        if selection and selection[0] in self.visible_logs:
            self.log_tree.selection_set(selection[0])
        self.log_tree.yview_moveto(1 if self.follow_logs.get() else position)

    def details(self, title, text):
        win = tk.Toplevel(self)
        win.title(title)
        win.geometry("760x400")
        field = tk.Text(win, wrap="word", padx=14, pady=14, font=("맑은 고딕", 11))
        field.pack(fill="both", expand=True)
        field.insert("1.0", text)
        field.configure(state="disabled")
        def copy():
            self.clipboard_clear()
            self.clipboard_append(text)
        ttk.Button(win, text="전체 복사", command=copy).pack(pady=8)

    def result_detail(self):
        if self.result_tree.selection():
            idx = self.result_tree.index(self.result_tree.selection()[0])
            self.details("인식 결과", json.dumps(self.results[idx], ensure_ascii=False, indent=2))

    def tree_detail(self, tree):
        if tree.selection():
            self.details("비교 결과", "\n\n".join(map(str, tree.item(tree.selection()[0], "values"))))

    def log_detail(self):
        if self.log_tree.selection():
            self.details("로그 상세", json.dumps(self.visible_logs[self.log_tree.selection()[0]], ensure_ascii=False, indent=2))

    def save_text(self, path, text):
        try:
            Path(path).write_text(text, encoding="utf-8")
            self.status.set(f"저장 완료 · {path}")
        except OSError as exc:
            messagebox.showerror("저장 실패", str(exc))

    def export_results(self):
        p = filedialog.asksaveasfilename(defaultextension=".json", initialfile="asr-results.json", filetypes=[("JSON", "*.json")])
        if p:
            self.save_text(p, json.dumps(list(self.results), ensure_ascii=False, indent=2))

    def export_logs(self):
        p = filedialog.asksaveasfilename(defaultextension=".jsonl", initialfile="asr-log.jsonl", filetypes=[("JSON lines", "*.jsonl")])
        if p:
            self.save_text(p, "\n".join(json.dumps(e, ensure_ascii=False) for e in self.logs) + "\n")

    def selected_stem(self):
        selection = self.record_tree.selection()
        if not selection:
            raise ValueError("녹음 파일에서 행을 선택하세요.")
        return self.artifacts[selection[0]]

    def compare_recording(self):
        if self.process or self.playing or self.scanning:
            return
        try:
            self.wav.set(self.selected_stem() + ".raw.wav")
            self.task.set("WAV 파일 3종 비교")
            self.save_audio.set(True)
            self.task_changed()
            self.start()
        except ValueError as e:
            messagebox.showinfo("파일 선택", str(e))

    def stop_playback(self):
        self.play_stop.set()

    def play_recording(self, version):
        if self.process or self.playing or self.scanning:
            messagebox.showinfo("재생", "진행 중인 테스트 또는 재생을 먼저 중지하세요.")
            return
        try:
            stem = self.selected_stem()
            backend = PLAYBACK[self.play_backend.get()]
            output = self.device_map[self.output.get()] if backend == "device" else None
        except (ValueError, KeyError):
            messagebox.showinfo("재생", "녹음 행과 출력 장치를 선택하세요.")
            return
        self.playing = True
        self.play_stop = threading.Event()
        self.busy(True)
        self.stop_button.configure(state="disabled")
        self.status.set("같은 녹음의 원본 → 처리 후 재생" if version == "both" else "선택한 음성 재생 중")
        stop = self.play_stop
        def play():
            failed = False
            try:
                from tools.asr_lab.comparison import play_pair
                play_pair(stem, ("raw", "clean") if version == "both" else (version,), output, stop,
                          lambda event: self.events.put(("play", {**event, "stem": stem})), backend=backend)
            except Exception as e:
                failed = True
                self.events.put(("play", {"event": "error", "message": str(e)}))
            finally:
                self.events.put(("play", {"event": "playback_end", "failed": failed}))
        threading.Thread(target=play, daemon=True).start()

    def close(self):
        self.closing = True
        if self.integration:
            self.integration.cancel_experience()
        self.stop_playback()
        self.stop()
        if self.process:
            self.status.set("종료 중… 진행 중인 오디오/서버 요청을 정리하고 있습니다")

    def open_customer(self):
        if self.integration is None:
            self.open_integration()
        if self.customer is None:
            from tools.asr_lab.customer import CustomerWindow
            self.customer = CustomerWindow(self)
        self.customer.deiconify()
        self.customer.lift()

    def open_integration(self):
        if self.integration is None:
            from tools.asr_lab.integration import IntegrationWindow
            self.integration = IntegrationWindow(self)
            for event in self.logs:
                self.integration.observe(event)
        self.integration.deiconify()
        self.integration.lift()


def main():
    if not PYTHON.is_file():
        messagebox.showerror("ASR Lab", "프로젝트의 .venv 가상환경을 먼저 설치하세요.")
        return
    app = Lab()
    if "--integration" in sys.argv:
        app.task.set("AI-Clerk 연동 테스트")
        app.task_changed()
        app.open_integration()
    if "--customer" in sys.argv:
        app.server.set("http://127.0.0.1:8791")  # 8788: text test; 8790: optional handset control.
        app.task.set("AI-Clerk 연동 테스트")
        app.task_changed()
        app.open_customer()
        app.withdraw()
        app.integration.withdraw()
    app.mainloop()


if __name__ == "__main__":
    main()
