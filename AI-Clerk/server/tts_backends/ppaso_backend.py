"""Resident CPU Ppaso. Fixed installed SDK, interchangeable compatible weights.

Model profiles never select Python code; G2P always comes from our pinned install.
No network, separate subprocess, device playback, or sample-rate manipulation.
"""
import importlib.util
from pathlib import Path
import re
import sys
import uuid
from types import FunctionType

import numpy as np

SDK_ROOT = Path(__file__).resolve().parents[2] / '.models/ppaso-tts'


def pronunciation_g2p(original):
    """Instance-local word pronunciation; never rewrite menu text or SDK files.

    Ppaso's default /e i t ɨ/ for 에이드 was rendered as 에이즈/에이스.
    The voiced /d/ preserves the intended intervocalic ㄷ in this voice.
    Compound menu names can be split into 에이 + 드 by the upstream analyzer.
    Override the literal word span before that split, including suffixes.
    """
    namespace = dict(original.__globals__)
    original_word = namespace['_phones_for_word']

    def menu_word(word, lexicon, mecab):
        if '에이드' not in word:
            return original_word(word, lexicon, mecab)
        phones = []
        for part in re.split('(에이드)', word):
            if part == '에이드':
                phones.extend(['e', 'i', 'd', 'ɨ'])
            elif part:
                phones.extend(original_word(part, lexicon, mecab))
        return namespace['_apply_morpheme_phonology'](phones)

    namespace['_phones_for_word'] = menu_word
    ipa = namespace['text_to_ipa']
    namespace['text_to_ipa'] = FunctionType(ipa.__code__, namespace, ipa.__name__, ipa.__defaults__, ipa.__closure__)
    return FunctionType(original.__code__, namespace, original.__name__, original.__defaults__, original.__closure__)


def load_sdk(threads):
    source = SDK_ROOT / 'example/ppaso_tts.py'
    if not source.is_file() or not (SDK_ROOT / 'runtime/data/g2p_mfa.py').is_file():
        raise ValueError('Ppaso not installed; run scripts/setup-tts-candidates.py --model ppaso')
    # Private module per backend: a second instance cannot change the first one's thread policy.
    name = '_clerk_ppaso_' + uuid.uuid4().hex
    spec = importlib.util.spec_from_file_location(name, source)
    sdk = importlib.util.module_from_spec(spec)
    sys.modules[name] = sdk  # required by upstream dataclasses during module initialization
    try:
        spec.loader.exec_module(sdk)
    finally:
        sys.modules.pop(name, None)
    original_g2p = sdk._import_runtime_g2p
    def kiosk_g2p(_model_dir):
        g2p, vocabulary = original_g2p(SDK_ROOT)
        return pronunciation_g2p(g2p), vocabulary
    sdk._import_runtime_g2p = kiosk_g2p

    class CPUBackend(sdk._ONNXBackend):
        def __init__(self, model_dir, device='cpu'):
            import onnxruntime as ort
            options = ort.SessionOptions()
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
            options.log_severity_level = 3
            options.add_session_config_entry('session.intra_op.allow_spinning', '0')
            options.add_session_config_entry('session.inter_op.allow_spinning', '0')
            self.sessions = {
                part: ort.InferenceSession(str(model_dir / 'onnx' / f'{part}.onnx'),
                    sess_options=options, providers=['CPUExecutionProvider'])
                for part in ('text_encoder', 'variance', 'acoustic', 'vocoder')}

    sdk._ONNXBackend = CPUBackend
    return sdk


class PpasoBackend:
    def __init__(self, profile, threads):
        required = [profile.model_path / 'config.json'] + [profile.model_path / 'onnx' / f'{part}.onnx'
                    for part in ('text_encoder', 'variance', 'acoustic', 'vocoder')]
        if not all(path.is_file() for path in required):
            raise ValueError('Ppaso model missing; run scripts/setup-tts-candidates.py --model ppaso')
        sdk = load_sdk(threads)
        self.rate = int(sdk.SAMPLE_RATE)
        self.model = sdk.PpasoTTS(profile.model_path, backend='onnx', device='cpu')

    def synthesize(self, text):
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError('Invalid Ppaso speech text')
        chunks = []
        try:
            for sentence in re.split(r'(?<=[.!?])\s+', text.strip()):
                if not sentence:
                    continue
                audio = np.asarray(self.model.synthesize(sentence), dtype=np.float32)
                if audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
                    raise ValueError('Ppaso generated invalid mono audio')
                chunks.append(audio)
                if sum(chunk.size for chunk in chunks) > self.rate * 120:
                    raise ValueError('Ppaso output exceeds two minutes')
            return np.concatenate(chunks), self.rate
        finally:
            self.model._phc_cache.clear()  # never accumulate customer text over server lifetime
