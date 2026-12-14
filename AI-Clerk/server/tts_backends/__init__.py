"""Data-only TTS profiles and replaceable local synthesis engines.

The rest of AI-Clerk only sees mono PCM16 WAV, independent of the model family.
Profiles never import arbitrary Python code or download models at runtime.
"""
from dataclasses import dataclass
import io
import json
import math
from pathlib import Path
from typing import Protocol
import wave

import numpy as np
from korean_speech_text import normalize_korean_speech

DEFAULT_PROFILE = Path(__file__).resolve().parents[1] / 'tts_profiles/default.json'


class Backend(Protocol):
    def synthesize(self, text: str) -> tuple[np.ndarray, int]: ...


@dataclass(frozen=True)
class Profile:
    name: str
    engine: str
    model_path: Path
    voice_path: Path | None = None
    model: str = 'supertonic-3'
    language: str = 'ko'
    speed: float = 1.0
    steps: int = 8
    model_file: str | None = None
    speaker: str = 'sohee'
    instruction: str = ''

    def to_json(self):
        return {key: str(value) if isinstance(value, Path) else value for key, value in vars(self).items()}


def load_profile(path=DEFAULT_PROFILE):
    path = Path(path).resolve()
    value = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict) or value.keys() - Profile.__dataclass_fields__.keys():
        raise ValueError('Invalid or unknown TTS profile fields')
    for field in ('name', 'engine', 'model_path'):
        if not isinstance(value.get(field), str) or not value[field].strip():
            raise ValueError('TTS profile requires ' + field)
    if value['engine'] not in {'supertonic', 'piper', 'qwen_cpp', 'melo', 'ppaso'}:
        raise ValueError('Unsupported TTS engine; register a compatible backend first')
    for field in ('model_path', 'voice_path'):
        if value.get(field) is not None:
            if not isinstance(value[field], str) or not value[field].strip():
                raise ValueError('Invalid TTS path')
            value[field] = (path.parent / value[field]).resolve()
    if value['engine'] == 'supertonic':
        if not value.get('voice_path') or value.get('model', 'supertonic-3') not in {'supertonic-2', 'supertonic-3'}:
            raise ValueError('Supertonic requires a supported model and voice_path')
    speed = value.get('speed', 1.0)
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(speed) or not .7 <= speed <= 1.5:
        raise ValueError('TTS speed must be 0.7..1.5')
    steps = value.get('steps', 8)
    if type(steps) is not int or not 2 <= steps <= 16:
        raise ValueError('TTS steps must be 2..16')
    if value.get('language', 'ko') != 'ko':
        raise ValueError('This kiosk TTS profile currently supports Korean (ko)')
    if not isinstance(value.get('instruction', ''), str) or len(value.get('instruction', '')) > 500:
        raise ValueError('TTS instruction must be at most 500 characters')
    if value['engine'] == 'melo':
        if value.get('model') != 'melo-korean' or value.get('speaker') != 'KR':
            raise ValueError('Melo requires the Korean model and KR speaker')
        if value.get('voice_path') is not None or value.get('model_file') not in {None, 'model.onnx'} or value.get('instruction', ''):
            raise ValueError('Melo KR has a fixed voice; external voice files and instructions are unsupported')
    if value['engine'] == 'ppaso':
        if value.get('model') != 'ppaso-v1' or value.get('speaker') != 'KR-female':
            raise ValueError('Ppaso requires ppaso-v1 and KR-female')
        if value.get('voice_path') is not None or value.get('model_file') is not None or value.get('instruction', '') or speed != 1.0:
            raise ValueError('Ppaso uses a fixed voice and native speed; external voice/instruction unsupported')
    if value['engine'] == 'qwen_cpp':
        if value.get('model_file') not in {'qwen-talker-1.7b-customvoice-Q8_0.gguf', 'qwen-talker-0.6b-customvoice-Q8_0.gguf'}:
            raise ValueError('Qwen requires a supported CustomVoice GGUF filename')
        if value.get('speaker', 'sohee') not in {'sohee', 'vivian', 'serena', 'ono_anna', 'ryan', 'aiden', 'uncle_fu', 'eric', 'dylan'}:
            raise ValueError('Unsupported Qwen speaker')
        if value.get('voice_path') is not None:
            raise ValueError('Qwen CustomVoice uses a named speaker, not Supertonic voice JSON')
        if speed != 1.0:
            raise ValueError('Use the Qwen instruction to adjust pace; speed must stay 1.0')
    return Profile(**value)


class KoreanSpeechBackend:
    """One normalization boundary shared by the order server and voice previews."""
    def __init__(self, engine):
        self.engine = engine

    def synthesize(self, text):
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError('Invalid speech text')
        spoken = normalize_korean_speech(text)
        if len(spoken) > 4000:
            raise ValueError('Normalized speech text exceeds the synthesis limit')
        return self.engine.synthesize(spoken)

    def close(self):
        close = getattr(self.engine, 'close', None)
        if close:
            close()


def create_backend(profile, threads=4) -> Backend:
    return KoreanSpeechBackend(_create_engine(profile, threads))


def _create_engine(profile, threads):
    if type(threads) is not int or not 1 <= threads <= 128:
        raise ValueError('Invalid TTS thread count')
    if profile.engine == 'supertonic':
        from .supertonic_backend import SupertonicBackend
        return SupertonicBackend(profile, threads)
    if profile.engine == 'piper':
        from .piper_backend import PiperBackend
        return PiperBackend(profile, threads)
    if profile.engine == 'qwen_cpp':
        from .qwen_backend import QwenBackend
        return QwenBackend(profile, threads)
    if profile.engine == 'melo':
        from .melo_backend import MeloBackend
        return MeloBackend(profile, threads)
    if profile.engine == 'ppaso':
        from .ppaso_backend import PpasoBackend
        return PpasoBackend(profile, threads)
    raise ValueError('Unsupported TTS backend')


def pcm_wav(samples, sample_rate):
    """Preserve the model's sample rate; never fake a rate to alter pitch/speed."""
    audio = np.asarray(samples, dtype=np.float32)
    if audio.ndim != 1 or not len(audio) or not np.isfinite(audio).all():
        raise ValueError('Invalid mono TTS audio')
    if type(sample_rate) is not int or not 8000 <= sample_rate <= 96000:
        raise ValueError('Invalid TTS sample rate')
    if len(audio) > sample_rate * 120:
        raise ValueError('TTS output exceeds two minutes')
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes((np.clip(audio, -1, 32767 / 32768) * 32768).astype('<i2').tobytes())
    return output.getvalue()
