from pathlib import Path

import numpy as np
import pytest

from kiosk_asr import short_speech
from test_raw_input import make_pipe


class Stream:
    def __init__(self, text):
        self.text, self.parts, self.closed = text, [], False
    def push(self, samples):
        self.parts.append(samples.copy())
    def finish(self):
        return self.text
    def close(self):
        self.closed = True


class Engine:
    def __init__(self, text):
        self.text, self.streams, self.closed = text, [], False
    def create_stream(self):
        stream = Stream(self.text)
        self.streams.append(stream)
        return stream
    def close(self):
        self.closed = True


def helper(monkeypatch, answer='네.'):
    events, loads = [], []
    engine = Engine(answer)
    def create(*a, **k):
        loads.append(1)
        return engine
    monkeypatch.setattr(short_speech, 'create_engine', create)
    return short_speech.ShortSpeechRetry(Path('models'), 1, events.append), engine, events, loads


def feed(retry, count=40, onset=10):
    for n in range(count):
        retry.feed(np.full(512, n/1000, dtype=np.float32), onset <= n < onset+5)


@pytest.mark.parametrize('answer', ['네.', '아니요.', '예.', '카드.', ''])
def test_retry_uses_actual_second_transcript_without_yes_replacement(monkeypatch, answer):
    retry, engine, events, loads = helper(monkeypatch, answer)
    feed(retry)
    assert retry.recover('') == answer
    assert loads == [1] and len(engine.streams) == 1 and engine.streams[0].closed
    np.testing.assert_array_equal(engine.streams[0].parts[0], np.concatenate(list(retry.frames)))
    assert sum(e['event']=='asr_recovered' for e in events) == bool(answer)
    retry.close()
    assert engine.closed and not retry.frames


def test_no_retry_for_silence_recognized_text_long_speech_or_reset(monkeypatch):
    retry, engine, events, loads = helper(monkeypatch)
    feed(retry,onset=100)
    assert retry.recover('') == ''
    retry.reset();feed(retry)
    assert retry.recover('아니요') == '아니요'
    retry.reset();feed(retry,count=150,onset=0)
    assert len(retry.frames) == 125 and retry.recover('') == ''
    retry.reset()
    assert retry.recover('') == '' and not loads and not events


def test_lazy_model_reused_but_audio_is_not_reused(monkeypatch):
    retry, engine, events, loads = helper(monkeypatch)
    for count in [35,45]:
        retry.reset();feed(retry,count=count)
        assert retry.recover('') == '네.'
    assert len(loads)==1
    assert [len(s.parts[0]) for s in engine.streams] == [35*512,45*512]


def test_unavailable_model_retains_empty_result_and_does_not_loop(monkeypatch):
    retry, engine, events, loads = helper(monkeypatch)
    def fail(*a, **k):
        raise ValueError('model missing')
    monkeypatch.setattr(short_speech,'create_engine',fail)
    feed(retry)
    assert retry.recover('') == ''
    assert retry.recover('') == ''
    assert sum(e['event']=='asr_retry_unavailable' for e in events)==1


def test_pipeline_emits_recovered_short_word_once_and_cancel_does_not_retry(monkeypatch):
    events=[]
    pipe, primary=make_pipe(monkeypatch,events)
    backup=Engine('네.')
    monkeypatch.setattr(short_speech,'create_engine',lambda *a,**k:backup)
    original=primary.create_stream
    def create_empty():
        stream=original()
        stream.finish=lambda:''
        return stream
    primary.create_stream=create_empty
    try:
        pipe.feed(np.zeros(512*80,dtype=np.float32))
        assert [e['text'] for e in events if e['event']=='final']==['네.']
        assert len(backup.streams)==1
        pipe.reset(16000)
        pipe.feed(np.zeros(512*60,dtype=np.float32))
        pipe.close()
        assert len(backup.streams)==1 and backup.closed
    finally:
        pipe.close()


def test_prepare_before_capture_discards_warmup_text_and_reuses_model(monkeypatch):
    retry, engine, events, loads = helper(monkeypatch)
    retry.prepare()
    retry.prepare()
    assert loads == [1] and len(engine.streams) == 1 and engine.streams[0].closed
    assert not events and not retry.started and not retry.frames
    np.testing.assert_array_equal(engine.streams[0].parts[0], np.zeros(16000,dtype=np.float32))
    feed(retry)
    assert retry.recover('') == '네.'
    assert loads == [1] and len(engine.streams) == 2
