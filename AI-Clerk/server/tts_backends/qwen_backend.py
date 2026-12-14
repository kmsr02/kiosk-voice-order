"""Pinned qwen3-tts.cpp C ABI, resident CPU-only synthesis inside the speech worker.

Header: Danmoreng/qwen3-tts.cpp@16bb5afcd06311031c72a8488f8d59660dc2fb46
The runtime path is fixed: profiles cannot select arbitrary executable libraries.
"""
import ctypes as C
import os
import json
from pathlib import Path
import numpy as np

RUNTIME = Path(__file__).resolve().parents[2] / '.runtimes/qwen3-tts-0.2.9'


class Params(C.Structure):
    _fields_ = [('max_audio_tokens', C.c_int32), ('temperature', C.c_float),
                ('top_p', C.c_float), ('top_k', C.c_int32), ('n_threads', C.c_int32),
                ('print_progress', C.c_int32), ('print_timing', C.c_int32),
                ('repetition_penalty', C.c_float), ('language_id', C.c_int32),
                ('instruction', C.c_char_p), ('speaker', C.c_char_p),
                ('vocoder_left_context_sec', C.c_float)]


class Result(C.Structure):
    _fields_ = [('audio', C.POINTER(C.c_float)), ('audio_len', C.c_int32),
                ('sample_rate', C.c_int32), ('success', C.c_int32),
                ('error_msg', C.c_void_p), ('t_total_ms', C.c_int64)]


class Capabilities(C.Structure):
    _fields_ = [(name, C.c_int32) for name in ('loaded', 'supports_voice_clone',
                'supports_named_speakers', 'supports_instruction', 'speaker_embedding_dim',
                'speaker_count', 'model_kind')]


def bind(lib):
    signatures = {
        'init': ([], C.c_void_p), 'free': ([C.c_void_p], None),
        'set_backend_preference': ([C.c_int32], C.c_int32),
        'set_cpu_threads': ([C.c_int32], C.c_int32),
        'load_models_with_name': ([C.c_void_p, C.c_char_p, C.c_char_p], C.c_int32),
        'get_model_capabilities': ([C.c_void_p], Capabilities),
        'get_available_speakers': ([C.c_void_p], C.c_void_p),
        'get_active_backend_name': ([], C.c_void_p),
        'free_string': ([C.c_void_p], None),
        'synthesize': ([C.c_void_p, C.c_char_p, Params], Result),
        'free_result': ([Result], None),
    }
    for name, (args, result) in signatures.items():
        function = getattr(lib, 'qwen3_tts_' + name)
        function.argtypes, function.restype = args, result
    return lib


class QwenBackend:
    def __init__(self, profile, threads):
        self.profile, self.threads, self.ctx, self.dll_dir = profile, threads, None, None
        if os.name != 'nt' or C.sizeof(C.c_void_p) != 8:
            raise ValueError('This pinned Qwen runtime requires 64-bit Windows')
        for filename in (profile.model_file, 'qwen-tokenizer-12hz-Q8_0.gguf'):
            if not filename or not (profile.model_path / filename).is_file():
                raise ValueError('Qwen GGUF files missing; run scripts/setup-qwen-tts.py')
        library = RUNTIME / 'qwen3_tts.dll'
        if not library.is_file():
            raise ValueError('Qwen runtime missing; run scripts/setup-qwen-tts.py')
        manifest = json.loads((RUNTIME / 'manifest.json').read_text(encoding='utf-8'))
        if manifest.get('source_revision') != '16bb5afcd06311031c72a8488f8d59660dc2fb46':
            raise ValueError('Qwen runtime ABI version mismatch')
        self.dll_dir = os.add_dll_directory(str(RUNTIME))
        try:
            self.lib = bind(C.CDLL(str(library)))
            if not self.lib.qwen3_tts_set_backend_preference(1):
                raise RuntimeError('Qwen CPU backend unavailable')
            if not self.lib.qwen3_tts_set_cpu_threads(threads):
                raise RuntimeError('Qwen CPU thread configuration failed')
            self.ctx = self.lib.qwen3_tts_init()
            if not self.ctx or not self.lib.qwen3_tts_load_models_with_name(
                    self.ctx, str(profile.model_path).encode('utf-8'), profile.model_file.encode('utf-8')):
                raise RuntimeError('Qwen model load failed')
            caps = self.lib.qwen3_tts_get_model_capabilities(self.ctx)
            if not caps.loaded or caps.model_kind != 2 or not caps.supports_named_speakers:
                raise ValueError('Qwen model is not a loaded CustomVoice model')
            if profile.instruction and not caps.supports_instruction:
                raise ValueError('This Qwen model does not support style instructions')
            self.backend_name = self._string(self.lib.qwen3_tts_get_active_backend_name())
            speakers = self._string(self.lib.qwen3_tts_get_available_speakers(self.ctx)).splitlines()
            if profile.speaker not in speakers:
                raise ValueError('Selected speaker is absent from this model')
        except BaseException:
            self.close()
            raise

    def _string(self, pointer):
        if not pointer:
            return ''
        try:
            return C.string_at(pointer).decode('utf-8')
        finally:
            self.lib.qwen3_tts_free_string(pointer)

    def synthesize(self, text):
        if not isinstance(text, str) or not text.strip() or len(text) > 1000:
            raise ValueError('Qwen announcements must contain 1..1000 characters')
        if not self.ctx:
            raise RuntimeError('Qwen model is closed')
        # Korean codec language ID from the pinned native header. No pitch manipulation.
        params = Params(1024, .9, 1.0, 50, self.threads, 0, 0, 1.05, 2064,
                        self.profile.instruction.encode('utf-8'), self.profile.speaker.encode('utf-8'), 2.0)
        result = self.lib.qwen3_tts_synthesize(self.ctx, text.encode('utf-8'), params)
        try:
            if not result.success or not result.audio or result.sample_rate != 24000:
                raise RuntimeError('Qwen synthesis failed or returned invalid audio')
            if not 0 < result.audio_len <= 24000 * 120:
                raise ValueError('Invalid Qwen output length')
            # 12.5 codec frames/second, 1920 samples/frame. Reject a capped/truncated result.
            if result.audio_len >= params.max_audio_tokens * 1920:
                raise ValueError('Qwen reached generation limit; shorten the announcement')
            samples = np.ctypeslib.as_array(result.audio, shape=(result.audio_len,)).copy()
            if not np.isfinite(samples).all():
                raise ValueError('Non-finite Qwen audio')
            return samples, int(result.sample_rate)
        finally:
            self.lib.qwen3_tts_free_result(result)

    def close(self):
        if self.ctx:
            self.lib.qwen3_tts_free(self.ctx)
            self.ctx = None
        if self.dll_dir:
            self.dll_dir.close()
            self.dll_dir = None

    def __del__(self):
        self.close()
