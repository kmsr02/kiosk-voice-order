import json
import importlib
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from tts_backends import DEFAULT_PROFILE, create_backend, load_profile
from tts_backends.ppaso_backend import PpasoBackend, SDK_ROOT, load_sdk


class PpasoTests(unittest.TestCase):
    @unittest.skipUnless((SDK_ROOT / 'runtime/data/g2p_mfa.py').is_file() and importlib.util.find_spec('mecab'),
                         'Installed offline Ppaso G2P and MeCab required')
    def test_ade_pronunciation_covers_menu_names_and_particles_without_global_changes(self):
        fixed, vocabulary = load_sdk(4)._import_runtime_g2p(SDK_ROOT)
        original = importlib.import_module(fixed.__module__).text_to_phones_with_special
        self.assertIn('d', vocabulary)
        for word in ['에이드','레몬에이드','자몽에이드','청포도에이드','딸기에이드']:
            for suffix in ['', '는', '를', '도']:
                with self.subTest(word=word+suffix):
                    phones = fixed(word+suffix)
                    self.assertTrue(any(phones[i:i+4] == ['e','i','d','ɨ'] for i in range(len(phones)-3)))
                    self.assertNotIn('<unk>', phones)
        for text in ['메이드, 에이즈', '아메리카노 한 잔, 삼천 원입니다.', '포장하시겠어요, 매장에서 드시겠어요?']:
            self.assertEqual(fixed(text), original(text))
        self.assertEqual(original('에이드'), ['<bos>','(empty)','e','i','t','ɨ','(empty)','<eos>'])
        self.assertIn('dʑ', fixed('에이드, 에이즈'))

    def test_default_and_explicit_profile_agree(self):
        default = load_profile(DEFAULT_PROFILE)
        explicit = load_profile(DEFAULT_PROFILE.with_name('ppaso.json'))
        self.assertEqual(default, explicit)
        self.assertEqual(default.speaker, 'KR-female')
        self.assertTrue(load_profile(DEFAULT_PROFILE.with_name('supertonic-f2.json')).voice_path.name == 'F2.json')

    def test_invalid_profile_options(self):
        value = load_profile(DEFAULT_PROFILE.with_name('ppaso.json')).to_json()
        for changes in ({'voice_path': 'F2.json'}, {'speed': 1.2}, {'speaker': 'F2'},
                        {'model': 'other'}, {'instruction': 'speak'}, {'model_file': 'fake.py'}):
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'profile.json'
                path.write_text(json.dumps({**value, **changes}))
                with self.assertRaises(ValueError):
                    load_profile(path)

    def test_missing_model_fails_without_fallback(self):
        with patch.object(Path, 'is_file', return_value=False), self.assertRaises(ValueError):
            create_backend(load_profile(DEFAULT_PROFILE))

    def test_resident_synthesis_native_rate_cache_bounded(self):
        sdk = Mock()
        sdk.SAMPLE_RATE = 22050
        sdk.PpasoTTS.return_value.synthesize.return_value = np.ones(10, dtype=np.float32)
        sdk.PpasoTTS.return_value._phc_cache = {'previous customer': 10}
        with patch.object(Path, 'is_file', return_value=True), patch('tts_backends.ppaso_backend.load_sdk', return_value=sdk) as factory:
            backend = PpasoBackend(load_profile(DEFAULT_PROFILE), 4)
            audio, rate = backend.synthesize('안녕하세요. 포장이신가요?')
            self.assertEqual((audio.shape, rate), ((20,), 22050))
            self.assertEqual(backend.model._phc_cache, {})
            backend.synthesize('감사합니다.')
            factory.assert_called_once_with(4)
            sdk.PpasoTTS.assert_called_once()

    def test_invalid_audio_and_text_fail(self):
        backend = PpasoBackend.__new__(PpasoBackend)
        backend.rate = 22050
        backend.model = Mock()
        backend.model._phc_cache = {}
        for text in ('', None, 'x' * 4001):
            with self.assertRaises(ValueError):
                backend.synthesize(text)
        for audio in ([], [[0]], [float('nan')]):
            backend.model.synthesize.return_value = audio
            with self.assertRaises(ValueError):
                backend.synthesize('안내')


if __name__ == '__main__':
    unittest.main()
