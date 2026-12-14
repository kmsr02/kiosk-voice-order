"""Separate test-only AI-Clerk window; all Tk access stays on the UI thread."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from tools.asr_lab.clerk_process import ClerkProcess, health, local_endpoint

PHASES = {"idle": "대기", "starting": "시작", "playing": "안내 재생", "listening": "음성 입력",
          "processing": "AI 응답 대기", "complete": "완료", "error": "오류", "service": "이용 방식",
          "category": "분류 선택", "menu": "메뉴 선택", "options": "옵션 선택", "add_confirm": "담기 확인"}


class IntegrationWindow(tk.Toplevel):
    def __init__(self, lab):
        super().__init__(lab)
        self.lab = lab
        self.title("AI-Clerk 연동 모니터 · ASR Lab")
        self.geometry(f"720x820+{max(0, self.winfo_screenwidth() - 740)}+40")
        self.minsize(620, 650)
        self.protocol("WM_DELETE_WINDOW", self.withdraw)
        self.events = queue.Queue()
        self.manager = ClerkProcess(self.events.put)
        self.operation = False
        self.shutting_down = False
        self.question_id = None
        self.pending_experience = False
        self.experience_ready = False
        self.cancel_begin = False
        self.restarting = False
        self.restart_pending = False
        self.restart_from = None
        self.item_names = {}
        self.project = tk.StringVar(value=str(Path(__file__).resolve().parents[3] / "AI-Clerk"))
        self.connection = tk.StringVar(value="서버 미확인 · 연결 확인 또는 서버 실행을 누르세요")
        self.phase = tk.StringVar(value="연동 대기")
        self.session = tk.StringVar(value="세션 없음")
        self.latency = tk.StringVar(value="응답 시간 —")
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="AI-Clerk 연동 테스트", font=("맑은 고딕", 17, "bold")).pack(anchor="w")
        ttk.Label(body, text="ASR 창: 음성·인식 결과  /  이 창: 서버·응답·주문 상태").pack(anchor="w", pady=(3, 10))
        self.settings = []
        for label, var in (("AI-Clerk 프로젝트", self.project), ("서버 주소", lab.server),
                           ("서버 .env / 인증 설정", lab.clerk_env), ("키오스크 ID", lab.kiosk)):
            row = ttk.Frame(body)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=label, width=23).pack(side="left")
            entry = ttk.Entry(row, textvariable=var)
            entry.pack(side="left", fill="x", expand=True)
            self.settings.append(entry)
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=8)
        self.launch = ttk.Button(buttons, text="① AI-Clerk 서버 실행", command=self.start_server)
        self.launch.pack(side="left")
        self.check = ttk.Button(buttons, text="연결 확인", command=self.check_server)
        self.check.pack(side="left", padx=6)
        self.stop_server_button = ttk.Button(buttons, text="서버 종료", command=self.stop_server)
        self.stop_server_button.pack(side="left")
        ttk.Label(body, textvariable=self.connection, wraplength=650).pack(anchor="w")
        controls = ttk.Frame(body)
        controls.pack(fill="x", pady=10)
        self.begin = ttk.Button(controls, text="② 수화기 연동 시작", command=self.begin_bridge)
        self.begin.pack(side="left")
        ttk.Button(body, text="사용자 체험 화면 · Ppaso", command=lab.open_customer).pack(anchor="w")
        self.end = ttk.Button(controls, text="연동 중지 / 세션 초기화", command=lab.stop)
        self.end.pack(side="left", padx=6)
        ttk.Button(controls, text="ASR 창 보기", command=lambda: (lab.deiconify(), lab.lift())).pack(side="right")
        status = ttk.Frame(body)
        status.pack(fill="x")
        ttk.Label(status, textvariable=self.phase, font=("맑은 고딕", 12, "bold")).pack(side="left")
        ttk.Label(status, textvariable=self.latency).pack(side="right")
        ttk.Label(body, textvariable=self.session, wraplength=650).pack(anchor="w", pady=4)
        ttk.Label(body, text="서버 실행만으로는 주문을 시작하지 않습니다. 연동 시작 시 API 비용이 발생할 수 있습니다.\n"
                  "기존 서버는 종료하지 않습니다. 이 창의 ×는 숨기기이며, ASR 창 종료 시 직접 실행한 서버도 정리합니다.\n"
                  "이 도구의 결제·출력·직원 호출 신호는 기존 데모 방식으로 처리합니다.", wraplength=570).pack(side="bottom", anchor="w", pady=(6, 0))
        tabs = ttk.Notebook(body)
        tabs.pack(fill="both", expand=True, pady=6)
        self.conversation = self.text_tab(tabs, "음성 → 응답")
        self.order = self.text_tab(tabs, "주문 상태")
        self.logs = self.text_tab(tabs, "서버 / 연동 로그")
        self.lab.after(100, self.poll)

    @staticmethod
    def text_tab(tabs, title):
        frame = ttk.Frame(tabs)
        tabs.add(frame, text=title)
        field = tk.Text(frame, wrap="word", height=8, font=("맑은 고딕", 10), state="disabled", padx=10, pady=10)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=field.yview)
        scroll.pack(side="right", fill="y")
        field.configure(yscrollcommand=scroll.set)
        field.pack(fill="both", expand=True)
        return field

    @staticmethod
    def append(field, text, replace=False):
        field.configure(state="normal")
        if replace:
            field.delete("1.0", "end")
        field.insert("end", text + "\n")
        lines = int(field.index("end-1c").split(".")[0])
        if lines > 2000:
            field.delete("1.0", f"{lines - 2000}.0")
        field.see("end")
        field.configure(state="disabled")

    def background(self, operation, success):
        if self.operation or self.shutting_down:
            return
        self.operation = True
        def work():
            try:
                self.events.put({"event": success, "result": operation()})
            except Exception as exc:
                self.events.put({"event": "operation_error", "message": self.manager._safe(str(exc))})
            finally:
                self.events.put({"event": "operation_done"})
        threading.Thread(target=work, daemon=True).start()

    def start_server(self, tts_profile="ppaso"):
        if self.lab.process:
            return
        root, env, url = self.project.get(), self.lab.clerk_env.get(), self.lab.server.get()
        self.connection.set("서버 시작 중…")
        auto_port = self.lab.customer is not None
        self.background(lambda: self.manager.start(root, env, url, tts_profile=tts_profile,
                                                   auto_port=auto_port), "server_spawned")

    def start_experience(self):
        if self.lab.closing or self.restarting or self.lab.process or self.lab.scanning or self.lab.playing or self.operation or self.pending_experience:
            return
        self.lab.task.set("AI-Clerk 연동 테스트")
        self.lab.task_changed()
        try:
            self.lab.options()
            if self.manager.running and self.manager.tts_profile != "ppaso":
                raise ValueError("기존 테스트 서버를 종료한 다음 Ppaso 체험을 시작하세요.")
        except Exception as exc:
            messagebox.showerror("시작 준비", str(exc), parent=self.lab.customer or self)
            return
        self.pending_experience = True
        self.experience_ready = self.manager.running
        if not self.manager.running:
            self.start_server()

    def cancel_experience(self):
        self.cancel_begin = True
        self.pending_experience = False
        self.experience_ready = False
        self.restart_pending = False
        self.lab.stop()

    def restart_connection(self):
        """Stop the current turn, then replace only our owned server; never auto-order."""
        if self.lab.closing or self.restarting:
            return
        self.cancel_experience()
        self.lab.stop_playback()
        self.restarting = self.restart_pending = True
        self.restart_from = self.manager.instance
        self.connection.set("연결 초기화 중 · 현재 입력과 주문 세션을 정리하고 있습니다…")
        if self.lab.customer:
            self.lab.customer.stopping = True
            self.lab.customer.clear_order()
            self.lab.customer.phase.set("연결 초기화 중 · 잠시 기다려 주세요")

    def _restart_server(self):
        root, env, url = self.project.get(), self.lab.clerk_env.get(), self.lab.server.get()
        self.restart_pending = False
        self.question_id = None
        self.item_names = {}
        self.session.set("세션 없음")
        self.connection.set("최신 코드로 서버와 Ppaso를 다시 준비하고 있습니다…")
        def restart():
            self.manager.stop()
            return self.manager.start(root, env, url, tts_profile="ppaso", auto_port=True)
        self.background(restart, "server_restarted")

    def check_server(self):
        url = self.lab.server.get()
        self.background(lambda: health(url), "health")

    def begin_bridge(self):
        if self.lab.closing or self.restarting:
            return
        if self.lab.process or self.lab.scanning or self.lab.playing:
            messagebox.showinfo("연동", "ASR 테스트/재생/장치 검색이 끝난 후 시작하세요.", parent=self)
            return
        url = self.lab.server.get()
        self.cancel_begin = False
        self.background(lambda: health(url), "begin_ready")

    def stop_server(self):
        if self.lab.process:
            messagebox.showinfo("서버 종료", "먼저 연동을 중지하고 세션 정리가 끝날 때까지 기다려 주세요.", parent=self)
            return
        self.background(self.manager.stop, "server_stopped")

    def shutdown(self):
        # Called only after ASR worker has finished/reset the order session.
        if self.operation:
            return False
        if self.manager.running and not self.shutting_down:
            self.shutting_down = True
            def stop():
                try:
                    self.manager.stop()
                finally:
                    self.events.put({"event": "shutdown_done"})
            self.operation = True
            threading.Thread(target=stop, daemon=True).start()
            return False
        return not self.manager.running

    def observe(self, event):
        kind = event.get("event")
        if kind not in {"bridge_state", "bridge_error", "clerk_request", "clerk_response", "clerk_request_error",
                        "kiosk.signal", "reset_delivery_failed", "process_exit", "playback_format",
                        "playback_fault", "playback_complete", "input_opened"}:
            return
        stamp = event.get("time", datetime.now().strftime("%H:%M:%S"))
        self.append(self.logs, f"[{stamp}] " + json.dumps(event, ensure_ascii=False))
        if kind == "clerk_request" and "text" in event:
            self.append(self.conversation, f"[{stamp}] 사용자 → AI-Clerk\n{event['text'] or '(무응답)'}\n")
        elif kind == "clerk_response":
            self.session.set("세션: " + str(event.get("sessionId") or "—"))
            self.latency.set(f"서버 응답 {event.get('elapsed_ms', 0):,} ms")
            self.append(self.order, json.dumps({k: event.get(k) for k in ("stage", "state", "signals", "ended")},
                                              ensure_ascii=False, indent=2), replace=True)
            question = event.get("question") or {}
            if question.get("id") != self.question_id and question.get("text"):
                self.question_id = question["id"]
                self.append(self.conversation, f"[{stamp}] AI-Clerk → 안내\n{question['text']}\n")
            if question.get("audioError"):
                self.append(self.conversation, "[오류] 안내 음성 생성 실패 — AI-Clerk TTS 설정을 확인하세요.\n")
        elif kind == "bridge_state":
            self.phase.set(PHASES.get(event.get("phase"), event.get("phase", "—")))
        elif kind in {"bridge_error", "clerk_request_error", "reset_delivery_failed"}:
            self.phase.set("연동 오류 · 로그 확인")
        elif kind == "process_exit":
            self.phase.set("연동 종료" if not event.get("returncode") else "연동 오류 · 로그 확인")

    def poll(self):
        for _ in range(100):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            kind = event["event"]
            if event.get("instance") and event["instance"] != self.manager.instance:
                continue  # Late exit/log/ready from the server replaced by restart.
            if kind in {"operation_done", "shutdown_done"}:
                self.operation = False
            elif kind in {"health", "begin_ready"}:
                data = event["result"]
                owner = "이 창에서 실행" if self.manager.running and self.manager.url == local_endpoint(self.lab.server.get())[0] else "기존 서버 연결 · 종료 권한 없음"
                self.connection.set(f"연결 정상 · {data['provider']} · {owner}")
                if kind == "begin_ready" and not self.lab.closing and not self.cancel_begin:
                    self.lab.task.set("AI-Clerk 연동 테스트")
                    self.lab.task_changed()
                    if not self.lab.start() and self.lab.customer:
                        self.lab.customer.phase.set("시작하지 않았습니다 · 준비되면 음성 주문 시작을 눌러 주세요")
            elif kind == "server_ready":
                if self.manager.url:
                    self.lab.server.set(self.manager.url)
                self.connection.set(f"서버 준비 완료 · {self.lab.server.get()} · {event.get('provider')} · TTS {event.get('tts', '미확인')}")
                self.experience_ready = event.get('tts') == 'ppaso'
                self.item_names = event.get('item_names', {})
                if self.restarting and not self.restart_pending and self.manager.instance != self.restart_from:
                    self.restarting = False
                    if self.lab.customer:
                        self.lab.customer.clear_order()
                        self.lab.customer.phase.set("연결 초기화 완료 · 음성 주문 시작을 눌러 주세요")
                        self.lab.customer.question.set("서버와 음성 모델을 새로 준비했습니다.")
                        self.lab.customer.heard.set("인식된 말이 여기에 표시됩니다.")
                        self.lab.customer.cart.set("아직 담긴 메뉴가 없습니다.")
                        self.lab.customer.latency.set("응답 시간 —")
            elif kind in {"server_preparing", "tts_ready"}:
                self.connection.set("Ppaso 준비 완료" if kind == "tts_ready" else event.get("message", "Ppaso 모델 준비 중…"))
            elif kind == "server_exit":
                self.pending_experience = self.experience_ready = False
                self.connection.set(f"직접 실행한 서버 종료 · 코드 {event.get('returncode')}")
                if self.restarting and not self.restart_pending and self.manager.instance != self.restart_from:
                    self.restarting = False
                    if self.lab.customer:
                        self.lab.customer.phase.set("서버가 종료됐습니다 · 연결 초기화 / 재시작을 다시 눌러 주세요")
            elif kind == "server_stopped":
                self.pending_experience = self.experience_ready = False
                self.connection.set("직접 실행한 서버 종료 완료")
            elif kind in {"operation_error", "server_error"}:
                self.pending_experience = False
                if not self.restart_pending:
                    self.restarting = False
                self.connection.set("오류 · " + str(event.get("message") or event.get("code")))
                if self.lab.customer:
                    self.lab.customer.phase.set("연결 준비 실패 · 아래 안내 또는 상세 로그를 확인해 주세요")
            if kind not in {"operation_done", "shutdown_done"}:
                self.append(self.logs, f"[{datetime.now():%H:%M:%S}] " + json.dumps(event, ensure_ascii=False))
        active = self.lab.process is not None
        busy = self.operation or self.shutting_down or self.lab.closing or self.restarting
        for entry in self.settings:
            entry.configure(state="disabled" if active or busy or self.manager.running else "normal")
        self.launch.configure(state="disabled" if active or busy or self.manager.running else "normal")
        self.check.configure(state="disabled" if busy else "normal")
        self.stop_server_button.configure(state="normal" if self.manager.running and not active and not busy else "disabled")
        self.begin.configure(state="disabled" if active or busy else "normal")
        self.end.configure(state="normal" if active and not self.lab.stop_requested else "disabled")
        if self.pending_experience and self.experience_ready and not busy and not active:
            self.pending_experience = False
            self.begin_bridge()
        if (self.restart_pending and not self.operation and not active and not self.lab.playing
                and not self.lab.scanning and not self.lab.closing):
            self._restart_server()
        self.lab.after(100, self.poll)
