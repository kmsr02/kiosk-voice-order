import numpy as np


class SupertonicBackend:
    def __init__(self, profile, threads):
        from supertonic import TTS
        self.profile = profile
        required = ['duration_predictor.onnx', 'text_encoder.onnx', 'vector_estimator.onnx',
                    'vocoder.onnx', 'tts.json', 'unicode_indexer.json']
        if any(not (profile.model_path / 'onnx' / name).is_file() for name in required):
            raise ValueError('Supertonic files missing; run scripts/setup-tts.py')
        if not profile.voice_path.is_file():
            raise ValueError('Supertonic voice style JSON missing')
        # Official SDK 1.3.1 defaults to CPUExecutionProvider; no remote fallback.
        self.tts = TTS(model=profile.model, model_dir=profile.model_path, auto_download=False,
                       intra_op_num_threads=threads, inter_op_num_threads=1)
        self.style = self.tts.get_voice_style_from_path(profile.voice_path)

    def synthesize(self, text):
        audio, _ = self.tts.synthesize(text, voice_style=self.style, lang=self.profile.language,
                                     speed=self.profile.speed, total_steps=self.profile.steps,
                                     max_chunk_length=120, silence_duration=.22, verbose=False)
        if audio.ndim != 2 or audio.shape[0] != 1:
            raise ValueError('Unexpected Supertonic output shape')
        return np.asarray(audio[0], dtype=np.float32), int(self.tts.sample_rate)
