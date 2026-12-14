"""NeMo-Speech.cpp v0.2.0 public C ABI, not a subprocess per audio chunk.

Bindings follow include/nemo_speech/asr.h. DLL/model stay loaded between
utterances; stream state stays alive until our external Silero endpoint or EOF.
"""
from __future__ import annotations

import ctypes as C
import os
import struct

import numpy as np

P = C.c_void_p


class Backend(C.Structure):
    _fields_ = [("size", C.c_size_t), ("gpu", C.c_int32)]


class Model(C.Structure):
    _fields_ = [("size", C.c_size_t), ("path", C.c_char_p), ("name", C.c_char_p)]


class Streaming(C.Structure):
    _fields_ = [("size", C.c_size_t), ("chunk_size", C.c_float),
                ("ctc_left_padding", C.c_float), ("ctc_right_padding", C.c_float),
                ("rnnt_right_context", C.c_int32)]


class Endpointing(C.Structure):
    _fields_ = [("size", C.c_size_t), ("enable", C.c_bool),
                ("vad_based", C.c_bool), ("stop_history_eou_ms", C.c_int32)]


class Recognizer(C.Structure):
    _fields_ = [("size", C.c_size_t), ("backend", C.POINTER(Backend)),
                ("model", C.POINTER(Model)), ("streaming", C.POINTER(Streaming)),
                ("decoder", P), ("vad", P), ("endpointing", C.POINTER(Endpointing)),
                ("postproc", P), ("diar", P), ("batching", P)]


class Options(C.Structure):
    _fields_ = [("size", C.c_size_t), ("request_id", C.c_char_p), ("language_code", C.c_char_p),
                ("interim_results", C.c_bool), ("enable_word_time_offsets", C.c_bool),
                ("enable_automatic_punctuation", C.c_bool), ("verbatim_transcripts", C.c_bool),
                ("profanity_filter", C.c_bool), ("stop_history_eou_ms", C.c_int32),
                ("speech_contexts", P), ("speech_context_count", C.c_size_t),
                ("max_alternatives", C.c_int32), ("enable_speaker_diarization", C.c_bool),
                ("max_speaker_count", C.c_int32)]


class Api:
    def __init__(self, dll):
        self.dll = dll  # retain native library for every bound function's lifetime
        signatures = {
            "version": ([], C.c_char_p), "last_error": ([], C.c_char_p),
            "create": ([C.POINTER(Recognizer), C.POINTER(P)], C.c_int),
            "destroy": ([P], None), "recognition_options_default": ([], Options),
            "streaming_recognize": ([P, C.POINTER(Options), C.POINTER(P)], C.c_int),
            "stream_push_f32": ([P, C.POINTER(C.c_float), C.c_size_t, C.c_int32], C.c_int),
            "stream_finish": ([P], C.c_int), "stream_next": ([P, C.POINTER(P)], C.c_int),
            "stream_close": ([P], None), "result_destroy": ([P], None),
            "result_is_final": ([P], C.c_bool),
            "result_transcript": ([P, C.c_size_t], C.c_char_p),
        }
        for name, (args, result) in signatures.items():
            fn = getattr(dll, "nemo_speech_asr_" + name)
            fn.argtypes, fn.restype = args, result
            setattr(self, name, fn)

    def check(self, status):
        if status != 0:
            message = (self.last_error() or b"Unknown native ASR error").decode("utf-8", "replace")
            raise RuntimeError(f"NeMo-Speech.cpp ({status}): {message}")


