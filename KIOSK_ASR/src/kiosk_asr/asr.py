"""Backend-neutral streaming contract and data-only model profiles.

One engine owns the loaded model; each utterance owns a disposable stream.
Audio is mono float32 at 16 kHz. Partial text is a replacement, not a delta.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Protocol

import numpy as np

from .models import MODEL_NAME


class SpeechStream(Protocol):
    @property
    def text(self) -> str: ...
    def push(self, samples: np.ndarray) -> None: ...
    def finish(self) -> str: ...
    def close(self) -> None: ...


class SpeechEngine(Protocol):
    def create_stream(self) -> SpeechStream: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class Profile:
    name: str
    engine: str
    model_path: Path
    runtime_path: Path | None = None
    language: str = "ko-KR"
    rnnt_right_context: int = 3

    def metadata(self):
        return {k: str(v) if isinstance(v, Path) else v for k, v in asdict(self).items()}


def load_profile(selection: str | Path, models: Path) -> Profile:
    models = models.resolve()
    if str(selection) == "nemotron":
        return Profile("Nemotron 3.5 Q8", "nemo_cpp",
                       models / "nemotron-3.5/nemotron-3.5-asr-streaming-0.6b.q8_0.gguf",
                       models.parent / "runtimes/nemo-speech-0.2.0-windows-x86_64-cpu/bin/nemo_speech_asr_c.dll")
    if str(selection) == "zipformer":
        return Profile("Zipformer Korean (legacy)", "sherpa_zipformer", models / MODEL_NAME)
    path = Path(selection).resolve()
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("ASR profile must be a JSON object")
    unknown = data.keys() - Profile.__dataclass_fields__.keys()
    if unknown:
        raise ValueError(f"Unknown ASR profile fields: {sorted(unknown)}")
    for key in ("name", "engine", "model_path"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"ASR profile requires {key}")
    if data["engine"] not in {"nemo_cpp", "sherpa_zipformer"}:
        raise ValueError(f"Unsupported ASR engine: {data['engine']}")
    for key in ("model_path", "runtime_path"):
        if data.get(key) is not None:
            if not isinstance(data[key], str) or not data[key].strip():
                raise ValueError(f"Invalid profile path: {key}")
            data[key] = (path.parent / data[key]).resolve()
    if data["engine"] == "nemo_cpp" and not data.get("runtime_path"):
        raise ValueError("nemo_cpp requires runtime_path (C ABI library)")
    if not isinstance(data.get("language", "ko-KR"), str) or not data.get("language", "ko-KR").strip():
        raise ValueError("Invalid profile language")
    context = data.get("rnnt_right_context", 3)
    if type(context) is not int or context not in {-1, 0, 1, 3, 6, 13}:
        raise ValueError("rnnt_right_context must be -1, 0, 1, 3, 6 or 13")
    return Profile(**data)


def create_engine(profile: Profile, *, threads=1, beam=False) -> SpeechEngine:
    # Imports are lazy: loading one backend never loads the other's native runtime.
    if profile.engine == "nemo_cpp":
        if beam:
            raise ValueError("Beam search is Zipformer-only; disable it for Nemotron")
        from .backends.nemo_cpp import NemoEngine
        return NemoEngine(profile)
    if profile.engine == "sherpa_zipformer":
        from .backends.zipformer import ZipformerEngine
        return ZipformerEngine(profile, threads=threads, beam=beam)
    raise ValueError(f"Unsupported ASR engine: {profile.engine}")
