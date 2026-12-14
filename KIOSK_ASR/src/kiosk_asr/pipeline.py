from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Callable

import numpy as np
import sherpa_onnx as sherpa
import soxr

from .models import check_models
from .asr import create_engine, load_profile
from .short_speech import ShortSpeechRetry

RATE = 16000
WINDOW = 512


@dataclass(frozen=True)
class Config:
    models: Path
    denoiser: str = "none"
    threads: int = 1
    gain_db: float = 0.0
    vad_threshold: float = 0.5
    silence_s: float = 0.7
    min_speech_s: float = 0.096
    max_speech_s: float = 20.0
    beam: bool = False
    asr_profile: str | Path = "nemotron"

    def validate(self):
        if self.denoiser not in {"none", "gtcrn", "dpdfnet"}:
            raise ValueError("Unknown denoiser")
        if not 1 <= self.threads <= 16 or not -12 <= self.gain_db <= 24:
            raise ValueError("threads must be 1..16 and gain-db -12..24")
        if not 0 < self.vad_threshold < 1 or not 0.2 <= self.silence_s <= 3:
            raise ValueError("Invalid VAD threshold or silence duration")
        if not 0 < self.min_speech_s <= 0.3 or not 1 <= self.max_speech_s <= 60:
            raise ValueError("Invalid speech duration")


