"""Native ABI, ownership, profile and protocol tests without model execution."""
import ctypes as C
import json
from pathlib import Path
import subprocess
import sys
import unittest
import tempfile
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from tts_backends import load_profile, DEFAULT_PROFILE
from tts_backends.qwen_backend import Params, Result, Capabilities, QwenBackend


class QwenTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(DEFAULT_PROFILE.with_name('qwen-sohee.json'))

    def test_profile_is_korean_customvoice(self):
        self.assertEqual(self.profile.engine, 'qwen_cpp')
        self.assertEqual(self.profile.speaker, 'sohee')
        self.assertEqual(self.profile.language, 'ko')
        self.assertTrue(self.profile.model_file.endswith('customvoice-Q8_0.gguf'))

    def test_invalid_model_or_voice_configuration_is_rejected(self):
        for changes in ({'model_file': '../other.gguf'}, {'speaker': 'unknown'},
                        {'voice_path': 'F1.json'}, {'speed': .9}, {'instruction': 'x' * 501},
                        {'runtime_path': 'arbitrary.dll'}):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory(prefix='clerk-qwen-test-') as directory:
                path = Path(directory) / 'profile.json'
                path.write_text(json.dumps({**self.profile.to_json(), **changes}), encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_profile(path)

    def test_abi_layout_matches_pinned_windows_x64_header(self):
        self.assertEqual(C.sizeof(Params), 64)
        self.assertEqual(Params.instruction.offset, 40)
        self.assertEqual(Params.speaker.offset, 48)
        self.assertEqual(C.sizeof(Result), 40)
        self.assertEqual(Result.error_msg.offset, 24)
        self.assertEqual(C.sizeof(Capabilities), 28)

    def backend(self, result):
        obj = QwenBackend.__new__(QwenBackend)
        obj.ctx, obj.dll_dir, obj.threads, obj.profile = 123, None, 4, self.profile
        obj.lib = Mock()
        obj.lib.qwen3_tts_synthesize.return_value = result
        self.addCleanup(obj.close)
        return obj

    def test_audio_copied_before_native_result_is_freed(self):
        native = (C.c_float * 4)(.1, .2, .3, .4)
        backend = self.backend(Result(native, 4, 24000, 1, None, 1))
        backend.lib.qwen3_tts_free_result.side_effect = lambda _: native.__setitem__(0, 0)
        audio, rate = backend.synthesize('안녕하세요')
        self.assertEqual(rate, 24000)
        self.assertAlmostEqual(float(audio[0]), .1)
        params = backend.lib.qwen3_tts_synthesize.call_args.args[2]
        self.assertEqual(params.language_id, 2064)
        self.assertEqual(params.speaker, b'sohee')
        self.assertEqual(params.print_progress, 0)
        backend.lib.qwen3_tts_free_result.assert_called_once()

    def test_native_memory_freed_on_error(self):
        backend = self.backend(Result(None, 0, 24000, 0, None, 1))
        with self.assertRaises(RuntimeError):
            backend.synthesize('안녕하세요')
        backend.lib.qwen3_tts_free_result.assert_called_once()

    def test_nonfinite_output_rejected(self):
        native = (C.c_float * 1)(float('nan'))
        backend = self.backend(Result(native, 1, 24000, 1, None, 1))
        with self.assertRaises(ValueError):
            backend.synthesize('안녕하세요')
        backend.lib.qwen3_tts_free_result.assert_called_once()

    def test_close_is_idempotent(self):
        backend = self.backend(Result())
        backend.close()
        backend.close()
        backend.lib.qwen3_tts_free.assert_called_once_with(123)

    def test_protocol_isolated_from_native_stdout(self):
        code = ("import sys,os; sys.path.insert(0, 'server'); "
                "from speech_protocol import reserve_protocol_stdout; "
                "out=reserve_protocol_stdout(); os.write(1,b'native diagnostic\\n'); "
                "print('python diagnostic'); print('{\"ok\":true}',file=out,flush=True)")
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {'ok': True})
        self.assertIn('native diagnostic', result.stderr)
        self.assertIn('python diagnostic', result.stderr)


if __name__ == '__main__':
    unittest.main()
