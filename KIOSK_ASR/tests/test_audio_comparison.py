import importlib.util
from pathlib import Path
import threading
import wave

import numpy as np
import pytest

SPEC = importlib.util.spec_from_file_location("asr_lab_comparison", Path(__file__).resolve().parents[1] / "tools/asr_lab/comparison.py")
comparison = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(comparison)


@pytest.fixture
def pair(tmp_path):
    stem = str(tmp_path / "sample")
    for version, rate, value in (("raw", 16000, 16384), ("clean", 8000, 8192)):
        with wave.open(stem + f".{version}.wav", "wb") as target:
            target.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            target.writeframes(np.full(rate // 5, value, dtype="<i2").tobytes())
    return stem


def test_pair_stats_use_actual_amplitudes_and_shared_units(pair):
    info = comparison.describe_pair(pair + ".raw.wav")
    assert info["raw"]["seconds"] == info["clean"]["seconds"] == .2
    assert info["raw"]["rms_dbfs"] == -6.0
    assert info["clean"]["rms_dbfs"] == -12.0
    assert len(info["raw"]["envelope"]) <= 320
    assert info["raw"]["envelope"][0] == [.5, .5]
    assert info["clean"]["envelope"][0] == [.25, .25]


def test_missing_pair_is_clear_error(tmp_path):
    with pytest.raises(ValueError, match="같은 폴더"):
        comparison.pair_stem(tmp_path / "missing.raw.wav")


def test_ab_playback_order_resampling_and_cancellation(pair):
    stop, events, rendered = threading.Event(), [], []
    class Device:
        @staticmethod
        def query_devices(*_):
            return {"default_samplerate": 16000, "max_output_channels": 2, "hostapi": 0}

        @staticmethod
        def query_hostapis(*_):
            return {"name": "Windows WASAPI"}

        @staticmethod
        def WasapiSettings(**kwargs):
            assert kwargs == {"auto_convert": True}
            return kwargs

        class OutputStream:
            def __init__(self, **kwargs):
                assert kwargs["channels"] == 2
                assert kwargs["dtype"] == "int16"
                assert kwargs["latency"] == "high"
                self.samplerate = kwargs["samplerate"]
                self.parts = []

            def __enter__(self):
                return self

            def write(self, x):
                self.parts.append(x.copy())

            def abort(self):
                pass

            def __exit__(self, *_):
                rendered.append(np.concatenate(self.parts) if self.parts else np.empty(0))
    comparison.play_pair(pair, ("raw", "clean"), 1, stop, events.append, Device, backend="device")
    assert [e["version"] for e in events if e["event"] == "playback_part"] == ["raw", "clean"]
    assert all(len(x) == 3200 for x in rendered)
    assert all(x.shape == (3200, 2) and x.dtype == np.int16 for x in rendered)
    assert all(np.array_equal(x[:, 0], x[:, 1]) for x in rendered)
    assert rendered[0].mean() / 32768 == .5
    assert abs(rendered[1].mean() / 32768 - .25) < .001
    rendered.clear()
    def cancel_after_a(event):
        if event["event"] == "playback_progress":
            stop.set()
    comparison.play_pair(pair, ("raw", "clean"), 1, stop, cancel_after_a, Device, backend="device")
    assert len(rendered) == 1  # B must never start after stop.


def test_windows_plays_original_files_without_conversion_or_output_selection(pair):
    before = {v: Path(pair + f".{v}.wav").read_bytes() for v in ("raw", "clean")}
    calls, events = [], []
    class Player:
        SND_FILENAME, SND_NODEFAULT = 1, 2
        @staticmethod
        def PlaySound(path, flags):
            calls.append((path, flags))
    comparison.play_pair(pair, ("raw", "clean"), None, threading.Event(), events.append, player=Player)
    assert calls == [(str(Path(pair + f".{v}.wav").resolve()), 3) for v in ("raw", "clean")]
    assert all(Path(pair + f".{v}.wav").read_bytes() == before[v] for v in before)
    assert [e["source_rate"] for e in events if e["event"] == "playback_format"] == [16000, 8000]
    assert all(e["conversion"] == "none" for e in events if e["event"] == "playback_format")


def test_windows_stop_waits_for_player_and_never_starts_b(pair):
    stopped, entered, stop = threading.Event(), threading.Event(), threading.Event()
    calls = []
    class Player:
        SND_FILENAME, SND_NODEFAULT = 1, 2
        @staticmethod
        def PlaySound(path, flags):
            calls.append(path)
            if path is None:
                stopped.set()
            else:
                entered.set()
                assert stopped.wait(3)
    def cancel(event):
        if event["event"] == "playback_progress":
            assert entered.is_set()
            stop.set()
    comparison.play_pair(pair, ("raw", "clean"), None, stop, cancel, player=Player)
    assert calls == [str(Path(pair + ".raw.wav").resolve()), None]
    assert stopped.is_set()


def test_windows_propagates_driver_errors(pair):
    class Player:
        SND_FILENAME, SND_NODEFAULT = 1, 2
        @staticmethod
        def PlaySound(*_):
            raise RuntimeError("driver failed")
    with pytest.raises(RuntimeError, match="driver failed"):
        comparison.play_pair(pair, ("raw",), None, threading.Event(), lambda _: None, player=Player)


def test_recording_preserves_raw_pcm_rate_and_amplitude(tmp_path):
    from kiosk_asr.audio import Recording, read_wav
    original = np.array([-32768, -12345, -1, 0, 1, 12345, 32767], dtype=np.int16)
    samples = original.astype(np.float32) / 32768
    recording = Recording(tmp_path, 48000, "gtcrn")
    recording.write(samples, samples / 2)
    recording.close({"gain_db": 0})
    with wave.open(str(recording.stem) + ".raw.wav", "rb") as source:
        assert source.getframerate() == 48000
        assert source.getnchannels() == 1
        assert source.readframes(7) == original.astype("<i2").tobytes()
    clean, rate = read_wav(str(recording.stem) + ".clean.wav")
    assert rate == 16000
    np.testing.assert_allclose(clean, samples / 2, atol=1/32768)


@pytest.mark.parametrize("fault", [None, "rate", "underflow"])
def test_device_playback_preserves_pitch_duration_and_reports_output_faults(tmp_path, fault):
    stem = str(tmp_path / "tone")
    for version, rate in (("raw", 48000), ("clean", 16000)):
        x = .25 * np.sin(2 * np.pi * 220 * np.arange(rate) / rate)
        with wave.open(stem + f".{version}.wav", "wb") as target:
            target.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            target.writeframes(np.rint(x * 32768).astype("<i2").tobytes())
    rendered = []
    class Device:
        @staticmethod
        def query_devices(*_):
            return {"default_samplerate": 44100, "max_output_channels": 2, "hostapi": 0}
        @staticmethod
        def query_hostapis(*_):
            return {"name": "MME"}
        class OutputStream:
            def __init__(self, **kwargs):
                self.samplerate = 48000 if fault == "rate" else kwargs["samplerate"]
                self.parts = []
            def __enter__(self):
                return self
            def __exit__(self, *_):
                if self.parts:
                    rendered.append(np.concatenate(self.parts))
            def write(self, x):
                self.parts.append(x.copy())
                return fault == "underflow"
            def abort(self):
                pass
    def run():
        comparison.play_pair(stem, ("raw", "clean"), 1, threading.Event(), lambda _: None,
                             Device, backend="device")
    if fault:
        with pytest.raises(RuntimeError, match="샘플레이트" if fault == "rate" else "underflow"):
            run()
    else:
        run()
        assert len(rendered) == 2
        for pcm in rendered:
            assert pcm.shape == (44100, 2)  # Exactly one second, both L/R.
            peak = np.argmax(np.abs(np.fft.rfft(pcm[:, 0])))
            assert peak == 220  # 1 Hz FFT bins: no pitch/time shift.
            assert np.array_equal(pcm[:, 0], pcm[:, 1])


def test_windows_waits_for_completion_instead_of_cutting_tail(pair):
    import time
    completed = threading.Event()
    class Player:
        SND_FILENAME, SND_NODEFAULT = 1, 2
        @staticmethod
        def PlaySound(path, flags):
            assert path is not None  # Must not stop at the WAV's declared 0.2 s.
            time.sleep(.3)  # Simulate additional device latency.
            completed.set()
    comparison.play_pair(pair, ("raw",), None, threading.Event(), lambda _: None, player=Player)
    assert completed.is_set()
