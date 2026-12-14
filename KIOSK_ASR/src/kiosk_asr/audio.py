from __future__ import annotations

import base64
import json
import math
import queue
import threading
import time
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import sounddevice as sd

from .pipeline import Pipeline, RATE
from .playback import play_wav
from .barge_in import PreRoll, AnyStop, split_prompt


def level(samples):
    x = np.asarray(samples, dtype=np.float32)
    rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    return {"rms_dbfs": round(20 * math.log10(max(rms, 1e-12)), 1),
            "peak_dbfs": round(20 * math.log10(max(peak, 1e-12)), 1),
            "clipped": int(np.count_nonzero(np.abs(x) >= .999))}


def read_wav(path):
    with wave.open(str(path), "rb") as f:
        if f.getsampwidth() != 2:
            raise ValueError("Use 16-bit PCM WAV for file comparison")
        rate, channels = f.getframerate(), f.getnchannels()
        data = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(np.float32) / 32768
    return data.reshape(-1, channels).mean(axis=1), rate


class Recording:
    """Opt-in paired WAV recording. Raw is before software gain/resampling."""

    def __init__(self, directory: Path | None, rate: int, mode: str):
        self.files = []
        self.stem = None
        if directory:
            directory.mkdir(parents=True, exist_ok=True)
            self.stem = directory / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8] + "-" + mode)
            for label, sr in (("raw", rate), ("clean", RATE)):
                f = wave.open(str(self.stem) + f".{label}.wav", "wb")
                f.setnchannels(1)
                f.setsampwidth(2)
                f.setframerate(sr)
                self.files.append(f)

    def write(self, raw=None, clean=None):
        for f, x in zip(self.files, (raw, clean)):
            if x is not None and len(x):
                pcm = (np.clip(x, -1, 32767 / 32768) * 32768).astype("<i2")
                f.writeframes(pcm.tobytes())

    def close(self, metadata):
        for f in self.files:
            f.close()
        if self.stem:
            Path(str(self.stem) + ".json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")


