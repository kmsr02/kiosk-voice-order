"""Raw mode must never crop the ASR input to the VAD onset."""
from pathlib import Path

import numpy as np

from kiosk_asr import pipeline
from kiosk_asr.cli import parser


class Stream:
    text = ''
    def __init__(self):
        self.parts, self.finished, self.closed = [], False, False
    def push(self, samples):
        self.parts.append(samples.copy())
    def finish(self):
        self.finished = True
        return '테스트'
    def close(self):
        self.closed = True


class Engine:
    version = 'test'
    def __init__(self):
        self.streams = []
    def create_stream(self):
        stream = Stream()
        self.streams.append(stream)
        return stream
    def close(self):
        for stream in self.streams:
            stream.close()


class Vad:
    def reset(self):
        self.frames, self.queued = 0, False
    def accept_waveform(self, frame):
        self.frames += 1
        if self.frames == 75:
            self.queued = True
    def is_speech_detected(self):
        return 50 <= self.frames < 75
    def empty(self):
        return not self.queued
    def pop(self):
        self.queued = False
    def flush(self):
        pass


def make_pipe(monkeypatch, events):
    engine = Engine()
    monkeypatch.setattr(pipeline.ShortSpeechRetry, 'prepare', lambda self: None)
    monkeypatch.setattr(pipeline, 'check_models', lambda *a, **k: None)
    monkeypatch.setattr(pipeline, 'create_engine', lambda *a, **k: engine)
    monkeypatch.setattr(pipeline.sherpa, 'VoiceActivityDetector', lambda *a, **k: Vad())
    def no_denoiser(*a, **k):
        raise AssertionError('Raw mode must not instantiate a noise-removal model')
    monkeypatch.setattr(pipeline.sherpa, 'OnlineSpeechDenoiser', no_denoiser)
    return pipeline.Pipeline(pipeline.Config(Path('models')), events.append), engine


def test_raw_mode_feeds_every_sample_before_vad_and_does_not_duplicate_tail(monkeypatch):
    events = []
    pipe, engine = make_pipe(monkeypatch, events)
    samples = np.linspace(-.2, .2, 512 * 80, dtype=np.float32)
    try:
        for start in range(0, len(samples), 320):
            pipe.feed(samples[start:start+320])
        pipe.finish()
        assert pipe.enhancer is None
        assert len(engine.streams) == 2
        # First 1.6 seconds are retained even though VAD only detects speech later.
        np.testing.assert_array_equal(np.concatenate(engine.streams[0].parts), samples[:512*75])
        np.testing.assert_array_equal(np.concatenate([x for s in engine.streams for x in s.parts]), samples)
        assert engine.streams[0].finished and not engine.streams[1].finished
        assert all(s.closed for s in engine.streams)
        assert sum(e['event'] == 'final' for e in events) == 1
        assert pipe.asr_metadata()['asr_input'] == 'raw_full'
    finally:
        pipe.close()


def test_silence_and_cancel_never_finalize_a_raw_order(monkeypatch):
    events = []
    pipe, engine = make_pipe(monkeypatch, events)
    pipe.feed(np.zeros(512 * 20, dtype=np.float32))
    assert engine.streams and not pipe.speech_seen
    pipe.finish()
    assert not any(e['event'] == 'final' for e in events)
    pipe.reset(16000)
    pipe.feed(np.zeros(512, dtype=np.float32))
    pipe.close()
    assert not any(s.finished for s in engine.streams)
    assert all(s.closed for s in engine.streams)


def test_cli_defaults_to_raw_and_keeps_denoisers_available():
    args = parser().parse_args(['listen', '--input-device', '14'])
    assert args.denoiser == 'none' and args.gain_db == 0 and args.asr_profile == 'nemotron'
    assert parser().parse_args(['listen', '--input-device', '14', '--denoiser', 'gtcrn']).denoiser == 'gtcrn'
