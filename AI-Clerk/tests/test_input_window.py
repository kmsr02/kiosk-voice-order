"""Speech boundaries use rendered PCM, including Korean numeral expansion."""
import base64
import io
from pathlib import Path
import sys
import unittest
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from speech_worker import SpeechEngine
from tts_backends import KoreanSpeechBackend


class InputWindowTests(unittest.TestCase):
    def test_split_uses_synthesized_frame_count_and_keeps_all_audio(self):
        calls = []

        class Voice:
            def synthesize(self, text):
                calls.append(text)
                return np.full(22051 if len(calls) == 1 else 11025, .1 * len(calls), np.float32), 22050

        engine = SpeechEngine()
        engine.tts = KoreanSpeechBackend(Voice())
        prefix = '커피는 커피 2,500원, 아메리카노 3,000원'
        result = engine.dispatch({'op':'speak', 'text':prefix+', 카페라떼 3,800원 등이 있습니다.', 'inputPrefix':prefix})
        self.assertEqual(calls[0], '커피는 커피 이천오백 원, 아메리카노 삼천 원')
        self.assertEqual(result['inputWindow'], {'frame':22051, 'sampleRate':22050, 'afterMs':1001})
        with wave.open(io.BytesIO(base64.b64decode(result['base64'])), 'rb') as wav:
            self.assertEqual(wav.getnframes(), 33076)
            pcm = np.frombuffer(wav.readframes(33076), dtype='<i2')
            self.assertLess(pcm[22050], pcm[22051])
        self.assertAlmostEqual(result['durationMs'], 33076 * 1000 / 22050)

    def test_whole_prompt_has_no_interruption_marker(self):
        class Voice:
            def synthesize(self, text):
                return np.zeros(16000, np.float32), 16000
        engine = SpeechEngine()
        engine.tts = Voice()
        result = engine.speak('최종 주문을 확인합니다.')
        self.assertNotIn('inputWindow', result)
        self.assertEqual(result['durationMs'], 1000)
        for prefix in ['', '다른 문장', 1]:
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                engine.speak('최종 주문을 확인합니다.', prefix)

    def test_short_question_retains_preroll_boundary_without_synthesizing_empty_tail(self):
        class Voice:
            calls = []
            def synthesize(self, text):
                self.calls.append(text)
                return np.zeros(22051, np.float32), 22050
        engine = SpeechEngine()
        engine.tts = Voice()
        text = '포인트 적립을 선택하시겠어요?'
        result = engine.speak(text, text)
        self.assertEqual(engine.tts.calls, [text])
        self.assertEqual(result['inputWindow'], {'frame':22051, 'sampleRate':22050, 'afterMs':1001})
        self.assertLess(result['durationMs'], result['inputWindow']['afterMs'])

    def test_different_segment_sample_rates_are_rejected(self):
        class Voice:
            count = 0
            def synthesize(self, text):
                self.count += 1
                return np.zeros(100, np.float32), 16000 if self.count == 1 else 22050
        engine = SpeechEngine()
        engine.tts = Voice()
        with self.assertRaises(ValueError):
            engine.speak('포장하시겠어요, 매장에서 드시겠어요?', '포장하시겠어요, 매장에서')


if __name__ == '__main__':
    unittest.main()
