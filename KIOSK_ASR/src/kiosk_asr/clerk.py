from __future__ import annotations

import json
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ApiError(RuntimeError):
    def __init__(self, status, code):
        self.status, self.code = status, code
        super().__init__(f"AI-Clerk HTTP {status}: {code}")


class ServerAPI:
    def __init__(self, url, kiosk, token, timeout=90):
        self.url, self.timeout = url.rstrip("/"), timeout
        self.headers = {"Content-Type": "application/json", "X-Kiosk-Id": kiosk,
                        "Authorization": "Bearer " + token}

    def call(self, path, body=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        for attempt in range(3):
            req = urllib.request.Request(self.url + path, data=data, headers=self.headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as e:
                try:
                    code = json.load(e).get("error", {}).get("code", "unknown")
                except (ValueError, AttributeError):
                    code = "invalid_error_response"
                if e.code < 500 or attempt == 2:
                    raise ApiError(e.code, code) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if attempt == 2:
                    raise RuntimeError("AI-Clerk connection failed; session may remain active") from None
            time.sleep(.5 * (attempt + 1))  # identical request ID and body on retry


class Bridge:
    def __init__(self, api, audio, emit=lambda _: None):
        self.api, self.audio, self.emit = api, audio, emit
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        self.worker = None
        self.session_id = None
        self.state = {"phase": "idle"}

    def snapshot(self):
        with self.lock:
            return {**self.state, "running": bool(self.worker and self.worker.is_alive())}

    def start(self):
        with self.lock:
            if self.worker and self.worker.is_alive():
                return {"accepted": False, "reason": "already_running"}
            self.cancelled = threading.Event()
            self.state = {"phase": "starting"}
            self.worker = threading.Thread(target=self.run, args=(self.cancelled,), daemon=True)
            self.worker.start()
        return {"accepted": True}

    def reset(self):
        with self.lock:
            self.cancelled.set()
            session = self.session_id
            self.state = {"phase": "stopping"}
        if session:
            self.api.call(f"/v1/sessions/{session}/reset", {})
        return {"accepted": True}

    def _state(self, phase, **fields):
        with self.lock:
            self.state = {"phase": phase, **fields}
        self.emit({"event": "bridge_state", **self.state})

    def _call(self, path, body=None):
        """Diagnostic projection only: never publish credentials or TTS base64."""
        started = time.monotonic()
        event = {"event": "clerk_request", "path": path}
        if body and "text" in body:
            event["text"] = body["text"]
        self.emit(event)
        try:
            reply = self.api.call(path, body)
        except Exception as exc:
            self.emit({"event": "clerk_request_error", "path": path,
                       "error": getattr(exc, "code", type(exc).__name__)})
            raise
        question = reply.get("question") or {}
        self.emit({"event": "clerk_response", "path": path,
                   "elapsed_ms": round((time.monotonic() - started) * 1000),
                   "sessionId": reply.get("sessionId"), "stage": reply.get("stage"),
                   "state": reply.get("state", {}), "ended": reply.get("ended", False),
                   "provider": reply.get("provider"),
                   "question": {key: question.get(key) for key in ("id", "text", "delivered", "interrupted", "inputWindow", "audioError")},
                   "signals": [{key: signal.get(key) for key in ("id", "type", "status")}
                               for signal in reply.get("signals", [])]})
        return reply

    def run(self, cancelled):
        try:
            if cancelled.is_set():
                return
            with self.audio.capture() if hasattr(self.audio, "capture") else nullcontext():
                self._run_session(cancelled)
        except Exception as exc:
            if not cancelled.is_set():
                self._state("error", error=type(exc).__name__)
                self.emit({"event": "bridge_error", "message": str(exc)})

    def _run_session(self, cancelled):
        session = None
        signalled = set()
        try:
            reply = self._call("/v1/sessions", {"requestId": str(uuid.uuid4())})
            session = reply["sessionId"]
            with self.lock:
                self.session_id = session
            path = f"/v1/sessions/{session}"
            while not cancelled.is_set():
                question = reply.get("question")
                if question and question.get("audioError"):
                    reply = self._call(path + "/speech", {"requestId": str(uuid.uuid4()), "questionId": question["id"]})
                    question = reply["question"]
                    if question.get("audioError"):
                        raise RuntimeError("tts_unavailable")
                captured = None
                if question and not question.get("delivered"):
                    self._state("playing", sessionId=session)
                    # Pending/terminal announcements must finish before their signals.
                    if (question.get("inputWindow") and hasattr(self.audio, "play_and_record")
                            and not reply.get("ended")
                            and not any(s["status"] == "pending" for s in reply.get("signals", []))):
                        captured = self.audio.play_and_record(question, cancelled,
                            lambda: self._state("listening", sessionId=session))
                        if captured is None or cancelled.is_set():
                            break
                        acknowledgement = {"questionId": question["id"], "status": captured["status"]}
                        if captured["status"] == "interrupted":
                            acknowledgement["playedMs"] = captured["playedMs"]
                    else:
                        if not self.audio.play(question["audio"], cancelled) or cancelled.is_set():
                            break
                        acknowledgement = {"questionId": question["id"], "status": "played"}
                    reply = self._call(path + "/playback", acknowledgement)
                if cancelled.is_set():
                    break
                signal = next((s for s in reply.get("signals", []) if s["status"] == "pending"), None)
                if signal:
                    if signal['type']=='payment.simulation_requested':
                        self._state('processing', sessionId=session)
                        if cancelled.wait(max(0,signal.get('remainingMs',10000))/1000):
                            break
                    # Preserve AI-Clerk's demo sink. No real payment, printing or staff message.
                    if signal["id"] not in signalled:
                        self.emit({"event": "kiosk.signal", "signalId": signal["id"],
                                   "type": signal["type"], "payload": signal.get("payload"), "simulation": True})
                        signalled.add(signal["id"])
                    reply = self._call(path + f"/signals/{signal['id']}/result",
                                          {"requestId": str(uuid.uuid4()), "status": "completed"})
                    continue
                if reply.get("ended"):
                    self._state("complete", sessionId=session)
                    return
                current = reply.get("question", {})
                if not (current.get("delivered") or current.get("interrupted")):
                    raise RuntimeError("playback_not_confirmed")
                self._state("listening", sessionId=session)
                text = captured["text"] if captured is not None else self.audio.record(cancelled)
                if cancelled.is_set():
                    break
                # Silence is an empty turn so AI-Clerk re-prompts, never consent.
                body = {"requestId": str(uuid.uuid4()), "questionId": reply["question"]["id"], "text": text or ""}
                self._state("processing", sessionId=session)
                reply = self._call(path + "/turns", body)
        except Exception as e:
            if not cancelled.is_set():
                self._state("error", sessionId=session, error=e.code if isinstance(e, ApiError) else type(e).__name__)
                self.emit({"event": "bridge_error", "message": str(e)})
        finally:
            if cancelled.is_set():
                if session:
                    try:
                        self._call(f"/v1/sessions/{session}/reset", {})
                    except Exception:
                        self.emit({"event": "reset_delivery_failed"})
                self._state("idle")


def control_server(bridge, token, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            status, reply = 200, {}
            if self.headers.get("Origin") or not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                status, reply = 401, {"error": "unauthorized"}
            else:
                try:
                    if self.path == "/start":
                        reply = bridge.start()
                    elif self.path == "/reset":
                        reply = bridge.reset()
                    elif self.path == "/state":
                        reply = bridge.snapshot()
                    else:
                        status, reply = 404, {"error": "not_found"}
                except Exception:
                    status, reply = 503, {"error": "clerk_unavailable"}
            raw = json.dumps(reply, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
