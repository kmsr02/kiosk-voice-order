"""Offline contract tests. No microphone, network, API or installed model required."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from tts_backends import load_profile, pcm_wav, create_backend, DEFAULT_PROFILE
from speech_worker import SpeechEngine


class ProfileTests(unittest.TestCase):
    def profile(self, **changes):
        directory = tempfile.TemporaryDirectory(prefix='clerk-tts-test-')
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / 'profile.json'
        value = dict(name='test', engine='supertonic', model_path='./model', voice_path='./F1.json')
        value.update(changes)
        path.write_text(json.dumps(value), encoding='utf-8')
        return path

    def test_relative_paths_are_relative_to_profile(self):
        path = self.profile()
        result = load_profile(path)
        self.assertEqual(result.model_path, path.parent / 'model')
        self.assertEqual(result.voice_path, path.parent / 'F1.json')

    def test_default_is_korean_female_ppaso(self):
        result = load_profile(DEFAULT_PROFILE)
        self.assertEqual(result.engine, 'ppaso')
        self.assertEqual(result.language, 'ko')
        self.assertEqual(result.model, 'ppaso-v1')

    def test_rejects_invalid_profiles(self):
        for values in ({'engine': 'arbitrary.module'}, {'speed': True}, {'speed': float('nan')},
                       {'speed': 2}, {'steps': 8.5}, {'steps': 0}, {'language': 'en'},
                       {'voice_path': None}, {'model': 'unknown'}, {'code': 'never executed'}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                load_profile(self.profile(**values))

    def test_legacy_profile_explicit(self):
        result = load_profile(DEFAULT_PROFILE.with_name('piper-legacy.json'))
        self.assertEqual(result.engine, 'piper')

    def test_no_silent_fallback_on_missing_model(self):
        with self.assertRaises(ValueError):
            create_backend(load_profile(self.profile()))


class WaveTests(unittest.TestCase):
    def test_preserves_rate_duration_and_pcm(self):
        for rate in (22050, 44100, 48000):
            audio = np.zeros(rate, dtype=np.float32)
            audio[:5] = [-2, -1, 0, .5, 2]
            with wave.open(io.BytesIO(pcm_wav(audio, rate)), 'rb') as wav:
                self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()), (1, 2, rate, rate))
                self.assertEqual(np.frombuffer(wav.readframes(5), dtype='<i2').tolist(), [-32768, -32768, 0, 16384, 32767])

    def test_rejects_bad_audio(self):
        for audio in ([], [[1, 2]], [float('nan')], [float('inf')]):
            with self.subTest(audio=audio), self.assertRaises(ValueError):
                pcm_wav(audio, 44100)

    def test_rejects_fake_or_invalid_rates(self):
        for rate in (0, 1, 44100.5, True, 200000):
            with self.subTest(rate=rate), self.assertRaises(ValueError):
                pcm_wav([0], rate)


class WorkerTests(unittest.TestCase):
    def test_supertonic_loads_offline_and_preserves_native_rate(self):
        from tts_backends.supertonic_backend import SupertonicBackend
        profile = load_profile(DEFAULT_PROFILE.with_name('supertonic-f1.json'))
        with patch('supertonic.TTS') as sdk, patch.object(Path, 'is_file', return_value=True):
            sdk.return_value.sample_rate = 44100
            sdk.return_value.synthesize.return_value = (np.zeros((1, 100), dtype=np.float32), None)
            backend = SupertonicBackend(profile, 2)
            self.assertFalse(sdk.call_args.kwargs['auto_download'])
            self.assertEqual(sdk.call_args.kwargs['intra_op_num_threads'], 2)
            samples, rate = backend.synthesize('안녕하세요')
            self.assertEqual(samples.shape, (100,))
            self.assertEqual(rate, 44100)
            self.assertEqual(sdk.return_value.synthesize.call_args.kwargs['lang'], 'ko')

    def test_backend_reused_and_transport_unchanged(self):
        backend = Mock()
        backend.synthesize.return_value = (np.zeros(4410, dtype=np.float32), 44100)
        with patch('tts_backends.create_backend', return_value=backend) as factory:
            engine = SpeechEngine()
            for text in ('안녕하세요', '포장해 드릴까요?'):
                result = engine.speak(text)
                self.assertEqual(result['mimeType'], 'audio/wav')
                with wave.open(io.BytesIO(base64.b64decode(result['base64'])), 'rb') as wav:
                    self.assertEqual(wav.getframerate(), 44100)
            factory.assert_called_once()
            self.assertEqual(backend.synthesize.call_count, 2)

    def test_empty_text_does_not_load_model(self):
        with patch('tts_backends.create_backend') as factory:
            for text in ('', '   ', None, 'x' * 4001):
                with self.assertRaises(ValueError):
                    SpeechEngine().speak(text)
            factory.assert_not_called()


if __name__ == '__main__':
    unittest.main()
