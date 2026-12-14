"""Retry an empty, short, VAD-confirmed utterance with a second local recognizer."""
from collections import deque

import numpy as np

from .asr import create_engine, load_profile


class ShortSpeechRetry:
    def __init__(self, models, threads, emit):
        self.models, self.threads, self.emit = models, threads, emit
        self.engine = None
        self.unavailable = False
        self.reset()

    def reset(self):
        # Four seconds at 16 kHz, 512 samples/frame. No files or audio uploads.
        self.frames = deque(maxlen=125)
        self.started = False
        self.after_onset = 0

    def feed(self, frame, speech_detected):
        self.frames.append(frame.copy())
        self.started = self.started or speech_detected
        if self.started:
            self.after_onset += len(frame)

    def prepare(self):
        # Loading/first decode can exceed the live capture queue budget. Prepare
        # before opening the microphone, using a disposable silent stream.
        if self.engine is not None or self.unavailable:
            return
        stream = None
        try:
            profile = load_profile("zipformer", self.models)
            self.engine = create_engine(profile, threads=self.threads)
            stream = self.engine.create_stream()
            stream.push(np.zeros(16000, dtype=np.float32))
            stream.finish()  # Never emit or send a warm-up transcript.
        except Exception:
            self.unavailable = True
            self.emit({"event": "asr_retry_unavailable", "engine": "sherpa_zipformer"})
        finally:
            if stream is not None:
                stream.close()

    def recover(self, text):
        # Keep enough onset context; never retry a cropped tail of a long order.
        if text.strip() or not self.started or self.after_onset > 56000 or not self.frames or self.unavailable:
            return text
        self.emit({"event": "asr_retry", "reason": "empty_short_utterance", "engine": "sherpa_zipformer"})
        stream = None
        try:
            if self.engine is None:
                profile = load_profile("zipformer", self.models)
                self.engine = create_engine(profile, threads=self.threads)
            stream = self.engine.create_stream()
            # Preserve the recorded input. Do not stretch/repeat speech, supply a
            # guessed transcript, or prompt the recognizer to answer yes.
            stream.push(np.concatenate(self.frames))
            recovered = stream.finish().strip()
            if recovered:
                self.emit({"event": "asr_recovered", "engine": "sherpa_zipformer"})
                return recovered
        except Exception:
            # Optional local model unavailable: retain an empty result, not consent.
            self.unavailable = True
            self.emit({"event": "asr_retry_unavailable", "engine": "sherpa_zipformer"})
        finally:
            if stream is not None:
                stream.close()
        return text

    def close(self):
        self.reset()
        if self.engine is not None:
            self.engine.close()
            self.engine = None
