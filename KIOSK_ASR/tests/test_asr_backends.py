"""No microphone, network, model loading or AI-Clerk calls in these unit tests."""
import ctypes as C
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from kiosk_asr.asr import create_engine, load_profile
from kiosk_asr.backends.nemo_cpp import Backend, Model, Streaming, Recognizer, Options, NemoStream
from kiosk_asr.pipeline import Config
from kiosk_asr.provision import verified_download


def test_defaults_and_builtin_profiles():
    config = Config(Path("models"))
    assert config.asr_profile == "nemotron"
    profile = load_profile(config.asr_profile, config.models)
    assert profile.engine == "nemo_cpp" and profile.language == "ko-KR"
    assert profile.rnnt_right_context == 3
    assert profile.model_path.is_absolute()
    assert load_profile("zipformer", config.models).engine == "sherpa_zipformer"
    with pytest.raises(ValueError, match="Zipformer-only"):
        create_engine(profile, beam=True)


def test_custom_profile_resolves_against_file_not_cwd(tmp_path, monkeypatch):
    profile = tmp_path / "custom.json"
    profile.write_text(json.dumps({"name": "Next model", "engine": "nemo_cpp",
                                  "model_path": "my-model.gguf", "runtime_path": "bin/asr.dll",
                                  "rnnt_right_context": 1}), encoding="utf-8")
    result = load_profile(profile, Path("unrelated/models"))
    assert result.model_path == tmp_path / "my-model.gguf"
    assert result.runtime_path == tmp_path / "bin/asr.dll"
    assert result.rnnt_right_context == 1
    assert result.metadata()["model_path"] == str(tmp_path / "my-model.gguf")


@pytest.mark.parametrize("change", [{"engine": "unknown"}, {"rnnt_right_context": 2},
                                  {"rnnt_right_context": True}, {"language": ""},
                                  {"runtime_path": None}, {"threads": 8}])
def test_invalid_profiles_fail_before_loading_native_code(tmp_path, change):
    path = tmp_path / "invalid.json"
    data = {"name": "test", "engine": "nemo_cpp", "model_path": "m.gguf", "runtime_path": "lib.dll"}
    path.write_text(json.dumps({**data, **change}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_profile(path, tmp_path)


def test_pinned_windows_x64_struct_layout():
    if C.sizeof(C.c_void_p) != 8:
        pytest.skip("x64 ABI")
    assert [C.sizeof(t) for t in (Backend, Model, Streaming, Recognizer, Options)] == [16, 24, 24, 80, 72]
    assert Options.speech_contexts.offset == 40
    assert Options.max_speaker_count.offset == 64


class FakeApi:
    def __init__(self):
        self.pending = []
        self.current = None
        self.released = 0
        self.finished = 0
        self.closed = 0
        self.pushes = []

    def check(self, status):
        if status:
            raise RuntimeError("native error")

    def recognition_options_default(self):
        return Options()

    def streaming_recognize(self, model, options, out):
        assert options._obj.language_code == b"ko-KR"
        assert options._obj.interim_results and options._obj.verbatim_transcripts
        out._obj.value = 123
        return 0

    def stream_push_f32(self, handle, samples, count, rate):
        self.pushes.append(np.ctypeslib.as_array(samples, shape=(count,)).copy())
        assert rate == 16000
        return 0

    def stream_next(self, handle, out):
        if self.pending:
            self.current = self.pending.pop(0)
            out._obj.value = 456
        return 0

    def result_transcript(self, handle, alternative):
        return self.current[0]

    def result_is_final(self, handle):
        return self.current[1]

    def result_destroy(self, handle):
        self.released += 1

    def stream_finish(self, handle):
        self.finished += 1
        self.pending.append(("안녕하세요".encode(), True))
        return 0

    def stream_close(self, handle):
        self.closed += 1


def fake_stream():
    api = FakeApi()
    engine = SimpleNamespace(api=api, handle=C.c_void_p(1), profile=SimpleNamespace(language="ko-KR"), streams=set())
    stream = NemoStream(engine)
    engine.streams.add(stream)
    return stream, api


def test_stream_partial_replacement_finish_once_and_cleanup():
    stream, api = fake_stream()
    for text in ("안녕", "안녕하세요"):
        api.pending.append((text.encode(), False))
        stream.push(np.arange(512, dtype=np.float32)[::2])
        assert stream.text == text  # never concatenate cumulative hypotheses
    assert stream.finish() == stream.finish() == "안녕하세요"
    assert api.finished == 1 and api.released == 3
    assert len(api.pushes) == 2  # Nemotron never receives Zipformer's 800ms padding
    with pytest.raises(RuntimeError):
        stream.push(np.zeros(16, dtype=np.float32))
    stream.close()
    stream.close()
    assert api.closed == 1 and not stream.engine.streams


def test_result_freed_on_decode_error_and_cancel_does_not_finalize():
    stream, api = fake_stream()
    api.pending.append((b"\xff", False))
    with pytest.raises(UnicodeDecodeError):
        stream.push(np.zeros(512, dtype=np.float32))
    assert api.released == 1
    stream.close()
    assert api.finished == 0


def test_missing_final_is_error_not_partial_order():
    stream, api = fake_stream()
    api.stream_finish = lambda handle: 0
    with pytest.raises(RuntimeError, match="without a final"):
        stream.finish()
    stream.close()


def test_existing_bad_download_is_never_overwritten(tmp_path):
    path = tmp_path / "model.gguf"
    path.write_bytes(b"keep me")
    with pytest.raises(ValueError, match="preserved"):
        verified_download("https://unused.invalid/", path, "0" * 64)
    assert path.read_bytes() == b"keep me"
