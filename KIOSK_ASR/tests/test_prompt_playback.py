import base64
import io
import threading
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from kiosk_asr import audio
from kiosk_asr.playback import decode_wav


def tone(rate=22050, channels=1):
    samples = np.rint(.2 * np.sin(2 * np.pi * 220 * np.arange(rate) / rate) * 32768).astype('<i2')
    if channels == 2:
        samples = np.column_stack((samples, -samples))
    dest = io.BytesIO()
    with wave.open(dest, 'wb') as wav:
        wav.setparams((channels, 2, rate, 0, 'NONE', 'not compressed'))
        wav.writeframes(samples.tobytes())
    return {'mimeType': 'audio/wav', 'base64': base64.b64encode(dest.getvalue()).decode()}


@pytest.fixture
def output(monkeypatch):
    state = SimpleNamespace(settings=None, parts=[], aborted=False, exited=False, fault=None, stop=None)
    monkeypatch.setattr(audio.sd, 'query_devices', lambda *_: {
        'default_samplerate': 48000, 'max_output_channels': 2, 'hostapi': 0})
    monkeypatch.setattr(audio.sd, 'query_hostapis', lambda *_: {'name': 'Windows WASAPI'})
    monkeypatch.setattr(audio.sd, 'WasapiSettings', lambda **kwargs: kwargs)
    class Stream:
        def __init__(self, **kwargs):
            state.settings = kwargs
            self.samplerate = 44100 if state.fault == 'rate' else kwargs['samplerate']
        def __enter__(self):
            return self
        def __exit__(self, *_):
            state.exited = True
        def abort(self):
            state.aborted = True
        def write(self, samples):
            state.parts.append(samples.copy())
            if state.stop:
                state.stop.set()
            return state.fault == 'underflow'
    monkeypatch.setattr(audio.sd, 'OutputStream', Stream)
    return state


def handset(events):
    device = audio.Handset.__new__(audio.Handset)
    device.output_device = 13
    device.emit = events.append
    return device


@pytest.mark.parametrize('channels', [1, 2])
def test_real_prompt_path_preserves_pitch_duration_and_channel_layout(output, channels):
    events = []
    assert handset(events).play(tone(channels=channels), threading.Event())
    pcm = np.concatenate(output.parts)
    assert output.settings == dict(device=13, samplerate=48000, channels=2, dtype='int16',
                                   latency='high', extra_settings={'auto_convert': True})
    assert output.exited and pcm.shape == (48000, 2) and pcm.dtype == np.int16
    assert np.argmax(abs(np.fft.rfft(pcm[:, 0]))) == 220
    assert np.max(abs(pcm[:, 0])) / 32768 == pytest.approx(.2, abs=.001)
    np.testing.assert_array_equal(pcm[:, 0], pcm[:, 1] if channels == 1 else -pcm[:, 1])
    assert events[0]['source_rate'] == 22050
    assert events[-1]['event'] == 'playback_complete'
    assert all(e['purpose'] == 'clerk_prompt' for e in events)


@pytest.mark.parametrize('fault', ['rate', 'underflow'])
def test_prompt_fault_is_not_reported_as_played(output, fault):
    output.fault = fault
    events = []
    with pytest.raises(RuntimeError):
        handset(events).play(tone(), threading.Event())
    assert output.aborted and output.exited
    assert not any(e['event'] == 'playback_complete' for e in events)


def test_cancel_before_and_during_prompt(output):
    stop = threading.Event()
    stop.set()
    assert handset([]).play(tone(), stop) is False
    assert output.settings is None
    stop.clear()
    output.stop = stop
    assert handset([]).play(tone(), stop) is False
    assert output.aborted and output.exited and len(output.parts) == 1


def test_truncated_wav_rejected_before_playing(output):
    raw = base64.b64decode(tone()['base64'])
    with pytest.raises(ValueError, match='잘렸'):
        decode_wav(raw[:-2])
    assert output.settings is None
