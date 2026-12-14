"""Exact prompt splits and a bounded, memory-only microphone pre-roll."""
import io
import math
import wave
from collections import deque

import numpy as np

from .playback import decode_wav


class PreRoll:
    def __init__(self, samples):
        self.limit = samples
        self.parts = deque()
        self.size = 0

    def append(self, block):
        self.parts.append(block.copy())
        self.size += len(block)
        while self.size > self.limit:
            excess = self.size - self.limit
            first = self.parts.popleft()
            if len(first) > excess:
                self.parts.appendleft(first[excess:])
                self.size -= excess
            else:
                self.size -= len(first)

    def take(self):
        result = np.concatenate(self.parts) if self.parts else np.empty(0, np.float32)
        self.parts.clear()
        self.size = 0
        return result


class AnyStop:
    def __init__(self, *events):
        self.events = events

    def is_set(self):
        return any(event.is_set() for event in self.events)


def split_prompt(raw, window):
    samples, rate = decode_wav(raw)
    frame = window.get("frame")
    if (type(frame) is not int or not 0 < frame <= len(samples) or
            window.get("sampleRate") != rate or window.get("preRollMs") != 300 or
            window.get("afterMs") != math.ceil(frame * 1000 / rate)):
        raise ValueError("Invalid prompt input window")

    def encode(part):
        output = io.BytesIO()
        with wave.open(output, "wb") as wav:
            wav.setparams((samples.shape[1], 2, rate, 0, "NONE", "not compressed"))
            wav.writeframes(part.tobytes())
        return output.getvalue()

    return encode(samples[:frame]), encode(samples[frame:]) if frame < len(samples) else None
