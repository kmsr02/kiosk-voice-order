"""Exercise the audition adapter without models, downloads, or playback."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('audition', ROOT / 'scripts/audition-low-latency.py')
audition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audition)


class Audio8Tests(unittest.TestCase):
    def test_batch_preserves_native_samples_and_seed(self):
        adapter = audition.Audio8.__new__(audition.Audio8)
        adapter.model = Mock()
        adapter.model.iter_codes.return_value = iter([np.zeros(10, dtype=np.int64)] * 3)
        audio = np.array([.1, -.2, .3], dtype=np.float32)
        adapter.model.decode_codes.return_value = audio
        emit = Mock()
        self.assertFalse(adapter.generate('안내', 'default', emit))
        self.assertIs(emit.call_args.args[0], audio)
        self.assertEqual(adapter.model.decode_codes.call_args.args[0].shape, (10, 3))
        self.assertEqual(adapter.model.iter_codes.call_args.kwargs['seed'], 42)

    def test_empty_audio_codes_fail(self):
        adapter = audition.Audio8.__new__(audition.Audio8)
        adapter.model = Mock()
        adapter.model.iter_codes.return_value = iter([])
        with self.assertRaises(ValueError):
            adapter.generate('안내', 'default', Mock())

    def test_stream_marks_token_limit_and_forwards_only_audio(self):
        adapter = audition.Audio8Stream.__new__(audition.Audio8Stream)
        adapter.model = Mock()
        adapter.model.stream.return_value = iter([
            {'type': 'audio_chunk', 'audio': np.zeros(20, dtype=np.float32)},
            {'type': 'complete', 'codes': np.zeros((10, 320), dtype=np.int64)}])
        emit = Mock()
        self.assertTrue(adapter.generate('안내', 'default', emit))
        self.assertEqual(emit.call_count, 1)


if __name__ == '__main__':
    unittest.main()
