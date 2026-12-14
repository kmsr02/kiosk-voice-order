"""Local, owned-process lifecycle. No microphone, orders, or global process kills."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import threading
import urllib.request
from urllib.parse import urlsplit
import uuid

from tools.asr_lab.process_job import ProcessJob


def local_endpoint(url):
    parsed = urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"}
            or parsed.username or parsed.password or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment):
        raise ValueError("통합 테스트 서버 주소는 http://127.0.0.1:포트 형식이어야 합니다.")
    port = parsed.port or 80
    if not 1 <= port <= 65535:
        raise ValueError("서버 포트를 확인하세요.")
    return f"http://127.0.0.1:{port}", port


def health(url):
    endpoint, _ = local_endpoint(url)
    # Local requests must never be routed through an environment HTTP proxy.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(endpoint + "/health", timeout=2) as response:
        value = json.loads(response.read(65536))
    if value.get("status") != "ok" or "catalogVersion" not in value or "provider" not in value:
        raise ValueError("해당 포트의 응답은 AI-Clerk health 형식이 아닙니다.")
    return {key: value[key] for key in ("status", "provider", "catalogVersion")}


class ClerkProcess:
    def __init__(self, emit):
        self.emit = emit
        self.process = None
        self.lock = threading.Lock()
        self.secrets = []
        self.url = None
        self.tts_profile = None
        self.job = None
        self.instance = None

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None

    def _safe(self, text):
        for secret in self.secrets:
            if isinstance(secret, str) and len(secret) >= 8:
                text = text.replace(secret, "[REDACTED]")
        text = re.sub(r"\bsk-[\w-]+", "[REDACTED]", text)
        return re.sub(r"Bearer\s+[^\s\"',}]+", "Bearer [REDACTED]", text, flags=re.I)[:16000]

    def start(self, root, env_file, url, tts_profile=None, *, auto_port=False):
        with self.lock:
            if self.running:
                raise ValueError("이 창에서 실행한 AI-Clerk 서버가 이미 있습니다.")
            root, env_file = Path(root).resolve(), Path(env_file).resolve()
            if not (root / "server/main.js").is_file() or not env_file.is_file():
                raise ValueError("AI-Clerk 프로젝트 폴더와 .env 파일을 확인하세요.")
            node = shutil.which("node")
            if not node:
                raise ValueError("Node.js 22.15 이상이 필요합니다.")
            endpoint, port = local_endpoint(url)
            if not auto_port:
                with socket.socket() as probe:
                    probe.settimeout(.3)
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        raise ValueError("포트를 다른 서버가 사용 중입니다. 사용자 체험 화면의 '연결 초기화 / 재시작'을 누르면 빈 포트로 새 테스트 서버를 실행합니다.")
            from dotenv import dotenv_values
            values = {**dotenv_values(env_file, interpolate=False), **os.environ}
            self.secrets = [v for k, v in values.items() if re.search(r"KEY|TOKEN|SECRET", k, re.I)]
            try:
                self.secrets.extend(json.loads(values.get("KIOSK_TOKENS_JSON") or "{}").values())
            except (ValueError, AttributeError):
                pass
            child_env = {**os.environ, "HOST": "127.0.0.1", "PORT": str(port),
                         "CLERK_TEST_MANAGED": "1", "CLERK_TEST_AUTO_PORT": "1" if auto_port else "0"}
            if tts_profile is not None:
                if tts_profile != "ppaso":
                    raise ValueError("사용자 체험은 설치된 Ppaso 프로필만 지원합니다.")
                profile = root / "server/tts_profiles/ppaso.json"
                python = root / ".venv-speech/Scripts/python.exe"
                if not profile.is_file() or not python.is_file():
                    raise ValueError("AI-Clerk의 Ppaso 프로필과 음성 실행 환경을 먼저 설치하세요.")
                child_env.update(LOCAL_TTS_PROFILE=str(profile), SPEECH_PYTHON=str(python),
                                 SPEECH_CPU_THREADS="4", CLERK_TEST_TTS="ppaso")
            host = Path(__file__).with_name("clerk_host.mjs")
            job = ProcessJob()
            try:
                process = subprocess.Popen([node, f"--env-file={env_file}", str(host), str(root)], cwd=root,
                                       env=child_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                       bufsize=1, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                try:
                    job.assign(process)
                    process.stdin.write('{"command":"launch"}\n')
                    process.stdin.flush()
                except Exception:
                    process.terminate()
                    process.communicate(timeout=5)
                    raise
            except Exception:
                job.close()
                raise
            self.process = process
            self.job = job
            instance = self.instance = uuid.uuid4().hex
            self.url = endpoint
            self.tts_profile = tts_profile
            def read():
                for line in process.stdout:
                    safe = self._safe(line.rstrip())
                    try:
                        event = json.loads(safe)
                    except ValueError:
                        event = None
                    if isinstance(event, dict) and event.get("event") in {"server_ready", "server_error", "server_preparing", "tts_ready"}:
                        if event['event'] == 'server_ready' and self.process is process:
                            self.url = local_endpoint(f"http://127.0.0.1:{event['port']}")[0]
                        self.emit({**event, "instance": instance})
                    self.emit({"event": "server_log", "message": safe, "instance": instance})
                process.stdout.close()
                process.wait()
                job.close()  # Also clear any TTS child if Node exited unexpectedly.
                if process.stdin and not process.stdin.closed:
                    process.stdin.close()
                self.emit({"event": "server_exit", "returncode": process.returncode, "instance": instance})
            threading.Thread(target=read, daemon=True).start()
            return endpoint

    def stop(self):
        """Only this Popen handle; never terminate an externally started server."""
        with self.lock:
            process = self.process
            if process is None or process.poll() is not None:
                if self.job:
                    self.job.close()
                return
            try:
                process.stdin.write('{"command":"stop"}\n')
                process.stdin.flush()
            except (OSError, ValueError):
                pass
            try:
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=5)
                    self.emit({"event": "server_log", "message": "소유한 테스트 서버가 응답하지 않아 강제 종료했습니다."})
            finally:
                if self.job:
                    self.job.close()
