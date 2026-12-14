"""No installed models required. Protect profile, isolation and resident protocol."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from tts_backends import DEFAULT_PROFILE, load_profile, create_backend
from tts_backends.melo_backend import MeloBackend


class MeloTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(DEFAULT_PROFILE.with_name('melo-kr.json'))

    def test_profile_is_korean_fixed_speaker(self):
        self.assertEqual((self.profile.engine, self.profile.speaker, self.profile.language), ('melo', 'KR', 'ko'))
        self.assertEqual(self.profile.speed, 1.05)

    def test_invalid_options_rejected(self):
        for changes in ({'speaker': 'F1'}, {'model': 'other'}, {'instruction': 'hello'},
                        {'voice_path': './other.json'}, {'model_file': 'other'}, {'speed': True}):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'profile.json'
                path.write_text(json.dumps({**self.profile.to_json(), **changes}))
                with self.assertRaises(ValueError):
                    load_profile(path)

    def test_explicit_onnx_profile(self):
        profile = load_profile(DEFAULT_PROFILE.with_name('melo-kr-onnx.json'))
        self.assertEqual(profile.model_file, 'model.onnx')
        self.assertEqual(profile.speaker, 'KR')

    def test_missing_runtime_has_no_fallback(self):
        with patch.object(Path, 'is_file', return_value=False), self.assertRaises(ValueError):
            create_backend(self.profile)

    def worker(self, replies):
        child = Mock()
        child.stdin = io.BytesIO()
        child.stdout = io.BytesIO(b''.join(json.dumps(value).encode() + b'\n' for value in replies))
        child.poll.return_value = None
        return child

    def test_worker_is_resident_rate_preserved_and_no_credentials(self):
        samples = np.array([0, .25, -.25], dtype='<f4')
        reply = {'rate': 44100, 'samples': base64.b64encode(samples).decode()}
        child = self.worker([{'ready': True}, reply, reply])
        with patch.object(Path, 'is_file', return_value=True), patch('subprocess.Popen', return_value=child) as spawn, \
             patch.dict('os.environ', {'CLAUDE_API_KEY': 'never-forward'}):
            backend = MeloBackend(self.profile, 4)
            try:
                for _ in range(2):
                    result, rate = backend.synthesize('안녕하세요.')
                    np.testing.assert_array_equal(samples, result)
                    self.assertEqual(rate, 44100)
                spawn.assert_called_once()
                self.assertNotIn('CLAUDE_API_KEY', spawn.call_args.kwargs['env'])
                self.assertEqual(spawn.call_args.kwargs['env']['HF_HUB_OFFLINE'], '1')
            finally:
                backend.close()
                backend.close()

    def test_initialization_error_closes_worker(self):
        child = self.worker([{'error': 'missing model'}])
        with patch.object(Path, 'is_file', return_value=True), patch('subprocess.Popen', return_value=child):
            with self.assertRaisesRegex(RuntimeError, 'missing model'):
                MeloBackend(self.profile, 4)
        self.assertTrue(child.stdin.closed)


if __name__ == '__main__':
    unittest.main()