class NemoEngine:
    def __init__(self, profile):
        self.handle = P()
        self.streams = set()
        self.dll_directory = None
        self.profile = profile
        if os.name != "nt" or struct.calcsize("P") != 8:
            raise ValueError("This NeMo runtime profile requires 64-bit Windows/Python")
        for path in (profile.runtime_path, profile.model_path):
            if path is None or not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"Nemotron file missing: {path}. Run kiosk-asr download --asr nemotron")
        try:
            self.dll_directory = os.add_dll_directory(str(profile.runtime_path.parent))
            self.api = Api(C.CDLL(str(profile.runtime_path)))
            self.version = self.api.version().decode("utf-8")
            # Options are returned by value; do not guess the struct of a newer ABI.
            if self.version != "nemo-speech-asr 0.2.0":
                raise ValueError(f"Unsupported runtime ABI: {self.version}; use the pinned v0.2.0 runtime")
            backend = Backend(C.sizeof(Backend), -1)  # never silently choose a GPU
            model = Model(C.sizeof(Model), str(profile.model_path).encode("utf-8"), None)
            streaming = Streaming(C.sizeof(Streaming), .16, 1.92, 1.92, profile.rnnt_right_context)
            endpoint = Endpointing(C.sizeof(Endpointing), False, False, 800)
            config = Recognizer()
            config.size = C.sizeof(config)
            config.backend, config.model = C.pointer(backend), C.pointer(model)
            config.streaming, config.endpointing = C.pointer(streaming), C.pointer(endpoint)
            # Native VAD/masking/diarization/batching stay off. Existing Silero owns endpoints.
            self.api.check(self.api.create(C.byref(config), C.byref(self.handle)))
            # First CPU graph preparation exceeded the capture queue's 500ms
            # budget in local measurements. Warm up BEFORE opening the handset,
            # with a separate disposable stream, never the user's speech state.
            warmup = self.create_stream()
            try:
                context = profile.rnnt_right_context if profile.rnnt_right_context >= 0 else 13
                warmup.push(np.zeros(max(16000, 2 * (context + 1) * 1280), dtype=np.float32))
                warmup.finish()  # no events, recording, or bridge delivery
            finally:
                warmup.close()
        except BaseException:
            self.close()
            raise

    def create_stream(self):
        if not self.handle:
            raise RuntimeError("ASR engine is closed")
        stream = NemoStream(self)
        self.streams.add(stream)
        return stream

    def close(self):
        for stream in list(self.streams):
            stream.close()
        if self.handle:
            self.api.destroy(self.handle)
            self.handle = P()
        if self.dll_directory:
            self.dll_directory.close()
            self.dll_directory = None


class NemoStream:
    def __init__(self, engine):
        self.engine, self.api = engine, engine.api
        self.handle = P()
        self.text = ""
        self.finished = False
        self.saw_final = False
        options = self.api.recognition_options_default()
        options.language_code = engine.profile.language.encode("utf-8")
        options.interim_results = True
        options.verbatim_transcripts = True  # no unavailable Windows ITN sidecar
        options.enable_automatic_punctuation = True
        self.api.check(self.api.streaming_recognize(engine.handle, C.byref(options), C.byref(self.handle)))

    def _drain(self):
        while True:
            result = P()
            self.api.check(self.api.stream_next(self.handle, C.byref(result)))
            if not result:
                break
            try:
                # Copy before destroying result. Hypotheses replace the entire text.
                self.text = (self.api.result_transcript(result, 0) or b"").decode("utf-8").strip()
                self.saw_final = self.saw_final or self.api.result_is_final(result)
            finally:
                self.api.result_destroy(result)

    def push(self, samples):
        if self.finished or not self.handle:
            raise RuntimeError("ASR stream is finished or closed")
        audio = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1)
        if not np.isfinite(audio).all():
            raise ValueError("Non-finite ASR audio")
        if len(audio):
            self.api.check(self.api.stream_push_f32(self.handle, audio.ctypes.data_as(C.POINTER(C.c_float)), len(audio), 16000))
            self._drain()

    def finish(self):
        if not self.finished:
            if not self.handle:
                raise RuntimeError("ASR stream is closed")
            self.api.check(self.api.stream_finish(self.handle))
            self._drain()
            if not self.saw_final:
                raise RuntimeError("NeMo stream finished without a final result")
            self.finished = True
        return self.text

    def close(self):
        if self.handle:
            self.api.stream_close(self.handle)
            self.handle = P()
        self.engine.streams.discard(self)
