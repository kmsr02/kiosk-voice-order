"""Kiosk number readings and the shared TTS boundary; no installed model needed."""
import base64
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from korean_speech_text import normalize_korean_speech
from tts_backends import create_backend, load_profile, DEFAULT_PROFILE, KoreanSpeechBackend
from speech_worker import SpeechEngine


class SpeechTextTests(unittest.TestCase):
    def test_money_is_integer_currency_not_a_decimal(self):
        values = {'0': '영', '1': '일', '10': '십', '100': '백', '500': '오백',
                  '1,000': '천', '3,000': '삼천', '4500': '사천오백', '5,900': '오천구백',
                  '17,700': '만 칠천칠백', '20,000': '이만', '100,000': '십만',
                  '1,000,000': '백만', '100,000,000': '일억', '1,000,000,000,000': '일조'}
        for value, spoken in values.items():
            with self.subTest(value=value):
                self.assertEqual(normalize_korean_speech(f'합계 {value}원입니다.'), f'합계 {spoken} 원입니다.')

    def test_native_counters_include_contractions_and_compound_numbers(self):
        values = {1: '한', 2: '두', 3: '세', 4: '네', 5: '다섯', 6: '여섯', 7: '일곱',
                  8: '여덟', 9: '아홉', 10: '열', 11: '열한', 12: '열두', 14: '열네',
                  20: '스무', 21: '스물한', 24: '스물네', 30: '서른', 40: '마흔',
                  50: '쉰', 60: '예순', 70: '일흔', 80: '여든', 90: '아흔', 99: '아흔아홉'}
        for value, spoken in values.items():
            for unit in ('잔', '개'):
                with self.subTest(value=value, unit=unit):
                    self.assertEqual(normalize_korean_speech(f'{value}{unit}를 담았습니다.'), f'{spoken} {unit}를 담았습니다.')
        self.assertEqual(normalize_korean_speech('0개, 100개'), '영 개, 백 개')

    def test_full_cart_distinguishes_item_index_quantity_and_total(self):
        original = '1번 아이스 아메리카노 1잔, 3,000원. 2번 딸기케이크 3개, 17,700원. 합계 20,700원입니다.'
        spoken = '일 번 아이스 아메리카노 한 잔, 삼천 원. 이 번 딸기케이크 세 개, 만 칠천칠백 원. 합계 이만 칠백 원입니다.'
        self.assertEqual(normalize_korean_speech(original), spoken)
        self.assertEqual(normalize_korean_speech(spoken), spoken)
        self.assertIn('3,000원', original)

    def test_unit_ranges_particles_and_spaces(self):
        self.assertEqual(normalize_korean_speech('1~99개까지, 1번~3번, 3,000 ~ 5,000원'),
                         '한 개에서 아흔아홉 개까지, 일 번에서 삼 번, 삼천 원에서 오천 원')
        self.assertEqual(normalize_korean_speech('아메리카노1잔, 2 잔과 500 원을 추가합니다.'),
                         '아메리카노한 잔, 두 잔과 오백 원을 추가합니다.')

    def test_does_not_partially_rewrite_invalid_numbers_ids_or_other_units(self):
        for text in ('3.5잔', '-1개', '+1개', '01잔', '3,00원', '1,000,00원', 'v1.2',
                     'item3000원', '3000원두', '500ml', '7단계', '12345678901234567원',
                     '삼천 원과 한 잔', '아이스 아메리카노', ''):
            with self.subTest(text=text):
                self.assertEqual(normalize_korean_speech(text), text)


class SpeechBoundaryTests(unittest.TestCase):
    def test_all_supported_engines_receive_the_same_spoken_text(self):
        cases = [('ppaso.json', 'ppaso_backend.PpasoBackend'),
                 ('supertonic-f1.json', 'supertonic_backend.SupertonicBackend'),
                 ('piper-legacy.json', 'piper_backend.PiperBackend'),
                 ('melo-kr.json', 'melo_backend.MeloBackend'),
                 ('qwen-sohee.json', 'qwen_backend.QwenBackend')]
        for profile, target in cases:
            with self.subTest(profile=profile), patch('tts_backends.' + target) as factory:
                audio = np.zeros(100, dtype=np.float32)
                factory.return_value.synthesize.return_value = (audio, 22050)
                backend = create_backend(load_profile(DEFAULT_PROFILE.with_name(profile)))
                samples, rate = backend.synthesize('아메리카노 1잔, 3,000원입니다.')
                factory.return_value.synthesize.assert_called_once_with('아메리카노 한 잔, 삼천 원입니다.')
                self.assertIs(samples, audio)
                self.assertEqual(rate, 22050)
                backend.close()
                factory.return_value.close.assert_called_once()

    def test_order_worker_uses_normalization_and_reuses_the_engine(self):
        model = Mock()
        model.synthesize.return_value = (np.zeros(2205, dtype=np.float32), 22050)
        with patch('tts_backends._create_engine', return_value=model) as factory:
            engine = SpeechEngine()
            for _ in range(2):
                result = engine.speak('1번 아메리카노 1잔, 3,000원입니다.')
                with wave.open(io.BytesIO(base64.b64decode(result['base64'])), 'rb') as wav:
                    self.assertEqual(wav.getframerate(), 22050)
            factory.assert_called_once()
            self.assertEqual(model.synthesize.call_count, 2)
            model.synthesize.assert_called_with('일 번 아메리카노 한 잔, 삼천 원입니다.')

    def test_invalid_or_expanded_oversize_text_does_not_reach_engine(self):
        model = Mock()
        backend = KoreanSpeechBackend(model)
        for text in (None, '', ' ', 'x' * 4001, '9999개 ' * 600):
            with self.subTest(length=len(text) if isinstance(text, str) else None), self.assertRaises(ValueError):
                backend.synthesize(text)
        model.synthesize.assert_not_called()


if __name__ == '__main__':
    unittest.main()
