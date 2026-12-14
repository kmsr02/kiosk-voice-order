"""Read kiosk amounts and counters naturally before any Korean TTS engine.

Display strings and order numbers stay unchanged. Only an engine's input is
rewritten; decimals, IDs and unsupported units are deliberately left alone.
"""
import re

NORMALIZATION_VERSION = 1
_DIGITS = ('', '일', '이', '삼', '사', '오', '육', '칠', '팔', '구')
_SMALL_UNITS = ('', '십', '백', '천')
_LARGE_UNITS = ('', '만', '억', '조')
_NATIVE_ONES = ('', '한', '두', '세', '네', '다섯', '여섯', '일곱', '여덟', '아홉')
_NATIVE_TENS = ('', '열', '스물', '서른', '마흔', '쉰', '예순', '일흔', '여든', '아흔')
# Do not match a tail of a malformed amount, decimal, negative number or ID.
_START = r'(?<![0-9A-Za-z_.,+\-])'
_NUMBER = r'(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|0|[1-9][0-9]*)'
_UNIT = r'(?:원|잔|개|번)'
_END = r'(?=$|[^\w]|입니다|이에요|예요|이고|이|은|는|을|를|과|와|씩|만|까지|부터|으로|로|에|도|중)'
_VALUE = re.compile(_START + rf'(?P<number>{_NUMBER})\s*(?P<unit>{_UNIT})' + _END)
_RANGE = re.compile(_START + rf'(?P<first>{_NUMBER})\s*(?P<first_unit>{_UNIT})?\s*[~～]\s*'
                    rf'(?P<last>{_NUMBER})\s*(?P<unit>{_UNIT})' + _END)


def _sino(number):
    if number == 0:
        return '영'
    groups = []
    for large in _LARGE_UNITS:
        group, number = number % 10000, number // 10000
        if not group:
            continue
        pieces = []
        for place, unit in enumerate(_SMALL_UNITS):
            digit, group = group % 10, group // 10
            if digit:
                pieces.append(('' if digit == 1 and place else _DIGITS[digit]) + unit)
        spoken = ''.join(reversed(pieces))
        groups.append(('' if spoken == '일' and large == '만' else spoken) + large)
    return ' '.join(reversed(groups))


def _read(raw, unit):
    digits = raw.replace(',', '')
    if len(digits) > 16:
        return None
    number = int(digits)
    if unit in ('개', '잔') and 0 < number < 100:
        spoken = '스무' if number == 20 else _NATIVE_TENS[number // 10] + _NATIVE_ONES[number % 10]
    else:
        # Currency and menu item indices use Sino-Korean; counters >= 100 do too.
        spoken = _sino(number)
    return f'{spoken} {unit}'


def normalize_korean_speech(text):
    """Idempotent, offline normalization for integer won / cups / items / indices."""
    if not isinstance(text, str):
        raise ValueError('Speech text must be a string')

    def read_range(match):
        unit = match['unit']
        if match['first_unit'] not in (None, unit):
            return match[0]
        first, last = _read(match['first'], unit), _read(match['last'], unit)
        return f'{first}에서 {last}' if first and last else match[0]

    text = _RANGE.sub(read_range, text)
    return _VALUE.sub(lambda match: _read(match['number'], match['unit']) or match[0], text)
