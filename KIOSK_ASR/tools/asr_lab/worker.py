"""Test-only process boundary. Reuses production modules without modifying them.

stdin: initial JSON config followed by {"command":"stop"}.
stdout: UTF-8 JSON events. No GUI or microphone access until explicitly started.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
_print_lock = threading.Lock()


def emit(event):
    with _print_lock:
        print(json.dumps({"time": time.strftime("%H:%M:%S"), **event}, ensure_ascii=False), flush=True)


def devices():
    import sounddevice as sd
    hosts = sd.query_hostapis()
    emit({"event": "devices", "devices": [
        {"id": i, "name": d["name"], "host": hosts[d["hostapi"]]["name"],
         "inputs": d["max_input_channels"], "outputs": d["max_output_channels"],
         "rate": int(d["default_samplerate"])} for i, d in enumerate(sd.query_devices())]})


def available_input():
    """Poll the anonymous pipe, never holding a blocking read during shutdown."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt
        available = wintypes.DWORD()
        peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
        peek.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                         ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                         ctypes.POINTER(wintypes.DWORD)]
        peek.restype = wintypes.BOOL
        if not peek(msvcrt.get_osfhandle(sys.stdin.fileno()), None, 0, None, ctypes.byref(available), None):
            if ctypes.get_last_error() in (109, 232):
                return b""
            raise ctypes.WinError(ctypes.get_last_error())
        return os.read(sys.stdin.fileno(), min(available.value, 4096)) if available.value else None
    import select
    return os.read(sys.stdin.fileno(), 4096) if select.select([sys.stdin], [], [], 0)[0] else None


def read_commands(stop, initial, finished):
    # A daemon blocked on TextIOWrapper can hold stdin's buffered lock during
    # interpreter shutdown. Read the OS pipe directly, with one owner for all
    # lines (including the initial configuration and an immediate stop command).
    pending = b""
    first = True
    try:
        while not finished.is_set():
            data = available_input()
            if data is None:
                finished.wait(.03)
                continue
            if not data:
                break
            pending += data
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                value = json.loads(line.decode("utf-8"))
                if first:
                    initial.put(value)
                    first = False
                elif value.get("command") == "stop":
                    stop.set()
                    return
    except (OSError, ValueError) as exc:
        if first:
            initial.put(exc)
            first = False
    finally:
        if first:
            initial.put(ValueError("GUI configuration was not received"))
        stop.set()


def run(options, stop):
    from kiosk_asr.audio import Handset, Recording, read_wav
    from kiosk_asr.pipeline import Config, Pipeline

    def configuration(mode):
        return Config(models=Path(options["models"]), denoiser=mode,
                      threads=int(options["threads"]), gain_db=float(options["gain_db"]),
                      vad_threshold=float(options["vad_threshold"]),
                      silence_s=int(options["silence_ms"]) / 1000,
                      max_speech_s=float(options["max_speech_s"]), beam=options["beam"],
                      asr_profile=options.get("asr_profile", "nemotron"))

    directory = Path(options["record_dir"]) if options.get("record_dir") else None
    if options["task"] == "compare":
        source_path = Path(options["wav"]).resolve()
        samples, rate = read_wav(source_path)
        with source_path.open("rb") as source:
            source_hash = hashlib.file_digest(source, "sha256").hexdigest()
        comparison_settings = {key: options[key] for key in
                               ("gain_db", "vad_threshold", "silence_ms", "max_speech_s", "threads", "beam")}
        provenance = {"source_file": str(source_path), "source_sha256": source_hash,
                      **comparison_settings, "comparison_scope": "denoiser + unchanged VAD/ASR settings"}
        for mode in ("none", "gtcrn", "dpdfnet"):
            if stop.is_set():
                break
            emit({"event": "loading", "denoiser": mode})
            pipe = Pipeline(configuration(mode), lambda e: emit({**e, "denoiser": mode}))
            pipe.reset(rate)
            recording = Recording(directory, rate, mode)
            finals = []
            completed = False
            try:
                for start in range(0, len(samples), rate // 50):
                    if stop.is_set():
                        break
                    raw = samples[start:start + rate // 50]
                    clean, events = pipe.feed(raw)
                    recording.write(raw, clean)
                    finals.extend(events)
                else:
                    clean, events = pipe.finish()
                    recording.write(clean=clean)
                    finals.extend(events)
                    completed = True
                report = {"event": "file_result", "denoiser": mode,
                          "text": " ".join(e["text"] for e in finals),
                          "status": "complete" if completed else "cancelled", **provenance,
                          **pipe.metrics(), **pipe.asr_metadata()}
                emit(report)
            finally:
                try:
                    recording.close({"finals": finals, "denoiser": mode, "completed": completed,
                                     **provenance, **pipe.metrics(), **pipe.asr_metadata()})
                finally:
                    pipe.close()
            if recording.stem:
                emit({"event": "artifact", "stem": str(recording.stem), "denoiser": mode,
                      "text": report["text"], "status": report["status"]})
            del pipe
            gc.collect()
        return

    mode = options["denoiser"]
    emit({"event": "loading", "denoiser": mode})
    pipe = Pipeline(configuration(mode), emit)
    try:
        if stop.is_set():
            return
        audio = Handset(pipe, options["input_device"], options.get("output_device"),
                        options.get("sample_rate"), record_dir=directory, levels=True, emit=emit)
        if options["task"] == "bridge":
            from kiosk_asr.clerk import Bridge, ServerAPI
            from kiosk_asr.cli import kiosk_token
            token = kiosk_token(argparse.Namespace(kiosk=options["kiosk"], clerk_env=Path(options["clerk_env"])))
            bridge = Bridge(ServerAPI(options["server"], options["kiosk"], token, timeout=30), audio, emit)
            # The GUI owns this test session, with no extra local control server/port.
            bridge.run(stop)
            if bridge.snapshot().get("phase") == "error":
                raise RuntimeError("AI-Clerk 연결 오류입니다. 진단 로그를 확인하세요.")
        else:
            audio.listen(stop)
    finally:
        pipe.close()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
    if "--devices" in sys.argv:
        devices()
        return 0
    stop = threading.Event()
    finished = threading.Event()
    reader = None
    try:
        initial = queue.Queue(maxsize=1)
        reader = threading.Thread(target=read_commands, args=(stop, initial, finished), daemon=True)
        reader.start()
        options = initial.get(timeout=10)
        if isinstance(options, Exception):
            raise options
        run(options, stop)
        emit({"event": "done", "cancelled": stop.is_set()})
        return 0
    except Exception as exc:
        emit({"event": "error", "message": str(exc), "type": type(exc).__name__})
        return 1
    finally:
        finished.set()
        if reader:
            reader.join(timeout=1)


if __name__ == "__main__":
    raise SystemExit(main())
