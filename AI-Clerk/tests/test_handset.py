import base64
import importlib.util
import io
import pathlib
import threading
import types
import unittest
import wave

spec = importlib.util.spec_from_file_location('handset', pathlib.Path(__file__).parents[1] / 'kiosk' / 'handset.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class FakeAPI:
    def __init__(self):
        self.calls = []

    def call(self, path, body):
        self.calls.append((path, body))
        question = {'id': 'q1', 'text': '안내', 'audioError': None, 'delivered': False,
                    'audio': {'mimeType': 'audio/wav', 'base64': 'UklGRg=='}}
        return {'sessionId': 's1', 'provider': 'anthropic', 'stage': 8, 'state': {'phase': 'complete'},
                'question': question, 'signals': [], 'ended': True}


class FakeAudio:
    def __init__(self):
        self.played = 0

    def play(self, audio, cancelled):
        self.played += 1
        return not cancelled.is_set()

    def record(self, cancelled):
        raise AssertionError('Completed orders must not open the microphone')


class BridgeTests(unittest.TestCase):
    def test_completed_audio_is_acknowledged_then_microphone_stops(self):
        api, audio = FakeAPI(), FakeAudio()
        bridge = module.Bridge(api, audio)
        bridge.run(threading.Event())
        self.assertEqual(audio.played, 1)
        self.assertEqual(api.calls[-1][0], '/v1/sessions/s1/playback')

    def test_reset_after_delayed_start_also_resets_server_session(self):
        api, audio = FakeAPI(), FakeAudio()
        bridge = module.Bridge(api, audio)
        cancelled = threading.Event()
        cancelled.set()
        bridge.run(cancelled)
        self.assertEqual(audio.played, 0)
        self.assertEqual(api.calls[-1][0], '/v1/sessions/s1/reset')

    def test_reset_stops_local_work(self):
        api = FakeAPI()
        bridge = module.Bridge(api, FakeAudio())
        bridge.session_id = 's1'
        bridge.reset()
        self.assertTrue(bridge.cancelled.is_set())
        self.assertEqual(bridge.state['stage'], 0)
        self.assertEqual(api.calls[-1][0], '/v1/sessions/s1/reset')

    def test_signal_from_old_session_is_not_forwarded(self):
        bridge = module.Bridge(FakeAPI(), FakeAudio())
        self.assertFalse(bridge.handle_signal({'sessionId': 'old'}, 'new', threading.Event()))

    def test_vad_encodes_microphone_blocks_as_mono_wav(self):
        import numpy as np
        args = types.SimpleNamespace(sample_rate=16000, input_device=None, output_device=None,
                                     voice_threshold=0.015, wait_ms=5000, silence_ms=1000,
                                     max_utterance_ms=30000)
        audio = module.HandsetAudio(args)
        class Input:
            def __init__(self, **kwargs):
                self.callback = kwargs['callback']
            def __enter__(self):
                for _ in range(12):
                    self.callback(np.full((320, 1), 1200, dtype=np.int16), 320, None, None)
                for _ in range(52):
                    self.callback(np.zeros((320, 1), dtype=np.int16), 320, None, None)
                return self
            def __exit__(self, *args):
                pass
        audio.sd = types.SimpleNamespace(InputStream=Input)
        result = audio.record(threading.Event())
        with wave.open(io.BytesIO(base64.b64decode(result['base64'])), 'rb') as wav:
            self.assertEqual(wav.getnchannels(), 1)
            self.assertEqual(wav.getframerate(), 16000)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertGreater(wav.getnframes(), 3200)

    def test_tts_wav_is_sent_to_selected_output(self):
        args = types.SimpleNamespace(output_device=7)
        audio = module.HandsetAudio(args)
        output = io.BytesIO()
        with wave.open(output, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(24000)
            wav.writeframes(b'\x00\x00' * 2048)
        writes = []
        class Output:
            def __init__(self, **kwargs):
                self.options = kwargs
                writes.append(kwargs)
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def write(self, data):
                writes.append(data)
        audio.sd = types.SimpleNamespace(RawOutputStream=Output)
        self.assertTrue(audio.play({'mimeType': 'audio/wav', 'base64': base64.b64encode(output.getvalue()).decode()}, threading.Event()))
        self.assertEqual(writes[0]['device'], 7)
        self.assertEqual(writes[0]['samplerate'], 24000)
        self.assertEqual(sum(len(x) for x in writes[1:]), 4096)


if __name__ == '__main__':
    unittest.main()
