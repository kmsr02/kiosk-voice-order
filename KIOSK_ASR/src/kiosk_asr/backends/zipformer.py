from __future__ import annotations

import numpy as np
import sherpa_onnx as sherpa

from ..models import ASR_FILES


class ZipformerEngine:
    def __init__(self, profile, *, threads=1, beam=False):
        files = [profile.model_path / name for name in ASR_FILES]
        if any(not p.is_file() for p in files):
            raise ValueError("Zipformer files missing; run kiosk-asr download --asr zipformer")
        self.model = sherpa.OnlineRecognizer.from_transducer(
            tokens=str(files[0]), encoder=str(files[1]), decoder=str(files[2]), joiner=str(files[3]),
            num_threads=threads, sample_rate=16000, feature_dim=80,
            decoding_method="modified_beam_search" if beam else "greedy_search",
            enable_endpoint_detection=False, provider="cpu")
        self.streams = set()

    def create_stream(self):
        if self.model is None:
            raise RuntimeError("ASR engine is closed")
        stream = ZipformerStream(self)
        self.streams.add(stream)
        return stream

    def close(self):
        for stream in list(self.streams):
            stream.close()
        self.model = None


class ZipformerStream:
    def __init__(self, engine):
        self.engine = engine
        self.handle = engine.model.create_stream()
        self.text = ""
        self.finished = False

    def _drain(self):
        model = self.engine.model
        while model.is_ready(self.handle):
            model.decode_stream(self.handle)
        result = model.get_result(self.handle)
        self.text = (result if isinstance(result, str) else result.text).strip()

    def push(self, samples):
        if self.finished or self.handle is None:
            raise RuntimeError("ASR stream is finished or closed")
        self.handle.accept_waveform(16000, samples)
        self._drain()

    def finish(self):
        if not self.finished:
            # This right-context padding is specific to the old Zipformer model.
            self.push(np.zeros(12800, dtype=np.float32))
            self.handle.input_finished()
            self._drain()
            self.finished = True
        return self.text

    def close(self):
        self.handle = None
        self.engine.streams.discard(self)
