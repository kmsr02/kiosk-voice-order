"""Audition catalogue safety. No model download or microphone required."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('candidate_lab', ROOT / 'scripts/candidate_voice_lab.py')
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


class CandidateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.file = self.directory / 'sample.json'
        self.audio = self.directory / 'sample.wav'
        self.audio.write_bytes(b'RIFF')
        self.value = dict(file=str(self.audio), text='안내', generation_s=.2, duration_s=3, load_s=.5,
                          first_chunk_s=.1, model='ppaso', voice='KR-female', threads=4)

    def save(self, **changes):
        self.file.write_text(json.dumps({**self.value, **changes}))

    def test_paired_local_audio_accepted(self):
        self.save()
        self.assertEqual(lab.read_record(self.file, self.directory)['model'], 'ppaso')

    def test_external_audio_rejected(self):
        self.save(file=str(self.directory.parent / 'outside.wav'))
        with self.assertRaises(ValueError):
            lab.read_record(self.file, self.directory)

    def test_invalid_latency_rejected(self):
        for changes in ({'generation_s': -1}, {'first_chunk_s': float('nan')},
                        {'continuous_start_s': float('inf')}, {'rtf': True}, {'text': 8}):
            with self.subTest(changes=changes):
                self.save(**changes)
                with self.assertRaises(ValueError):
                    lab.read_record(self.file, self.directory)

    def test_no_apply_or_inference_in_catalogue(self):
        self.assertFalse(hasattr(lab.CandidateVoiceLab, 'apply'))
        self.assertFalse(hasattr(lab.CandidateVoiceLab, 'synthesize'))

    def test_f2_hold_is_not_default(self):
        profile = json.loads((ROOT / 'server/tts_profiles/supertonic-f2.json').read_text())
        default = json.loads((ROOT / 'server/tts_profiles/default.json').read_text())
        self.assertTrue(profile['voice_path'].endswith('/F2.json'))
        self.assertNotEqual(default.get('voice_path'), profile['voice_path'])

    def test_audio8_comparison_requires_matching_conditions(self):
        p = dict(self.value, warm_median_s=.2, warm_trials=2)
        a = dict(p, model='audio8', warm_median_s=2.)
        self.assertIn('10.0배', lab.comparison_text([a, p]))
        for changes in ({'text': '다른 문장'}, {'threads': 2}, {'truncated': True}):
            self.assertNotIn('10.0배', lab.comparison_text([{**a, **changes}, p]))

    def test_only_latest_run_warm_trials_are_aggregated(self):
        directory = self.directory / 'data/tts-candidates'
        directory.mkdir(parents=True)
        for index, (run_id, warm, elapsed) in enumerate([
            ('old', True, 50), ('new', False, 20), ('new', True, .2), ('new', True, .4)]):
            wav = directory / f'{index}.wav'
            wav.write_bytes(b'RIFF')
            record = dict(self.value, file=str(wav), run_id=run_id, warm=warm, generation_s=elapsed)
            wav.with_suffix('.json').write_text(json.dumps(record))
            import os
            os.utime(wav.with_suffix('.json'), (100 + index, 100 + index))
        with patch.object(lab, 'ROOT', self.directory):
            records = lab.load_records()
        self.assertEqual(len(records), 1)
        self.assertAlmostEqual(records[0]['warm_median_s'], .3)
        self.assertEqual(records[0]['warm_trials'], 2)

    def test_excluded_measurement_not_shown(self):
        directory = self.directory / 'data/tts-candidates'
        directory.mkdir(parents=True)
        audio = directory / 'invalid.wav'
        audio.write_bytes(b'RIFF')
        audio.with_suffix('.json').write_text(json.dumps(dict(
            self.value, file=str(audio), measurement_valid=False)))
        with patch.object(lab, 'ROOT', self.directory):
            self.assertEqual(lab.load_records(), [])


if __name__ == '__main__':
    unittest.main()