class Pipeline:
    """Raw mode feeds all listening audio to ASR; VAD only controls finalization.

    Explicit GTCRN/DPDFNet comparison modes retain the legacy segmented path.
    """

    def __init__(self, config: Config, emit: Callable[[dict], None] = lambda _: None):
        config.validate()
        started = perf_counter()
        check_models(config.models, config.denoiser, include_asr=False)
        self.config, self.emit = config, emit
        self.raw_asr = config.denoiser == "none"
        self.profile = load_profile(config.asr_profile, config.models)
        self.enhancer = None
        if config.denoiser != "none":
            dc = sherpa.OnlineSpeechDenoiserConfig()
            dc.model.num_threads = config.threads
            if config.denoiser == "gtcrn":
                dc.model.gtcrn.model = str(config.models / "gtcrn_simple.onnx")
            else:
                dc.model.dpdfnet.model = str(config.models / "dpdfnet2.onnx")
            self.enhancer = sherpa.OnlineSpeechDenoiser(dc)
            if self.enhancer.sample_rate != RATE:
                raise ValueError("Use a 16 kHz denoiser model")
        vc = sherpa.VadModelConfig()
        vc.sample_rate = RATE
        vc.num_threads = config.threads
        vc.silero_vad.model = str(config.models / "silero_vad.onnx")
        vc.silero_vad.threshold = config.vad_threshold
        vc.silero_vad.min_speech_duration = config.min_speech_s
        vc.silero_vad.min_silence_duration = config.silence_s
        vc.silero_vad.max_speech_duration = config.max_speech_s
        self.vad = sherpa.VoiceActivityDetector(vc, buffer_size_in_seconds=90)
        self.asr = create_engine(self.profile, threads=config.threads, beam=config.beam)
        self.short_retry = ShortSpeechRetry(config.models, config.threads, emit) if self.profile.engine == "nemo_cpp" else None
        if self.short_retry:
            self.short_retry.prepare()
        self.disposed = False
        self.reset(RATE)
        self.emit({"event": "asr_ready", "initialization_s": round(perf_counter() - started, 3),
                   **self.asr_metadata()})

    def reset(self, input_rate: int):
        if self.disposed:
            raise RuntimeError("Pipeline is closed")
        if input_rate <= 0:
            raise ValueError("Invalid sample rate")
        if getattr(self, "stream", None) is not None:
            self.stream.close()
        self.input_rate = input_rate
        self.resampler = soxr.ResampleStream(input_rate, RATE, 1, dtype="float32") if input_rate != RATE else None
        if self.enhancer:
            self.enhancer.reset()
        self.vad.reset()
        if self.short_retry:
            self.short_retry.reset()
        self.pending = np.empty(0, dtype=np.float32)
        self.preroll = deque(maxlen=10)  # 320 ms, including VAD confirmation delay
        self.stream = None
        self.last_text = ""
        self.speech_seen = False
        self.process_s = 0.0
        self.audio_s = 0.0
        self.denoise_s = 0.0
        self.closed = False

    def feed(self, samples: np.ndarray) -> tuple[np.ndarray, list[dict]]:
        if self.closed:
            raise RuntimeError("Pipeline is finished; reset it before reusing")
        started = perf_counter()
        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        if not np.isfinite(audio).all():
            raise ValueError("Non-finite audio")
        self.audio_s += len(audio) / self.input_rate
        audio = np.clip(audio * (10 ** (self.config.gain_db / 20)), -1, 1)
        if self.resampler:
            audio = self.resampler.resample_chunk(audio)
        clean = self._enhance(audio)
        events = self._consume(clean)
        self.process_s += perf_counter() - started
        return clean, events

    def _enhance(self, audio):
        if not len(audio) or self.enhancer is None:
            return audio
        started = perf_counter()
        result = self.enhancer.run(audio, RATE)
        self.denoise_s += perf_counter() - started
        return np.asarray(result.samples, dtype=np.float32)

    def _text(self):
        return self.stream.text

    def _decode(self, audio):
        self.stream.push(audio)

    def _final(self):
        try:
            text = self.stream.finish()
        finally:
            self.stream.close()
            self.stream = None
        if self.short_retry:
            text = self.short_retry.recover(text)
            self.short_retry.reset()
        event = {"event": "final", "text": text, "denoiser": self.config.denoiser,
                 **self.asr_metadata()}
        self.last_text = ""
        self.speech_seen = False
        self.preroll.clear()
        self.emit(event)
        return event

    def _consume(self, clean):
        events = []
        self.pending = np.concatenate((self.pending, clean))
        offset = 0
        while len(self.pending) - offset >= WINDOW:
            frame = self.pending[offset:offset + WINDOW]
            offset += WINDOW
            self.preroll.append(frame.copy())
            self.vad.accept_waveform(frame)
            if self.short_retry:
                self.short_retry.feed(frame, self.vad.is_speech_detected())
            if self.raw_asr:
                if self.stream is None:
                    self.stream = self.asr.create_stream()
                # Do not wait for VAD onset or crop to its 320 ms preroll. Every
                # original sample since listening began reaches ASR, in order.
                self._decode(frame)
                if self.vad.is_speech_detected() and not self.speech_seen:
                    self.speech_seen = True
                    self.emit({"event": "speech_start"})
            elif self.stream is None and self.vad.is_speech_detected():
                self.speech_seen = True
                self.stream = self.asr.create_stream()
                self.emit({"event": "speech_start"})
                self._decode(np.concatenate(self.preroll))
            elif self.stream is not None:
                self._decode(frame)
            if self.stream is not None:
                text = self._text()
                if text and text != self.last_text:
                    self.last_text = text
                    self.emit({"event": "partial", "text": text})
            while not self.vad.empty():
                if self.stream is not None:
                    events.append(self._final())
                self.vad.pop()
        self.pending = self.pending[offset:].copy()
        return events

    def finish(self) -> tuple[np.ndarray, list[dict]]:
        if self.closed:
            return np.empty(0, dtype=np.float32), []
        started = perf_counter()
        parts, events = [], []
        if self.resampler:
            parts.append(self._enhance(self.resampler.resample_chunk(np.empty(0, dtype=np.float32), last=True)))
        if self.enhancer:
            parts.append(np.asarray(self.enhancer.flush().samples, dtype=np.float32))
        tail = np.concatenate(parts) if parts else np.empty(0, dtype=np.float32)
        events.extend(self._consume(tail))
        if len(self.pending):
            events.extend(self._consume(np.zeros(WINDOW - len(self.pending), dtype=np.float32)))
        self.vad.flush()
        if self.stream is not None:
            if not self.raw_asr or self.speech_seen:
                events.append(self._final())
            else:
                # Silence must not become an order just because raw ASR was open.
                self.stream.close()
                self.stream = None
        while not self.vad.empty():
            self.vad.pop()
        self.closed = True
        self.process_s += perf_counter() - started
        return tail, events

    def metrics(self):
        return {"audio_s": round(self.audio_s, 3), "processing_s": round(self.process_s, 3),
                "denoise_s": round(self.denoise_s, 3),
                "rtf": round(self.process_s / max(self.audio_s, 1e-9), 4)}

    def asr_metadata(self):
        return {"asr_input": "raw_full" if self.raw_asr else "denoised_vad_segment",
                "asr": {**self.profile.metadata(),
                        "runtime_version": getattr(self.asr, "version", "sherpa-onnx")}}

    def close(self):
        """Release native state without emitting/sending an unfinished utterance."""
        if not self.disposed:
            if self.stream is not None:
                self.stream.close()
                self.stream = None
            self.asr.close()
            if self.short_retry:
                self.short_retry.close()
            self.closed = self.disposed = True
