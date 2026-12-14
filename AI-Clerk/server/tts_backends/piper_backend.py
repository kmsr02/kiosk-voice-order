import numpy as np


class PiperBackend:
    """Explicit legacy comparison only; never silently fall back to this voice."""
    def __init__(self, profile, threads):
        from piper import PiperVoice
        if not profile.model_path.is_file() or not profile.model_path.with_suffix('.onnx.json').is_file():
            raise ValueError('Piper ONNX and companion JSON are required')
        self.profile = profile
        self.voice = PiperVoice.load(str(profile.model_path), use_cuda=False)

    def synthesize(self, text):
        from piper import SynthesisConfig
        chunks = list(self.voice.synthesize(text, SynthesisConfig(length_scale=1 / self.profile.speed)))
        if not chunks or any(chunk.sample_rate != chunks[0].sample_rate for chunk in chunks):
            raise ValueError('Invalid Piper audio')
        return np.concatenate([chunk.audio_float_array for chunk in chunks]), int(chunks[0].sample_rate)
