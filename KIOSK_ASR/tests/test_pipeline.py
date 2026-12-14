import os
from pathlib import Path

import numpy as np
import pytest
import soxr

from kiosk_asr.audio import level, read_wav
from kiosk_asr.models import MODEL_NAME
from kiosk_asr.pipeline import Config, Pipeline


def test_level_measures_raw_clipping_not_speech_confidence():
    reading = level(np.array([1, -1, 0], dtype=np.float32))
    assert reading["clipped"] == 2
    assert reading["peak_dbfs"] == 0


@pytest.mark.skipif(not os.getenv("ASR_MODEL_TESTS"), reason="Set ASR_MODEL_TESTS=1 for native model smoke tests")
@pytest.mark.parametrize("mode", ["none", "gtcrn", "dpdfnet"])
@pytest.mark.parametrize("profile", ["zipformer", "nemotron"])
def test_native_streaming_models_resample_reset_and_endpoint(mode, profile):
    emitted = []
    pipe = Pipeline(Config(Path("models"), denoiser=mode, asr_profile=profile), emitted.append)
    assert [event["event"] for event in emitted] == ["asr_ready"]
    assert emitted[0]["initialization_s"] > 0  # warm-up never emits an order/partial
    pipe.reset(48000)
    for _ in range(100):
        _, events = pipe.feed(np.zeros(960, dtype=np.float32))
        assert not events
    _, events = pipe.finish()
    assert not events, "Silence must not create an order"

    speech, rate = read_wav(Path("models") / MODEL_NAME / "test_wavs/0.wav")
    speech = soxr.resample(speech, rate, 48000).astype(np.float32)
    utterance = np.concatenate((speech, np.zeros(48000, dtype=np.float32)))
    # Two utterances in one stream exercise VAD pop and ASR state isolation.
    audio = np.concatenate((utterance, utterance))
    pipe.reset(48000)
    finals = []
    for start in range(0, len(audio), 960):
        clean, events = pipe.feed(audio[start:start + 960])
        assert np.isfinite(clean).all()
        finals.extend(events)
    _, events = pipe.finish()
    finals.extend(events)
    assert len(finals) == 2
    assert all(event["text"] for event in finals)
    # Continuous denoiser/VAD state and different window alignment can change spelling.
    # Verify segment boundaries, not an accuracy assertion on the model's transcript.
    assert sum(e["event"] == "speech_start" for e in emitted) == 2
    assert sum(e["event"] == "final" for e in emitted) == 2
    assert pipe.finish()[1] == []  # EOF must not duplicate the last order.
    assert pipe.asr_metadata()["asr"]["engine"] == ("nemo_cpp" if profile == "nemotron" else "sherpa_zipformer")
    pipe.close()
    pipe.close()
    with pytest.raises(RuntimeError, match="closed"):
        pipe.reset(16000)
