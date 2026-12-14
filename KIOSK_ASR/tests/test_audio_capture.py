import threading
from types import SimpleNamespace

import numpy as np
import pytest

from kiosk_asr import audio


class Pipeline:
    config = SimpleNamespace(denoiser="gtcrn", gain_db=0, max_speech_s=20,
                             vad_threshold=.5, silence_s=.7, min_speech_s=.096)

    def asr_metadata(self):
        return {"asr": {"name": "test-double"}}

    def __init__(self):
        self.resets = 0
        self.received = []
        self.stream = None
        self.frames = 0

    def reset(self, rate):
        self.resets += 1
        self.frames = 0
        self.stream = None

    def metrics(self):
        return {"audio_s": self.frames * .02, "processing_s": self.frames * .001, "denoise_s": 0., "rtf": .05}

    def feed(self, block):
        self.frames += 1
        self.received.append(block.copy())
        final = self.frames % 3 == 0
        self.stream = None if final else object()
        return block * .5, [{"text": f"문장 {self.frames // 3}"}] if final else []


@pytest.fixture
def device(monkeypatch):
    state = SimpleNamespace(opened=0, closed=0, callback=None, stream=None)
    class InputStream:
        active = True

        def __init__(self, **kwargs):
            state.callback = kwargs["callback"]
            state.stream = self

        def __enter__(self):
            state.opened += 1
            return self

        def __exit__(self, *_):
            state.closed += 1
            self.active = False

    monkeypatch.setattr(audio.sd, "query_devices", lambda *_: {"name": "USB test", "hostapi": 2, "default_samplerate": 16000})
    monkeypatch.setattr(audio.sd, "check_input_settings", lambda **_: None)
    monkeypatch.setattr(audio.sd, "InputStream", InputStream)
    def push(value, status=False):
        state.callback(np.full((320, 1), value, np.float32), 320, None, status)
    state.push = push
    return state


def test_continuous_utterances_keep_device_dsp_and_queued_audio(device, tmp_path):
    pipe, stop, events = Pipeline(), threading.Event(), []
    def emit(event):
        events.append(event)
        if event["event"] == "listening" and len(pipe.received) == 0:
            # Both utterances are already queued before the first one is finalized.
            for i in range(1, 7):
                device.push(i / 10)
        if event["event"] == "capture_end" and len(pipe.received) == 6:
            stop.set()
    handset = audio.Handset(pipe, 1, record_dir=tmp_path, emit=emit)
    handset.listen(stop)
    assert device.opened == device.closed == pipe.resets == 1
    assert [round(float(x[0]), 1) for x in pipe.received] == [.1, .2, .3, .4, .5, .6]
    artifacts = [event for event in events if event["event"] == "artifact"]
    assert len(artifacts) == 2
    assert [event["audio_s"] for event in artifacts] == [.06, .06]
    raw = np.concatenate([audio.read_wav(e["stem"] + ".raw.wav")[0] for e in artifacts])
    np.testing.assert_allclose(raw, np.concatenate(pipe.received), atol=1 / 32768)
    assert not handset._accepting


def test_prompt_and_server_wait_audio_cannot_leak_into_next_turn(device):
    pipe, stop = Pipeline(), threading.Event()
    batches = iter(((.1, .2, .3), (.5, .6, .7)))
    def emit(event):
        if event["event"] == "listening":
            for value in next(batches):
                device.push(value)
    handset = audio.Handset(pipe, 1, emit=emit)
    with handset.capture():
        device.push(.9)  # Before the first prompt is acknowledged.
        assert handset.record(stop)
        device.push(.8)  # During playback/server wait.
        assert handset.record(stop)
    assert device.opened == device.closed == 1
    assert pipe.resets == 2  # Deliberate turn boundary, not an input-device reopen.
    assert [round(float(x[0]), 1) for x in pipe.received] == [.1, .2, .3, .5, .6, .7]


@pytest.mark.parametrize("fault", ["overflow", "disconnected"])
def test_capture_fault_closes_device_without_returning_text(device, fault):
    pipe = Pipeline()
    def emit(event):
        if event["event"] == "listening":
            if fault == "overflow":
                for _ in range(26):
                    device.push(.1)
            else:
                device.stream.active = False
    handset = audio.Handset(pipe, 1, emit=emit)
    with pytest.raises(RuntimeError, match="audio_" + fault):
        handset.listen(threading.Event())
    assert device.opened == device.closed == 1
    assert not pipe.received


def test_cancel_does_not_open_device(device):
    stop = threading.Event()
    stop.set()
    audio.Handset(Pipeline(), 1).listen(stop)
    assert device.opened == 0


def test_raw_silent_asr_stream_does_not_disable_listen_timeout(device, monkeypatch):
    import itertools
    pipe = Pipeline()
    pipe.raw_asr, pipe.speech_seen = True, False
    events = []
    def emit(event):
        events.append(event)
        if event['event'] == 'listening':
            pipe.stream = object()  # Raw ASR remains open during silence.
    handset = audio.Handset(pipe, 1, wait_s=.5, emit=emit)
    monkeypatch.setattr(audio.time, 'monotonic', lambda counter=itertools.count(): float(next(counter)))
    assert handset.record(threading.Event(), continuous=True) is None
    assert not handset._continuous_ready
    assert any(e['event'] == 'capture_end' and e['status'] == 'no_speech' for e in events)
