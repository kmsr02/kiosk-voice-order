import base64
import threading
import time

import numpy as np
import pytest

from kiosk_asr import audio
from kiosk_asr.barge_in import PreRoll, split_prompt
from kiosk_asr.playback import decode_wav
from test_audio_capture import device, Pipeline
from test_prompt_playback import tone


def question():
    return {"id": "current", "audio": tone(rate=16000),
            "inputWindow": {"frame": 8000, "sampleRate": 16000, "afterMs": 500, "preRollMs": 300}}


def test_pcm_split_preserves_samples_and_exact_boundary():
    q = question()
    raw = base64.b64decode(q["audio"]["base64"])
    before, after = split_prompt(raw, q["inputWindow"])
    whole, rate = decode_wav(raw)
    first, _ = decode_wav(before)
    last, _ = decode_wav(after)
    assert len(first) == 8000
    np.testing.assert_array_equal(np.concatenate((first, last)), whole)
    for changes in ({"frame": 16001}, {"frame": 0}, {"sampleRate": 22050},
                    {"afterMs": 499}, {"preRollMs": 500}):
        with pytest.raises(ValueError):
            split_prompt(raw, {**q["inputWindow"], **changes})


def test_preroll_trims_by_samples_even_with_variable_callback_blocks():
    ring = PreRoll(4800)
    ring.append(np.arange(3000, dtype=np.float32))
    ring.append(np.arange(3000, 8100, dtype=np.float32))
    np.testing.assert_array_equal(ring.take(), np.arange(3300, 8100, dtype=np.float32))
    assert ring.size == 0 and len(ring.take()) == 0


def test_selected_boundary_keeps_300ms_then_live_audio_and_interrupts(device, monkeypatch):
    events, stop = [], threading.Event()
    class Speech(Pipeline):
        speech_seen = False
        def feed(self, block):
            self.speech_seen = True
            return super().feed(block)
    pipe = Speech()
    handset = audio.Handset(pipe, 1, emit=events.append)
    playback = []

    def play(data, output, cancel, emit, sd, *, context):
        playback.append(context["segment"])
        if context["segment"] == "required":
            assert not handset._accepting and not pipe.received
            for i in range(25):
                device.push(i / 100)
            assert not pipe.received  # pre-roll is not recognized before the boundary
            return True  # represents the device-drained prefix
        deadline = time.monotonic() + 1
        while not cancel.is_set() and time.monotonic() < deadline:
            time.sleep(.001)
        return not cancel.is_set()

    monkeypatch.setattr(audio, "play_wav", play)
    def opened():
        device.push(.8)
        device.push(.9)
    with handset.capture():
        device.push(.99)  # unarmed audio cannot leak in
        result = handset.play_and_record(question(), stop, opened)
        assert result == {"status": "interrupted", "playedMs": 500, "text": "문장 1"}
        assert not handset._accepting and handset._pre_roll is None
        device.push(.98)
    assert playback == ["required", "remainder"]
    assert pipe.resets == 1
    expected = np.concatenate([np.full(320, i / 100, np.float32) for i in range(10, 25)])
    np.testing.assert_allclose(pipe.received[0], expected)
    assert len(pipe.received) == 3
    np.testing.assert_allclose(pipe.received[1], .8)
    np.testing.assert_allclose(pipe.received[2], .9)
    opened_event = next(e for e in events if e["event"] == "input_opened")
    assert opened_event["pre_roll_ms"] == 300


def test_raw_asr_open_stream_in_silence_does_not_interrupt(device, monkeypatch):
    class Silence(Pipeline):
        raw_asr = True
        speech_seen = False
        def feed(self, block):
            self.received.append(block)
            self.stream = object()  # raw ASR opens before speech
            return block, []
    pipe = Silence()
    handset = audio.Handset(pipe, 1, wait_s=.01)
    def play(data, output, cancel, emit, sd, *, context):
        if context["segment"] == "required":
            for _ in range(15):
                device.push(0)
        else:
            assert not cancel.is_set()
        return True
    monkeypatch.setattr(audio, "play_wav", play)
    result = handset.play_and_record(question(), threading.Event())
    assert result["status"] == "played" and result["text"] is None
    assert device.opened == device.closed == 1


@pytest.mark.parametrize("mode", ["cancel", "overflow", "output_fault"])
def test_failed_or_cancelled_prompt_never_returns_a_transcript(device, monkeypatch, mode):
    stop = threading.Event()
    handset = audio.Handset(Pipeline(), 1)
    def play(data, output, cancel, emit, sd, *, context):
        if context["segment"] == "required":
            if mode == "cancel":
                stop.set()
                return False
            device.push(.1, status=mode == "overflow")
            return True
        raise RuntimeError("output_fault")
    monkeypatch.setattr(audio, "play_wav", play)
    if mode == "cancel":
        assert handset.play_and_record(question(), stop) is None
    else:
        with pytest.raises(RuntimeError, match="audio_overflow|output_fault"):
            handset.play_and_record(question(), stop)
    assert not handset._accepting and handset._pre_roll is None
    assert device.opened == device.closed == 1


def test_cancel_before_barge_in_never_opens_microphone(device):
    stop = threading.Event()
    stop.set()
    assert audio.Handset(Pipeline(), 1).play_and_record(question(), stop) is None
    assert device.opened == 0


def test_short_question_keeps_preroll_without_playing_an_empty_remainder(device, monkeypatch):
    pipe = Pipeline()
    handset = audio.Handset(pipe, 1)
    q = question()
    q["inputWindow"].update(frame=16000, afterMs=1000)
    calls = []
    def play(data, output, cancel, emit, sd, *, context):
        calls.append(context["segment"])
        assert context["segment"] == "required"
        for _ in range(15):
            device.push(.2)
        return True
    monkeypatch.setattr(audio, "play_wav", play)
    def opened():
        device.push(.3)
        device.push(.4)
    result = handset.play_and_record(q, threading.Event(), opened)
    assert result == {"status": "played", "playedMs": 1000, "text": "문장 1"}
    assert calls == ["required"]
    assert len(pipe.received[0]) == 4800
    assert device.opened == device.closed == 1