class Handset:
    def __init__(self, pipeline: Pipeline, input_device, output_device=None,
                 sample_rate=None, wait_s=10.0, record_dir=None, levels=False, emit=lambda _: None):
        self.pipeline, self.input_device, self.output_device = pipeline, input_device, output_device
        info = sd.query_devices(input_device, "input")
        self.input_identity = (info["name"], info["hostapi"])
        self.rate = int(sample_rate or info["default_samplerate"])
        sd.check_input_settings(device=input_device, channels=1, dtype="float32", samplerate=self.rate)
        if output_device is not None:
            sd.query_devices(output_device, "output")
        self.wait_s, self.record_dir, self.levels, self.emit = wait_s, record_dir, levels, emit
        self._stream = None
        self._gate = threading.Lock()
        self._accepting = False
        self._pre_roll = None
        self._continuous_ready = False

    @contextmanager
    def capture(self):
        """One device stream per listening/session lifetime, not per utterance."""
        if self._stream is not None:
            yield self
            return
        current = sd.query_devices(self.input_device, "input")
        if (current["name"], current["hostapi"]) != self.input_identity:
            raise RuntimeError("input_device_changed: reselect the USB handset")
        self._blocks = queue.Queue(maxsize=25)  # 500 ms; fail rather than lose audio silently
        self._fault = threading.Event()
        self._continuous_ready = False

        def callback(data, frames, timing, status):
            with self._gate:
                if not self._accepting:
                    # Retain only this armed prompt's last 300 ms.
                    if self._pre_roll is not None:
                        self._pre_roll.append(data[:, 0])
                        if status:
                            self._fault.set()
                    return
                if status:
                    self._fault.set()
                try:
                    self._blocks.put_nowait(data[:, 0].copy())
                except queue.Full:
                    self._fault.set()

        try:
            with sd.InputStream(device=self.input_device, samplerate=self.rate, channels=1,
                                dtype="float32", blocksize=self.rate // 50, latency="low", callback=callback) as stream:
                self._stream = stream
                self.emit({"event": "input_open", "sample_rate": self.rate})
                yield self
        finally:
            with self._gate:
                self._accepting = False
                self._pre_roll = None
            self._stream = None
            self._continuous_ready = False
            self.emit({"event": "input_closed"})

    def listen(self, cancelled: threading.Event):
        """Continuous standalone recognition; preserve queued audio and DSP state."""
        if cancelled.is_set():
            return
        with self.capture():
            while not cancelled.is_set():
                self.record(cancelled, continuous=True)

    def record(self, cancelled: threading.Event, *, continuous=False, prepared=False,
               on_speech=None, playback_done=None, check_playback=lambda: None) -> str | None:
        if cancelled.is_set():
            return None
        if self._stream is None:
            with self.capture():
                return self.record(cancelled, continuous=continuous)
        pipe = self.pipeline
        if not prepared and (not continuous or not self._continuous_ready):
            pipe.reset(self.rate)
            with self._gate:
                while not self._blocks.empty():
                    self._blocks.get_nowait()
                self._fault.clear()
                self._accepting = True
            self._continuous_ready = continuous
        baseline = pipe.metrics()

        recording = Recording(self.record_dir, self.rate, pipe.config.denoiser)
        started = last_data = time.monotonic()
        last_meter = started
        meter_parts = []
        text, status_name = None, "cancelled"
        speech_started = False
        try:
            self.emit({"event": "listening", "sample_rate": self.rate,
                       "denoiser": pipe.config.denoiser, "continuous": continuous})
            while not cancelled.is_set():
                check_playback()
                if self._fault.is_set():
                    raise RuntimeError("audio_overflow: utterance discarded; reduce CPU load")
                now = time.monotonic()
                if not self._stream.active or now - last_data > 3:
                    raise RuntimeError("audio_disconnected")
                speech_active = pipe.speech_seen if getattr(pipe, "raw_asr", False) else pipe.stream is not None
                # Start the silence timeout after the remaining prompt finishes.
                if not speech_started and playback_done is not None and not playback_done.is_set():
                    started = now
                if not speech_active and now - started > self.wait_s:
                    status_name = "no_speech"
                    # Raw ASR also runs during silence; discard that stream at
                    # the next listen, rather than accumulating it indefinitely.
                    if getattr(pipe, "raw_asr", False):
                        self._continuous_ready = False
                    return None
                if now - started > self.wait_s + pipe.config.max_speech_s + 5:
                    raise RuntimeError("capture_timeout")
                try:
                    block = self._blocks.get(timeout=0.1)
                except queue.Empty:
                    continue
                last_data = time.monotonic()
                if self.levels:
                    meter_parts.append(block)
                    if now - last_meter >= .5:
                        raw = np.concatenate(meter_parts)
                        self.emit({"event": "level", "raw": level(raw),
                                   "after_gain": level(np.clip(raw * 10 ** (pipe.config.gain_db / 20), -1, 1))})
                        last_meter, meter_parts = now, []
                clean, events = pipe.feed(block)
                # Raw ASR creates a stream even in silence. Only VAD onset
                # or a finalized utterance may interrupt the speaker.
                if not speech_started and (getattr(pipe, "speech_seen", False) or events):
                    speech_started = True
                    started = time.monotonic()
                    if on_speech:
                        on_speech()
                recording.write(block, clean)
                if self._fault.is_set():
                    raise RuntimeError("audio_overflow: utterance discarded")
                if events:
                    text = " ".join(e["text"] for e in events).strip()
                    status_name = "final" if text else "unrecognized"
                    return text
            return None
        except Exception:
            status_name = "error"
            raise
        finally:
            if not continuous:
                with self._gate:
                    self._accepting = False
            metrics = {key: round(value - baseline[key], 4) for key, value in pipe.metrics().items() if key != "rtf"}
            metrics["rtf"] = round(metrics["processing_s"] / max(metrics["audio_s"], 1e-9), 4)
            metadata = {"status": status_name, "text": text, "denoiser": pipe.config.denoiser,
                        "gain_db": pipe.config.gain_db, "continuous": continuous,
                        "alignment": "processing delay retained; no time or loudness normalization", **metrics}
            metadata.update(pipe.asr_metadata())
            metadata.update({"vad_threshold": pipe.config.vad_threshold,
                             "silence_s": pipe.config.silence_s,
                             "min_speech_s": pipe.config.min_speech_s,
                             "max_speech_s": pipe.config.max_speech_s})
            recording.close(metadata)
            self.emit({"event": "capture_end", **metadata})
            if recording.stem:
                self.emit({"event": "artifact", "stem": str(recording.stem), **metadata})

    def play(self, audio, cancelled):
        if not audio or audio.get("mimeType") != "audio/wav":
            raise RuntimeError("AI-Clerk did not return a WAV prompt")
        return play_wav(base64.b64decode(audio["base64"], validate=True), self.output_device,
                        cancelled, self.emit, sd, context={"purpose": "clerk_prompt"})


    def play_and_record(self, question, cancelled, on_listening=lambda: None):
        """Drain the required prefix; recognize while the remainder plays.

        OutputStream's normal exit drains queued audio. Submission progress is
        never treated as an audible word timestamp.
        """
        if cancelled.is_set():
            return None
        if self._stream is None:
            with self.capture():
                return self.play_and_record(question, cancelled, on_listening)
        audio, window = question["audio"], question["inputWindow"]
        if audio.get("mimeType") != "audio/wav":
            raise ValueError("AI-Clerk did not return WAV")
        before, after = split_prompt(base64.b64decode(audio["base64"], validate=True), window)
        self.pipeline.reset(self.rate)
        self._continuous_ready = False
        interrupted, done = threading.Event(), threading.Event()
        outcome = {}
        thread = None

        def check_playback():
            if "error" in outcome:
                raise outcome["error"]

        def play_tail():
            try:
                outcome["played"] = play_wav(after, self.output_device,
                    AnyStop(cancelled, interrupted), self.emit, sd,
                    context={"purpose": "clerk_prompt", "segment": "remainder"})
            except Exception as exc:
                outcome["error"] = exc
            finally:
                done.set()

        try:
            with self._gate:
                self._accepting = False
                while not self._blocks.empty():
                    self._blocks.get_nowait()
                self._fault.clear()
                self._pre_roll = PreRoll(round(self.rate * .3))
            if not play_wav(before, self.output_device, cancelled, self.emit, sd,
                            context={"purpose": "clerk_prompt", "segment": "required"}):
                return None
            if cancelled.is_set():
                return None
            with self._gate:
                if self._fault.is_set():
                    raise RuntimeError("audio_overflow: pre-roll discarded")
                pre_roll = self._pre_roll.take()
                self._pre_roll = None
                if len(pre_roll):
                    self._blocks.put_nowait(pre_roll)
                self._accepting = True
            self.emit({"event": "input_opened", "questionId": question["id"],
                       "after_ms": window["afterMs"], "pre_roll_ms": len(pre_roll) * 1000 / self.rate})
            on_listening()
            if after is not None:
                thread = threading.Thread(target=play_tail, daemon=True)
                thread.start()
            else:
                outcome["played"] = True
                done.set()
            text = self.record(cancelled, prepared=True, on_speech=interrupted.set,
                               playback_done=done, check_playback=check_playback)
            if cancelled.is_set():
                return None
            check_playback()
            if thread is not None:
                thread.join(timeout=3)
                if thread.is_alive():
                    raise RuntimeError("prompt_stop_timeout")
            check_playback()
            played = outcome.get("played", False)
            if not played and not interrupted.is_set():
                raise RuntimeError("prompt_not_played")
            return {"status": "played" if played else "interrupted",
                    "playedMs": window["afterMs"], "text": text}
        finally:
            interrupted.set()
            if thread is not None:
                thread.join(timeout=3)
            with self._gate:
                self._accepting = False
                self._pre_roll = None
                while not self._blocks.empty():
                    self._blocks.get_nowait()
